"""Publish Trino tables, business descriptions, lineage and measured checks."""

import base64
import os
import re
from collections import defaultdict
from urllib.parse import quote

import requests

from loader import SOURCES, source_name, wait_for
from data_contracts import JOINS, KEYS, NOTES, REPEATS_ALLOWED
from data_quality import RAW_IDENTIFIER, describe_fields, measure_quality, profile_table

SERVICE = "trino_track_a"
DATABASE = f"{SERVICE}.iceberg"
RELATIONSHIP_PROPERTY = "trackAKeyRelationships"
LAYERS = {
    "raw": "Исходные выбранные CSV. Поля поставки сохранены в текстовом виде; дополнительные колонки фиксируют происхождение строки.",
    "core": "Подготовленные данные: типы, актуальные версии, нормализация ключей и проверяемые связи.",
    "mart": "Витрины паспорта оборудования, план–факта, очереди ремонтов и ESG.",
    "audit": "Активная поставка и история результатов проверок.",
}
AUDIT_TABLES = {
    "audit.active_load": "Одна запись с идентификатором действующей поставки, на которую опираются представления core и mart.",
    "audit.quality_results": "Результаты SQL-проверок Trino по конкретной поставке и времени прогона.",
}
FIELD_HELP = {
    "source_week": "Номер недели исходного набора.",
    "source_file": "Путь CSV относительно Data_Track_A.",
    "source_row": "Номер записи данных в исходном CSV после заголовка.",
    "load_id": "Идентификатор поставки, рассчитанный по контрольным суммам выбранных CSV.",
    "asset_code": "Код оборудования для связей с паспортом агрегата.",
    "equipment_id": "Внутренний идентификатор оборудования в ТОиР.",
    "equipment_external_id": "Код агрегата из справочника оборудования ТОиР.",
    "asset_name": "Название агрегата для отображения в паспорте.",
    "unit_code": "Код установки на производственном участке.",
    "unit_name": "Название установки или производственной линии.",
    "plant_code": "Код завода. У Томскнефтехима код 9011.",
    "plant_cd": "Код завода в энергетической витрине; ведущие нули сохраняются.",
    "plant_name": "Название производственной площадки.",
    "tech_load_ts": "Время загрузки или ревизии в системе-источнике.",
    "tech_job_id": "Идентификатор технической загрузки.",
    "tech_is_deleted": "Технический признак удаления ревизии источника.",
    "is_deleted": "Признак удаления в исходной системе; кодирование зависит от таблицы.",
    "created_at": "Время создания записи.",
    "updated_at": "Время последнего изменения записи.",
    "status_id": "Идентификатор статуса; расшифровка зависит от типа сущности.",
    "status_code": "Код статуса из соответствующего справочника.",
    "status_name": "Подпись статуса для пользователя.",
    "id": "Идентификатор записи внутри этой исходной таблицы.",
    "external_id": "Внешний идентификатор; назначение зависит от исходной сущности.",
    "repair_id": "Идентификатор ремонтного наряда ТОиР.",
    "sap_order": "Номер заказа SAP для связи с потребностью в материалах.",
    "aufnr": "Номер SAP-заказа; соединяет заказ, потребность и ремонтный наряд.",
    "rsnum": "Номер резервирования или потребности в SAP.",
    "rspos": "Номер позиции резервирования или потребности в SAP.",
    "matnr": "Код материала SAP; сопоставляется с asv_mtr_id справочника материалов.",
    "asv_mtr_id": "Код материала АСВ НСИ для связи с заявками и остатками.",
    "werks": "Код завода в SAP.",
    "lgort": "Код склада в SAP.",
    "ebeln": "Номер заказа на закупку в SAP.",
    "ebelp": "Позиция заказа на закупку в SAP.",
    "banfn": "Номер заявки на закупку в SAP.",
    "bnfpo": "Позиция заявки на закупку в SAP; возможны ведущие нули.",
    "bdter": "Дата потребности в материале.",
    "bdmng": "Запрошенное количество материала.",
    "labst": "Свободный остаток в складском срезе.",
    "material_date_check": "Флаг ТОиР по датам потребности. Текущий складской остаток он не измеряет.",
    "planning_group_id": "Идентификатор группы планирования работ.",
    "planned_work_hours": "Сумма плановой длительности операций наряда, часы.",
    "planned_duration": "Плановая длительность операции.",
    "planned_duration_unit_of_measure": "Единица плановой длительности операции.",
    "priority": "Приоритет ремонта: 1 — аварийный, 4 — низкий.",
    "criticality": "Критичность оборудования; пустое значение означает, что группа не задана.",
    "technical_place": "Полное техническое место агрегата в иерархии площадки.",
    "tech_place_id": "Идентификатор технического места.",
    "tag_id": "Идентификатор технологического тега.",
    "tag_name": "Имя сигнала в архиве EKONS.",
    "dev_eui": "Идентификатор устройства сбора IIoT.",
    "device_id": "Идентификатор устройства, с которого получен замер.",
    "sensor_id": "Идентификатор канала датчика на устройстве сбора.",
    "sensor_name": "Наименование контролируемого датчиком параметра.",
    "ts": "Время измерения или события из исходной системы.",
    "sampled_at": "Временна́я метка замера или отбора пробы, как указано в источнике.",
    "reading": "Числовое значение замера в единице измерения параметра.",
    "quality": "Признак достоверности замера EKONS.",
    "crit_low": "Нижний критический порог датчика IIoT.",
    "crit_high": "Верхний критический порог датчика IIoT.",
    "precrit_low": "Нижний предупредительный порог датчика IIoT.",
    "precrit_high": "Верхний предупредительный порог датчика IIoT.",
    "prediction_key": "Код агрегата, для которого рассчитан прогноз.",
    "prediction_name": "Тип прогноза: риск отказа или оценка остаточного ресурса.",
    "is_valid": "Валидность записи; невалидный прогноз не создаёт сигнал.",
    "score": "Значение прогноза. У риска шкала 0–1, у остаточного ресурса — сутки.",
    "risk_score": "Скор риска отказа на следующие 14 суток.",
    "batch_id": "Идентификатор партии; связь проверяется по окну выпуска.",
    "start_id": "Идентификатор партии/пуска в журнале линии.",
    "prod_id": "Код марки продукции.",
    "product_grade": "Короткое название марки, например PET-01.",
    "var_id": "Идентификатор показателя качества, например 20401 для ПТР.",
    "sample_point": "Точка отбора пробы: линия, сырьё, финальная приёмка и другие.",
    "spec_version": "Версия спецификации LIMS с применимыми границами.",
    "recorded_decision": "Зарегистрированное решение лаборатории по пробе.",
    "work_permit_id": "Идентификатор наряда-допуска в ЦНД.",
    "brigadier_full_name": "Имя бригадира, указанного в допуске.",
    "brigade_lead": "Бригадир по актуальной карточке наряда-допуска.",
    "apparatus_code": "Код аппарата, указанного в допуске или прогоне.",
    "accident_code": "Код происшествия в реестре промбезопасности.",
    "target_dir": "Направление сравнения: 1 — превышение плана хуже, 2 — недобор хуже.",
    "target_direction": "Направление, в котором отклонение от плана считается ухудшением.",
    "period_month": "Первый день отчётного месяца.",
    "actual_t": "Фактический выпуск из производственной выгрузки, тонны.",
    "operational_plan_t": "Оперативный план выпуска, тонны.",
    "business_plan_t": "Бизнес-план выпуска, тонны.",
    "actual_energy_kwh": "Фактический расход энергии в приведённых кВт·ч по энергетической витрине.",
    "actual_production_t": "Факт выпуска из энергетической витрины, тонны. Знаменатель энергоёмкости.",
    "actual_kwh_per_t": "Приведённый расход энергии на тонну выпуска самой энергетической витрины.",
    "time_basis": "Основа времени: UTC, время источника или плановые метки.",
    "failed_rows": "Число записей или ключей, нарушивших SQL-проверку.",
    "checked_at_ms": "Метка запуска проверки, Unix epoch в миллисекундах.",
}
SQL_TYPE = {
    "varchar": "VARCHAR", "char": "CHAR", "bigint": "BIGINT", "integer": "INT",
    "smallint": "SMALLINT", "tinyint": "TINYINT", "boolean": "BOOLEAN", "date": "DATE",
    "double": "DOUBLE", "real": "FLOAT", "decimal": "DECIMAL", "timestamp": "TIMESTAMP",
}


