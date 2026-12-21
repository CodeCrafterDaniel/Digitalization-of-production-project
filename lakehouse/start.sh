#!/bin/sh
set -eu

cd "$(dirname "$0")"
python3 init_env.py
docker compose up -d rustfs polaris trino openmetadata
docker compose run --build --rm tools load
docker compose run --rm tools publish
docker compose run --rm tools verify
