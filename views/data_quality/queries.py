
import streamlit as st

from lakehouse.client import read_sql


@st.cache_data(ttl=300)
def get_quality_checks():
    query = """
        SELECT
            table_name,
            check_name,
            description,
            failed_rows,
            status,
            checked_at_ms,
            load_id
        FROM (
            SELECT *, row_number() OVER (
                PARTITION BY table_name, check_name ORDER BY checked_at_ms DESC
            ) AS revision
            FROM iceberg.audit.quality_results
            WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
        )
        WHERE revision = 1
        ORDER BY
            CASE WHEN status = 'Failed' THEN 0 ELSE 1 END,
            table_name,
            check_name
    """

    return read_sql(query)