class MetadataAPI:
    def __init__(self):
        self.base = os.environ.get("OPENMETADATA_URL", "http://openmetadata:8585/api").rstrip("/") + "/v1"
        self.session = requests.Session()
        password = base64.b64encode(os.environ.get("OPENMETADATA_PASSWORD", "admin").encode()).decode()
        payload = {"email": os.environ.get("OPENMETADATA_EMAIL", "admin@open-metadata.org"), "password": password}
        response = wait_for(lambda: self.login(payload), "OpenMetadata")
        self.session.headers["Authorization"] = f"Bearer {response['accessToken']}"

    def login(self, payload):
        response = self.session.post(self.base + "/users/login", json=payload, timeout=15)
        if response.status_code == 404:
            response = self.session.post(self.base + "/auth/login", json=payload, timeout=15)
        if response.status_code in (401, 403):
            raise RuntimeError("OpenMetadata login rejected; check OPENMETADATA_EMAIL and OPENMETADATA_PASSWORD.")
        response.raise_for_status()
        return response.json()

    def request(self, method, path, body=None, *, duplicate_result_ok=False, **options):
        response = self.session.request(method, self.base + path, json=body, timeout=45, **options)
        if duplicate_result_ok and response.status_code == 409:
            timestamp = body["timestamp"]
            history = self.request("GET", path, params={"startTs": timestamp, "endTs": timestamp})
            for existing in history["data"]:
                if all(existing.get(key) == body[key] for key in ("timestamp", "testCaseStatus", "failedRows")):
                    return existing
        if not response.ok:
            raise RuntimeError(f"OpenMetadata {method} {path}: {response.status_code} {response.text[:900]}")
        return response.json() if response.content else None


