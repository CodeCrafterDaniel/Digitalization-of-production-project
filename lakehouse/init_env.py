"""Create fresh local credentials once. Existing credentials stay valid."""
import os
from pathlib import Path
from secrets import token_hex


path = Path(__file__).resolve().parent.parent / ".env"
variables = ("LAKEHOUSE_DB_PASSWORD", "METADATA_DB_PASSWORD", "S3_SECRET_KEY", "POLARIS_SECRET")
try:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        for variable in variables:
            stream.write(f"{variable}={token_hex(24)}\n")
except FileExistsError:
    print("Using existing .env")
