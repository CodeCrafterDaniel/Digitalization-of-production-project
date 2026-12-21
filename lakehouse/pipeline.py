"""Publish the selected Track A data and its documentation."""

import argparse
import os
import re
import time
from pathlib import Path

import pyarrow as pa
import trino
from botocore.exceptions import EndpointConnectionError
from trino.exceptions import TrinoConnectionError, TrinoQueryError

from loader import connect_catalog, connect_storage, create_namespaces, ensure_buckets, load_sources
from openmetadata import publish_catalog

SQL_DIR = Path(__file__).with_name("sql")
MODEL_HEADER = re.compile(r"^-- model (\w+\.\w+) \| (.+)$", re.MULTILINE)

# A successful query returns the number of records that violate the rule.
CHECKS = [
    ("core.sensor_readings", "sensor_key_unique", "Один замер на устройство, датчик и метку времени.",
     """SELECT count(*) FROM (
            SELECT device_id, sensor_id, sampled_at FROM iceberg.core.sensor_readings
            GROUP BY 1, 2, 3 HAVING count(*) > 1
        )"""),
    ("core.sensor_readings", "required_sensor_fields", "У замера должны быть время, датчик и числовое значение.",
     """SELECT count(*) FROM iceberg.core.sensor_readings
        WHERE sampled_at IS NULL OR nullif(sensor_id, '') IS NULL OR reading IS NULL"""),
    ("core.repair_orders", "repair_asset_exists", "У ремонтного наряда должна быть запись в справочнике оборудования.",
     """SELECT count(*) FROM iceberg.core.repair_orders r
        LEFT JOIN iceberg.core.equipment e ON r.asset_code = e.asset_code
        WHERE e.asset_code IS NULL"""),
    ("core.model_scores", "risk_in_range", "Валидный скор отказа должен лежать в диапазоне от 0 до 1.",
     """SELECT count(*) FROM iceberg.core.model_scores
        WHERE prediction_type = 'failure_risk_14d' AND is_valid
          AND (score IS NULL OR score < 0 OR score > 1)"""),
    ("core.work_permits", "permit_interval_valid", "Время окончания допуска должно быть не раньше начала.",
     """SELECT count(*) FROM iceberg.core.work_permits
        WHERE started_at_utc IS NULL OR ended_at_utc IS NULL OR ended_at_utc < started_at_utc"""),
    ("raw.w08_iiot_data", "source_sensor_repeats", "Справочная проверка сырого IIoT: сколько лишних строк с тем же датчиком и временем.",
     """SELECT count(*) - count(DISTINCT ROW(dev_eui, sensor_id, ts))
        FROM iceberg.raw.w08_iiot_data WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)"""),
]


def query(connection, sql):
    with connection.cursor() as cursor:
        cursor.execute(sql)
        return cursor.fetchall()


def connect_trino():
    connection = trino.dbapi.connect(
        host=os.environ.get("TRINO_HOST", "trino"), port=int(os.environ.get("TRINO_PORT", "8080")),
        user="track_a_loader", catalog="iceberg", request_timeout=90,
    )
    deadline = time.monotonic() + 180
    while True:
        try:
            query(connection, "SELECT 1")
            return connection
        except (TrinoConnectionError, TrinoQueryError) as exc:
            if isinstance(exc, TrinoQueryError) and exc.error_name != "SERVER_STARTING_UP":
                raise
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)


def models():
    all_models = {}
    for path in sorted(SQL_DIR.glob("*.sql")):
        content = path.read_text(encoding="utf-8")
        markers = list(MODEL_HEADER.finditer(content))
        for i, marker in enumerate(markers):
            name, description = marker.groups()
            end = markers[i + 1].start() if i + 1 < len(markers) else len(content)
            sql = content[marker.end():end].strip().removesuffix(";")
            all_models[name] = (description, sql)
    return all_models