def register_hierarchy(api):
    api.request("PUT", "/services/databaseServices", {
        "name": SERVICE, "displayName": "Трек A · Trino",
        "description": "Паспорт оборудования Томскнефтехима. Iceberg-таблицы в локальном S3.",
        "serviceType": "Trino",
        "connection": {"config": {
            "type": "Trino", "scheme": "trino", "username": "openmetadata",
            "hostPort": f"{os.environ.get('TRINO_HOST', 'trino')}:{os.environ.get('TRINO_PORT', '8080')}",
            "catalog": "iceberg",
        }},
    })
    api.request("PUT", "/databases", {"name": "iceberg", "service": SERVICE})
    for name, description in LAYERS.items():
        api.request("PUT", "/databaseSchemas", {"name": name, "database": DATABASE, "description": description})


def register_relationship_property(api):
    table = api.request("GET", "/metadata/types/name/table", params={"fields": "customProperties"})
    if any(prop["name"] == RELATIONSHIP_PROPERTY for prop in table.get("customProperties", ())):
        return
    markdown = api.request("GET", "/metadata/types/name/markdown")
    api.request("PUT", f"/metadata/types/{table['id']}", {
        "name": RELATIONSHIP_PROPERTY,
        "displayName": "Ключи и связи таблицы",
        "description": "PK, FK и прямые взаимодействия таблицы в её слое и между слоями.",
        "propertyType": {"id": markdown["id"], "type": "type"},
    })


def describe_column(name, dtype):
    type_name = dtype.split("(", 1)[0].split(" ", 1)[0]
    column = {
        "name": name,
        "dataType": SQL_TYPE[type_name],
        "dataTypeDisplay": dtype,
        "description": FIELD_HELP.get(name, f"Поле источника или SQL-модели: `{name}`."),
    }
    if type_name in {"char", "varchar"}:
        width = re.search(r"\((\d+)\)", dtype)
        column["dataLength"] = int(width.group(1)) if width else 2_147_483_647
    return column


def collect_catalog(connection, query, models):
    descriptions = {
        f"raw.{source_name(path)}": f"{description}\n\nИсходный файл: `Data_Track_A/{path}`."
        for path, description in SOURCES.items()
    }
    descriptions.update(AUDIT_TABLES)
    descriptions.update({name: description for name, (description, _) in models.items()})

    columns = {}
    for schema, table, column, dtype in query(connection, """
        SELECT table_schema, table_name, column_name, data_type
        FROM iceberg.information_schema.columns
        WHERE table_schema IN ('raw', 'core', 'mart', 'audit')
        ORDER BY table_schema, table_name, ordinal_position
    """):
        columns.setdefault(f"{schema}.{table}", []).append(describe_column(column, dtype))

    return descriptions, columns


