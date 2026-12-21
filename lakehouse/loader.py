"""Load the selected CSV snapshots into local S3 and Iceberg."""

import csv
import hashlib
import json
import os
import re
import time
from pathlib import Path

import boto3
import pyarrow as pa
import requests
from botocore.config import Config
from botocore.exceptions import ClientError
from pyiceberg.catalog import load_catalog
from pyiceberg.exceptions import NamespaceAlreadyExistsError
from pyiceberg.expressions import EqualTo

SOURCE_BUCKET = "track-a-source"
WAREHOUSE_BUCKET = "track-a-warehouse"
CATALOG = "track_a"
ACCESS_KEY = "track-a-local"
REGION = "us-east-1"
S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "http://rustfs:9000")
POLARIS_URL = os.environ.get("POLARIS_URL", "http://polaris:8181")
SOURCES = json.loads(Path(__file__).with_name("sources.json").read_text(encoding="utf-8"))
PROVENANCE = ("source_week", "source_file", "source_row", "load_id")


def wait_for(operation, label, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return operation()
        except (requests.RequestException, OSError) as exc:
            response = getattr(exc, "response", None)
            if response is not None and 400 <= response.status_code < 500 and response.status_code != 404:
                raise
            if time.monotonic() >= deadline:
                raise RuntimeError(f"{label} did not become ready") from exc
            time.sleep(2)


def connect_storage():
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name=REGION,
        config=Config(s3={"addressing_style": "path"}, connect_timeout=5),
    )


def get_polaris_token():
    response = requests.post(
        f"{POLARIS_URL}/api/catalog/v1/oauth/tokens",
        headers={"Polaris-Realm": "POLARIS"},
        data={
            "grant_type": "client_credentials",
            "client_id": "track-a",
            "client_secret": os.environ["POLARIS_SECRET"],
            "scope": "PRINCIPAL_ROLE:ALL",
        },
        timeout=15,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def ensure_buckets(storage):
    for bucket in (SOURCE_BUCKET, WAREHOUSE_BUCKET):
        try:
            storage.head_bucket(Bucket=bucket)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            storage.create_bucket(Bucket=bucket)


def connect_catalog():
    token = wait_for(get_polaris_token, "Polaris")
    headers = {"Authorization": f"Bearer {token}", "Polaris-Realm": "POLARIS"}
    url = f"{POLARIS_URL}/api/management/v1/catalogs"
    response = requests.get(f"{url}/{CATALOG}", headers=headers, timeout=20)
    if response.status_code == 404:
        location = f"s3://{WAREHOUSE_BUCKET}/"
        response = requests.post(
            url,
            headers=headers,
            json={
                "catalog": {
                    "name": CATALOG,
                    "type": "INTERNAL",
                    "properties": {"default-base-location": location},
                    "storageConfigInfo": {
                        "storageType": "S3",
                        "allowedLocations": [location],
                        "region": REGION,
                        "endpoint": S3_ENDPOINT,
                        "endpointInternal": S3_ENDPOINT,
                        "pathStyleAccess": True,
                        "stsUnavailable": True,
                    },
                }
            },
            timeout=30,
        )
    if not response.ok:
        raise RuntimeError(f"Polaris catalog request failed ({response.status_code}): {response.text}")
    return load_catalog(
        "track_a",
        type="rest",
        uri=f"{POLARIS_URL}/api/catalog",
        warehouse=CATALOG,
        token=token,
        **{
            "header.Polaris-Realm": "POLARIS",
            "header.X-Iceberg-Access-Delegation": "none",
            "s3.endpoint": S3_ENDPOINT,
            "s3.access-key-id": ACCESS_KEY,
            "s3.secret-access-key": os.environ["S3_SECRET_KEY"],
            "s3.region": REGION,
        },
    )


def create_namespaces(catalog):
    for name in ("raw", "core", "mart", "audit"):
        try:
            catalog.create_namespace(name)
        except NamespaceAlreadyExistsError:
            pass


def source_name(relative_path):
    week, filename = Path(relative_path).parts
    stem = re.sub(r"[^a-z0-9_]+", "_", Path(filename).stem.lower())
    return f"w{week.removeprefix('week-')}_{stem}"


def build_manifest(directory):
    found = {str(path.relative_to(directory)) for path in directory.glob("week-*/*.csv")}
    expected = SOURCES.keys()
    if found != expected:
        raise ValueError(f"Unexpected source files: {sorted(found - expected)}; missing: {sorted(expected - found)}")
    hashes = {}
    for path in sorted(expected):
        with (directory / path).open("rb") as stream:
            hashes[path] = hashlib.file_digest(stream, "sha256").hexdigest()
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    return digest[:16], hashes


def read_source(path, relative_path, load_id):
    week = relative_path.split("/")[0]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=";" if week == "week-01" else "|", strict=True)
        header = [name.strip().lower() for name in next(reader)]
        if len(set(header + list(PROVENANCE))) != len(header) + len(PROVENANCE):
            raise ValueError(f"Duplicate or reserved column name in {relative_path}")
        columns = {name: [] for name in header}
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"{relative_path}, line {reader.line_num}: expected {len(header)} fields, found {len(row)}")
            for name, value in zip(header, row):
                columns[name].append(value)
    count = len(columns[header[0]])
    arrays = {name: pa.array(values, type=pa.string()) for name, values in columns.items()}
    arrays.update(
        source_week=pa.array([int(week.removeprefix("week-"))] * count, type=pa.int32()),
        source_file=pa.array([relative_path] * count, type=pa.string()),
        source_row=pa.array(range(1, count + 1), type=pa.int64()),
        load_id=pa.array([load_id] * count, type=pa.string()),
    )
    return pa.table(arrays)


def load_sources(directory, storage, catalog):
    load_id, hashes = build_manifest(directory)
    manifest = {}
    for relative_path, digest in hashes.items():
        path = directory / relative_path
        object_key = f"{load_id}/{relative_path}"
        try:
            storage.head_object(Bucket=SOURCE_BUCKET, Key=object_key)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            storage.upload_file(str(path), SOURCE_BUCKET, object_key)

        data = read_source(path, relative_path, load_id)
        identifier = ("raw", source_name(relative_path))
        if catalog.table_exists(identifier):
            table = catalog.load_table(identifier)
        else:
            table = catalog.create_table(identifier, schema=data.schema, properties={"format-version": "2"})

        existing = table.scan(row_filter=EqualTo("load_id", load_id)).count()
        if not existing and len(data):
            table.append(data)
        elif existing != len(data):
            raise RuntimeError(f"Incomplete Iceberg table {identifier}: {existing} of {len(data)} fixed input rows")
        manifest[relative_path] = {"sha256": digest, "rows": len(data), "table": identifier[1]}
        print(f"{identifier[1]}: {len(data):,} rows", flush=True)

    storage.put_object(
        Bucket=SOURCE_BUCKET, Key=f"{load_id}/manifest.json",
        Body=json.dumps(manifest, ensure_ascii=False).encode(), ContentType="application/json",
    )
    return load_id, manifest