def load_dataset(directory):
    storage = connect_storage()
    deadline = time.monotonic() + 120
    while True:
        try:
            ensure_buckets(storage)
            break
        except EndpointConnectionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)

    warehouse = connect_catalog()
    create_namespaces(warehouse)
    load_id, manifest = load_sources(directory, storage, warehouse)
    active = pa.table({"load_id": [load_id]})
    if not warehouse.table_exists(("audit", "active_load")):
        warehouse.create_table(("audit", "active_load"), active.schema)
    return warehouse, load_id, manifest, active


def run_checks(connection, warehouse, load_id, manifest):
    checks = []
    for table, name, description, sql in CHECKS:
        checks.append((table, name, description, sql, query(connection, sql)[0][0]))
    for source in manifest.values():
        table = f"raw.{source['table']}"
        expected = source["expected"]
        actual = source["actual"]
        sql = f"""SELECT abs(count(*) - {expected}) FROM iceberg.{table}
                  WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)"""
        checks.append((table, "source_row_count", "Количество строк в Trino совпадает с количеством записей исходного CSV.",
                       sql, abs(actual - expected)))
    return store_checks(warehouse, load_id, checks)


def store_checks(warehouse, load_id, checks):
    record_time = int(time.time() * 1000)
    results = [
        {
            "table_name": table, "check_name": name, "description": description,
            "failed_rows": bad_count, "status": "Failed" if bad_count else "Success",
            "checked_at_ms": record_time, "load_id": load_id, "check_sql": sql,
        }
        for table, name, description, sql, bad_count in checks
    ]
    data = pa.Table.from_pylist(results)
    if not warehouse.table_exists(("audit", "quality_results")):
        warehouse.create_table(("audit", "quality_results"), data.schema)
    warehouse.load_table(("audit", "quality_results")).append(data)
    return results


def verify_raw_counts(connection, manifest):
    observed = {}
    items = list(manifest.values())
    for start in range(0, len(items), 8):
        pieces = []
        for item in items[start:start + 8]:
            table = item["table"]
            pieces.append(f"""SELECT '{table}', count(*) FROM iceberg.raw.{table}
                              WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)""")
        observed.update(query(connection, " UNION ALL ".join(pieces)))
    reconciled = {
        row["table"]: {"table": row["table"], "expected": row["rows"], "actual": observed[row["table"]]}
        for row in items
    }
    discrepancies = [row for row in reconciled.values() if row["expected"] != row["actual"]]
    if discrepancies:
        raise RuntimeError(f"Trino/CSV row counts differ: {discrepancies}")
    return reconciled


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("command", choices=("load", "publish", "verify"))
    args.add_argument("--directory", type=Path, default=Path("/input"))
    options = args.parse_args()
    definitions = models()
    if options.command == "load":
        warehouse, load_id, manifest, active = load_dataset(options.directory)
        with connect_trino() as connection:
            for name, (_, sql) in definitions.items():
                query(connection, f"CREATE OR REPLACE VIEW iceberg.{name} SECURITY INVOKER AS {sql}")
                print(f"Built iceberg.{name}", flush=True)
            warehouse.load_table(("audit", "active_load")).overwrite(active)
        # A fresh connection observes the committed active-load snapshot.
        with connect_trino() as connection:
            checks = run_checks(connection, warehouse, load_id, verify_raw_counts(connection, manifest))
        print(f"Active load {load_id}: {len(manifest)} source tables, {sum(x['rows'] for x in manifest.values()):,} rows")
        for result in checks[:len(CHECKS)]:
            print(f"{result['status']}: {result['table_name']}.{result['check_name']} ({result['failed_rows']})")
    elif options.command == "publish":
        with connect_trino() as connection:
            publish_catalog(connection, definitions, connect_trino, query, connect_catalog(), store_checks)
    else:
        with connect_trino() as connection:
            for table in ("production_daily", "equipment_attention", "equipment_timeline", "esg_monthly"):
                print(f"iceberg.mart.{table}: {query(connection, f'SELECT count(*) FROM iceberg.mart.{table}')[0][0]:,} rows")
            print("Active load:", query(connection, "SELECT load_id FROM iceberg.audit.active_load")[0][0])


if __name__ == "__main__":
    main()