def catalog_link(name, subtab="schema"):
    return f"[{name}](/table/{quote(f'{DATABASE}.{name}', safe='.')}/{subtab})"


def view_dependencies(sql):
    return set(re.findall(r"\biceberg\.((?:raw|core|mart|audit)\.\w+)\b", sql))


def format_count(count):
    return f"{count:,}".replace(",", " ")


def quality_description(table, profile, tests):
    rows = profile["rows"]
    summary = [f"### Качество данных\n\nСтрок в проверенном срезе: **{format_count(rows)}**."]
    if key := KEYS[table]:
        summary.append(
            f"Ключ для профилирования: {describe_fields(key)}. "
            f"Строк с незаполненным ключом: **{format_count(profile['incomplete'])}**. "
            f"Строк сверх одной на заполненный ключ: **{format_count(profile['repeats'])}**."
        )
        if profile["repeats"] and table in REPEATS_ALLOWED:
            summary.append("Повтор ключа здесь может быть ревизией или отдельной детальной записью.")
    blanks = sorted(profile["blanks"].items(), key=lambda item: (-item[1], item[0]))
    with_blanks = [(name, count) for name, count in blanks if count]
    if with_blanks:
        details = ", ".join(f"`{name}` ({100 * count / rows:.1f}%)" for name, count in with_blanks[:5])
        summary.append(
            f"Пустые значения есть в **{len(with_blanks)}** полях. Чаще всего: {details}. "
            "У необязательных полей пропуски могут быть допустимы."
        )
    elif rows:
        summary.append("В профилируемом срезе пустых значений не найдено.")
    failed = [(rule, count) for rule, count, status in tests if status == "Failed"]
    if failed:
        checks = "\n".join(f"- {rule} Нарушений: **{format_count(count)}**." for rule, count in failed)
        summary.append(f"**Нарушения по проверкам**\n\n{checks}")
    else:
        summary.append(f"Все {len(tests)} настроенные проверки прошли в этом срезе.")
    summary.append(f"[Открыть проверки](/table/{DATABASE}.{table}/profiler/data-quality)")
    if table in NOTES:
        summary.append(f"**Что учитывать при использовании:** {NOTES[table]}")
    return "\n\n".join(summary)


def document_relationships(mappings, models):
    confirmed, neighbors, constraints = defaultdict(list), defaultdict(list), defaultdict(list)
    for (child, left, parent, right), result in mappings:
        fields = f"{describe_fields(left)} → {catalog_link(parent)} {describe_fields(right)}"
        reverse = f"{catalog_link(child)} {describe_fields(left)} → {describe_fields(right)}"
        if result["verified"]:
            confirmed[child].append(fields)
            neighbors[child].append((parent, f"Исходящий FK: {fields}."))
            neighbors[parent].append((child, f"Входящий FK: {reverse}."))
            constraints[child].append({
                "constraintType": "FOREIGN_KEY", "columns": left,
                "referredColumns": [f"{DATABASE}.{parent}.{column}" for column in right],
                "relationshipType": "MANY_TO_ONE",
            })
        else:
            problems = (
                f"заполненных ссылок: {format_count(result['populated'])}, "
                f"ссылок без пары: {format_count(result['orphans'])}, "
                f"пропусков и повторов ключа в таблице назначения: {format_count(result['target_violations'])}"
            )
            neighbors[child].append((parent, f"Проверяемая ссылка: {fields} ({problems})."))
            neighbors[parent].append((child, f"Проверяемая ссылка из {reverse} ({problems})."))

    for child, parent, condition in JOINS:
        neighbors[child].append((parent, f"Сопоставление с {catalog_link(parent)}: {condition}."))
        neighbors[parent].append((child, f"Сопоставление с {catalog_link(child)}: {condition}."))

    for view, (_, sql) in models.items():
        inputs = sorted(view_dependencies(sql))
        for parent in inputs:
            neighbors[parent].append((view, f"Используется в SQL {catalog_link(view)}."))
            neighbors[view].append((parent, f"Источник SQL: {catalog_link(parent)}."))
    return confirmed, neighbors, constraints


