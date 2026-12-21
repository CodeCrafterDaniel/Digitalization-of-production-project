"""Measure the active delivery and verify the catalogue's relationship mappings."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from data_contracts import KEYS, REFERENCES

ACTIVE_LOAD = "(SELECT load_id FROM iceberg.audit.active_load)"
RAW_IDENTIFIER = ["load_id", "source_row"]
OPTIONAL_GRAIN_FIELDS = {"core.resource_consumption": {"product_code"}, "core.ecology_monthly": {"co2_source"}}
BUSINESS_CHECKS = {
    # Report violations of unambiguous rules as distinct tests in OpenMetadata.
    "raw.w05_xxcdb_prod_caps": [
        ("capacity_bounds", "Минимум мощности не должен превышать максимум.",
         "try_cast(cap_min AS double) > try_cast(cap_max AS double)"),
    ],
    "raw.w06_resb": [
        ("required_quantity_numeric", "Заполненное количество потребности должно быть числом.",
         "nullif(trim(bdmng), '') IS NOT NULL AND try_cast(bdmng AS double) IS NULL"),
    ],
    "raw.w07_wp_paz_work": [
        ("paz_timestamp_by_status", "У открытой работы ПАЗ должно быть время отключения защиты, у закрытой — время отключения и включения.",
         "(work_permit_status IN ('OPENED', 'CLOSED') AND nullif(trim(disable_time), '') IS NULL) "
         "OR (work_permit_status = 'CLOSED' AND nullif(trim(enable_time), '') IS NULL)"),
    ],
    "raw.w08_iiot_data": [
        ("measurement_type", "Заполненное значение IIoT должно быть числом.",
         "nullif(trim(value), '') IS NOT NULL AND try_cast(value AS double) IS NULL"),
    ],
    "raw.w12_sharepoint_accident_register": [
        ("incident_date_present", "У записи реестра должна быть дата происшествия.",
         "nullif(trim(accident_date), '') IS NULL"),
    ],
    "core.production_daily": [
        ("actual_output_present", "Фактический выпуск должен быть заполнен.", "actual_t IS NULL"),
    ],
    "core.batches": [
        ("batch_interval", "У подтверждённой партии время окончания должно быть позже начала.",
         "started_at IS NULL OR ended_at IS NULL OR ended_at <= started_at"),
    ],
    "core.planned_capacity": [
        ("capacity_interval", "Окончание действия мощности не должно быть раньше начала.",
         "valid_from IS NULL OR valid_to IS NULL OR valid_to < valid_from"),
    ],
    "core.quality_samples": [
        ("specification_limits", "Нижняя контрольная граница не должна превышать верхнюю.",
         "control_low > control_high"),
    ],
    "core.production_trials": [
        ("trial_interval", "Если указаны обе фактические даты, окончание не должно быть раньше начала.",
         "ended_at < started_at"),
    ],
    "mart.production_daily": [
        ("plan_available", "У строки план-факта должен быть доступен оперативный план.",
         "operational_plan_t IS NULL"),
    ],
    "mart.equipment_attention": [
        ("attention_without_asset", "Сигнал очереди должен иметь код оборудования.",
         "asset_code IS NULL OR trim(asset_code) = ''"),
    ],
    "mart.esg_monthly": [
        ("monthly_output_denominator", "Для расчёта фактической удельной энергии нужен положительный выпуск.",
         "actual_production_t IS NULL OR actual_production_t <= 0"),
    ],
}


def scope(table):
    return f"(SELECT * FROM iceberg.{table} WHERE load_id = {ACTIVE_LOAD})"


def sql_column(name, alias=None):
    quoted = '"' + name.replace('"', '""') + '"'
    return f"{alias}.{quoted}" if alias else quoted


def missing(column):
    return f"nullif(trim(cast({column} AS varchar)), '') IS NULL"


def missing_key(keys, alias=None):
    return " OR ".join(missing(sql_column(key, alias)) for key in keys)


def describe_fields(fields):
    return " + ".join(f"`{field}`" for field in fields)


def profile_table(connection, query, table, columns):
    key = KEYS[table]
    blank_counts = [f"count_if({missing(sql_column(column))})" for column in columns]
    fields = ["count(*)", *blank_counts]
    raw = table.startswith("raw.")
    if raw:
        fields.append("count(*) = count(DISTINCT ROW(load_id, source_row)) "
                      "AND count_if(load_id IS NULL OR source_row IS NULL) = 0")
    if key:
        incomplete = missing_key(key)
        row = ", ".join(map(sql_column, key))
        fields.extend([
            f"count_if({incomplete})",
            f"count(*) FILTER (WHERE NOT ({incomplete})) - "
            f"count(DISTINCT ROW({row})) FILTER (WHERE NOT ({incomplete}))",
        ])
    count, *stats = query(connection, f"SELECT {', '.join(fields)} FROM {scope(table)} s")[0]
    blanks = dict(zip(columns, stats[:len(columns)]))
    offset = len(columns)
    technical_unique = stats[offset] if raw else False
    incomplete_count, repeats = stats[offset + int(raw):] if key else (0, 0)
    checks = [
        (table, "active_slice_has_rows", "В активной поставке есть строки.",
         f"SELECT IF(count(*) = 0, 1, 0) FROM {scope(table)} s", int(count == 0)),
    ]
    if key:
        required_fields = [field for field in key if field not in OPTIONAL_GRAIN_FIELDS.get(table, ())]
        required_is_missing = missing_key(required_fields)
        missing_required = incomplete_count
        if required_fields != key:
            missing_required = query(connection, f"SELECT count_if({required_is_missing}) FROM {scope(table)} s")[0][0]
        checks.append((
            table, "business_key_complete", f"Обязательные поля ключа ({describe_fields(required_fields)}) заполнены.",
            f"SELECT count_if({required_is_missing}) FROM {scope(table)} s", missing_required,
        ))
    for name, description, predicate in BUSINESS_CHECKS.get(table, ()):
        sql = f"SELECT count(*) FROM {scope(table)} s WHERE {predicate}"
        checks.append((table, name, description, sql, query(connection, sql)[0][0]))
    return {
        "rows": count, "blanks": blanks, "incomplete": incomplete_count, "repeats": repeats,
        "technical_unique": technical_unique,
    }, checks


def check_reference(connection, query, reference):
    child, left, parent, right = reference
    if len(left) != len(right):
        raise ValueError(f"Different key widths for {child} and {parent}")
    conditions = " AND ".join(
        f"cast({sql_column(a, 'c')} AS varchar) = cast({sql_column(b, 'p')} AS varchar)"
        for a, b in zip(left, right)
    )
    has_child_key = f"NOT ({missing_key(left, 'c')})"
    source = f"{scope(child)} c"
    target = f"{scope(parent)} p"
    orphan_sql = (
        f"SELECT count(*) FROM {source} WHERE {has_child_key} "
        f"AND NOT EXISTS (SELECT 1 FROM {target} WHERE {conditions})"
    )
    right_columns = ", ".join(map(sql_column, right))
    incomplete_target = missing_key(right)
    totals_sql = f"""
        SELECT
            (SELECT count(*) FROM {source} WHERE {has_child_key}),
            ({orphan_sql}),
            (SELECT count_if({incomplete_target})
                    + count(*) FILTER (WHERE NOT ({incomplete_target}))
                    - count(DISTINCT ROW({right_columns})) FILTER (WHERE NOT ({incomplete_target}))
             FROM {target})
    """
    populated, missing_parent, target_violations = query(connection, totals_sql)[0]
    result = {
        "populated": populated, "orphans": missing_parent, "target_violations": target_violations,
        "verified": bool(populated and not missing_parent and not target_violations),
    }
    id_fields = "_".join(left)
    check = (
        child, f"reference_{id_fields}",
        f"Заполненный ключ ({describe_fields(left)}) должен находиться в {parent} ({describe_fields(right)}).",
        orphan_sql, missing_parent,
    )
    return result, check


def measure_quality(connect, query, columns):
    """Run bounded parallel scans and return metrics and tests for publication."""
    references = defaultdict(list)
    for child, left, parent, right in REFERENCES:
        for table, fields in ((child, left), (parent, right)):
            if not set(fields).issubset(columns[table]):
                raise ValueError(f"Unknown reference fields in {table}: {fields}")
        references[child].append((child, left, parent, right))
    if set(columns) != set(KEYS):
        raise ValueError(f"Quality scope differs from catalogue: {set(columns) ^ set(KEYS)}")

    def measure(table):
        names = columns[table]
        with connect() as connection:
            profile, checks = profile_table(connection, query, table, names)
            mappings = []
            for reference in references[table]:
                result, check = check_reference(connection, query, reference)
                mappings.append((reference, result))
                checks.append(check)
        return table, profile, mappings, checks

    profiles, mappings, checks = {}, [], []
    with ThreadPoolExecutor(max_workers=4) as executor:
        for table, profile, table_references, table_checks in executor.map(measure, sorted(columns)):
            profiles[table] = profile
            mappings.extend(table_references)
            checks.extend(table_checks)
            print(f"Profiled {table}: {profile['rows']:,} rows", flush=True)
    return profiles, mappings, checks
