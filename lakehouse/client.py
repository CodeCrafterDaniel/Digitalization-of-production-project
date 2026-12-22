import os

import pandas as pd
from trino.dbapi import connect


def get_connection():
    return connect(
        host=os.getenv("TRINO_HOST", "localhost"),
        port=int(os.getenv("TRINO_PORT", "8081")),
        user=os.getenv("TRINO_USER", "track_a_app"),
        catalog="iceberg",
        schema="mart",
    )


def read_sql(sql: str, params=None) -> pd.DataFrame:
    connection = get_connection()

    try:
        cursor = connection.cursor()
        cursor.execute(sql, params)

        columns = [column[0] for column in cursor.description]
        rows = cursor.fetchall()

        return pd.DataFrame(rows, columns=columns)
    finally:
        connection.close()