def primary_key(name, profile):
    key = KEYS[name]
    if key and profile["rows"] and not (profile["incomplete"] or profile["repeats"]):
        columns = ["load_id", *key] if name.startswith("raw.") else key
        return columns, f"Логический PK: {describe_fields(columns)}. Уникальность и полнота подтверждены в текущем срезе."
    hint = (
        f"Ключ бизнес-записи {describe_fields(key)} содержит "
        f"{format_count(profile['incomplete'])} строк с пропусками и {format_count(profile['repeats'])} лишних строк по заполненному ключу."
        if key and profile["rows"]
        else "В текущем срезе не подтверждён уникальный бизнес-ключ."
    )
    if profile["technical_unique"] and profile["rows"]:
        return RAW_IDENTIFIER, f"Технический PK: {describe_fields(RAW_IDENTIFIER)} идентифицирует строку CSV. {hint}"
    return [], f"Логический PK не подтверждён. {hint}"


def format_relationships(name, pk_detail, outbound, neighbors):
    layer = name.split(".", 1)[0]
    same = [text for table, text in neighbors if table.startswith(layer + ".")]
    across = [text for table, text in neighbors if not table.startswith(layer + ".")]
    fk_description = (
        "- " + "\n- ".join(outbound) if outbound else "Подтверждённых исходящих логических FK нет."
    )
    return "\n\n".join([
        "### Первичный ключ (PK)", pk_detail, "### Исходящие внешние ключи (FK)", fk_description,
        "### Таблицы в этом слое",
        "- " + "\n- ".join(same) if same else "Прямые взаимодействия в этом слое не зафиксированы.",
        "### Таблицы в других слоях",
        "- " + "\n- ".join(across) if across else "Прямые взаимодействия между слоями не зафиксированы.",
        "PK и FK описывают метаданные текущей поставки. Iceberg не применяет эти ограничения при записи.",
        f"[Открыть происхождение данных](/table/{DATABASE}.{name}/lineage)",
    ])


def catalog_tables(api, descriptions, columns, models, profiles, mappings, tests):
    confirmed, neighbors, constraints = document_relationships(mappings, models)

    by_table = defaultdict(list)
    for table, _, rule, _, count, status, _ in tests:
        by_table[table].append((rule, count, status))

    assets = {}
    
    # Объединяем зависимости SQL-представлений и подтверждённых FK.
    dependencies = {
        name: set()
        for name in descriptions
    }

    # SQL-зависимости: источник должен быть зарегистрирован раньше view.
    for name, (_, sql) in models.items():
        dependencies[name].update(view_dependencies(sql))

    # FK-зависимости: родительская таблица раньше дочерней.
    for (child, left, parent, right), result in mappings:
        if result["verified"]:
            dependencies[child].add(parent)

    # Топологическая сортировка всех таблиц.
    pending = set(descriptions)
    ordered = []

    while pending:
        ready = sorted(
            name for name in pending
            if dependencies[name].issubset(set(ordered))
        )

        if not ready:
            unresolved = {
                name: sorted(dependencies[name] - set(ordered))
                for name in sorted(pending)
            }
            raise RuntimeError(
                f"Unresolved catalog dependencies: {unresolved}"
            )

        ordered.extend(ready)
        pending.difference_update(ready)


    for name in ordered:
        description = descriptions[name]
        schema, table = name.split(".", 1)

        pk, pk_detail = primary_key(name, profiles[name])

        if pk:
            constraints[name].insert(
                0,
                {"constraintType": "PRIMARY_KEY", "columns": pk},
            )

        fk = [
            "### Внешние ключи (FK)",
            "Физические ограничения FK в Iceberg не заданы.",
        ]

        if confirmed[name]:
            fk.append(
                "Подтверждённые в текущем срезе логические ссылки:\n\n- "
                + "\n- ".join(confirmed[name])
            )
        else:
            fk.append("Логические FK для текущего среза не подтверждены.")

        relations = ["### Связи с таблицами"]

        if neighbors[name]:
            relations.append(
                "- " + "\n- ".join(
                    text for _, text in neighbors[name]
                )
            )
            relations.append(
                f"[Открыть граф происхождения](/table/{DATABASE}.{name}/lineage)"
            )
        else:
            relations.append(
                "Прямые связи с другими карточками в текущей модели не описаны."
            )

        description = "\n\n".join([
            description,
            "### Первичный ключ (PK)",
            pk_detail,
            quality_description(name, profiles[name], by_table[name]),
            *fk,
            *relations,
        ])

        payload = {
            "name": table,
            "databaseSchema": f"{DATABASE}.{schema}",
            "description": description,
            "columns": columns[name],
            "tableType": "View" if name in models else "Regular",
            "tableConstraints": constraints[name],
            "extension": {
                RELATIONSHIP_PROPERTY: format_relationships(
                    name, pk_detail, confirmed[name], neighbors[name]
                )
            },
        }

        if name in models:
            payload["schemaDefinition"] = models[name][1]

        try:
            assets[name] = api.request("PUT", "/tables", payload)
        except RuntimeError as exc:
            raise RuntimeError(
                f"Failed to catalogue {DATABASE}.{name}: {exc}"
            ) from exc

        print(f"Catalogued {DATABASE}.{name}", flush=True)

    return assets


def attach_lineage(api, assets, models):
    for name, (_, sql) in models.items():
        for upstream in sorted(view_dependencies(sql)):
            api.request("PUT", "/lineage", {"edge": {
                "fromEntity": {"id": assets[upstream]["id"], "type": "table"},
                "toEntity": {"id": assets[name]["id"], "type": "table"},
                "lineageDetails": {"sqlQuery": sql},
            }})


def latest_checks(connection, query):
    return query(connection, """
        SELECT table_name, check_name, description, check_sql, failed_rows, status, checked_at_ms
        FROM (
            SELECT *, row_number() OVER (PARTITION BY table_name, check_name ORDER BY checked_at_ms DESC) AS seq
            FROM iceberg.audit.quality_results
            WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
        ) WHERE seq = 1 ORDER BY table_name, check_name
    """)


def publish_checks(api, results):
    suites = set()
    for table, name, description, sql, failed_rows, status, timestamp in results:
        fqn = f"{DATABASE}.{table}"
        if fqn not in suites:
            api.request("PUT", "/dataQuality/testSuites/executable", {
                "name": fqn, "basicEntityReference": fqn,
                "description": "Проверки, рассчитанные в Trino для активной поставки.",
            })
            suites.add(fqn)
        case = api.request("PUT", "/dataQuality/testCases", {
            "name": name, "entityLink": f"<#E::table::{fqn}>",
            "testDefinition": "tableCustomSQLQuery",
            "description": description,
            "parameterValues": [
                {"name": "sqlExpression", "value": sql},
                {"name": "strategy", "value": "COUNT"},
            ],
        })
        api.request("POST", f"/dataQuality/testCases/testCaseResults/{quote(case['fullyQualifiedName'], safe='')}", {
            "timestamp": timestamp, "testCaseStatus": status,
            "result": f"Trino: строк или ключей с нарушением — {failed_rows}.",
            "testResultValue": [{"name": "failedRows", "value": str(failed_rows)}],
            "failedRows": failed_rows,
        }, duplicate_result_ok=True)
        print(f"Published {name}: {status} ({failed_rows})", flush=True)


def publish_catalog(connection, models, connect, query, warehouse, store_checks):
    descriptions, columns = collect_catalog(connection, query, models)
    schemas = {table: [column["name"] for column in fields] for table, fields in columns.items()}
    load_id = query(connection, "SELECT load_id FROM iceberg.audit.active_load")[0][0]
    profiles, mappings, checks = measure_quality(connect, query, schemas)
    if query(connection, "SELECT load_id FROM iceberg.audit.active_load")[0][0] != load_id:
        raise RuntimeError("The active delivery changed during profiling. Run publish again.")
    store_checks(warehouse, load_id, checks)
    audit_table = "audit.quality_results"
    profiles[audit_table], _ = profile_table(connection, query, audit_table, schemas[audit_table])
    tests = latest_checks(connection, query)
    api = MetadataAPI()
    register_hierarchy(api)
    register_relationship_property(api)
    assets = catalog_tables(api, descriptions, columns, models, profiles, mappings, tests)
    attach_lineage(api, assets, models)
    publish_checks(api, tests)
    print(f"Published {len(assets)} assets in {DATABASE}")
