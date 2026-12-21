-- model core.production_daily | Суточный выпуск установки из недели 1. Последняя действующая ревизия каждой записи; факт и планы в тоннах.
WITH ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY enty_key
        ORDER BY tech_load_ts DESC, try_cast(lock_seq_nbr AS integer) DESC, source_row DESC
    ) AS revision
    FROM iceberg.raw.w01_miv_mi_prdndata
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
      AND lower(tech_is_deleted) = 'false'
)
SELECT '9011' AS plant_code, isun_external_id_c AS unit_code,
       try_cast(substr(mi_prdndata_period_d, 1, 10) AS date) AS production_date,
       sum(try_cast(mi_prdndata_actual_n AS decimal(20,6))) AS actual_t,
       sum(try_cast(mi_prdndata_shtrng_plan_n AS decimal(20,6))) AS operational_plan_t,
       sum(try_cast(mi_prdndata_lngrng_plan_n AS decimal(20,6))) AS business_plan_t,
       sum(try_cast(mi_prdndata_losses_n AS decimal(20,6))) AS losses_t,
       count_if(nullif(mi_prdndata_shtrng_plan_n, '') IS NULL) AS missing_plan_rows,
       load_id
FROM ranked
WHERE revision = 1
GROUP BY 1, 2, 3, 9;

-- model core.equipment | Паспортный справочник из недели 9. Одна строка на агрегат. Пустая критичность означает, что группа не указана.
SELECT '9011' AS plant_code, external_id AS asset_code, id AS equipment_id,
       name AS asset_name, tech_place_number AS technical_place,
       split_part(tech_place_number, ' / ', 3) AS unit_name,
       try_cast(criticality_code AS integer) AS criticality,
       brand_name, serial_number, load_id
FROM iceberg.raw.w09_rf_equipments
WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND lower(tech_is_deleted) = 'false';

-- model core.planned_capacity | Плановый коридор мощности по установке, режиму и версии из недели 5. Даты действия берутся из записи мощности.
SELECT u.code AS unit_code, u.name AS unit_name, m.name AS mode_name,
       m.material_id AS material_code, c.input_id, v.name AS plan_version,
       try_cast(c.date_from AS date) AS valid_from, try_cast(c.date_to AS date) AS valid_to,
       try_cast(c.cap_min AS decimal(20,6)) AS capacity_min,
       try_cast(c.cap_max AS decimal(20,6)) AS capacity_max, c.load_id
FROM iceberg.raw.w05_xxcdb_prod_caps c
JOIN iceberg.raw.w05_xxcdb_units u ON c.unit_id = u.id AND c.load_id = u.load_id
JOIN iceberg.raw.w05_xxcdb_modes m ON c.mode_id = m.id AND c.load_id = m.load_id
JOIN iceberg.raw.w05_xxcdb_input i ON c.input_id = i.id AND c.load_id = i.load_id
JOIN iceberg.raw.w05_xxcdb_versions v ON i.id = v.input_id AND i.load_id = v.load_id
WHERE c.load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND c.tech_is_deleted = 'false'
  AND nullif(c.cap_max, '') IS NOT NULL;

-- model core.repair_orders | Ремонтные наряды, приоритеты, плановая длительность операций и связь с активом. Номер SAP может повторяться.
WITH operations AS (
    SELECT repair_id, load_id, sum(try_cast(planned_duration AS decimal(18,3))) AS planned_work_hours
    FROM iceberg.raw.w09_operations
    WHERE tech_is_deleted = 'false' AND planned_duration_unit_of_measure = 'ч'
    GROUP BY repair_id, load_id
)
SELECT r.id AS repair_id, r.external_id AS sap_order, r.equipment_external_id AS asset_code,
       r.name AS repair_name, r.type AS repair_type, st.code AS status_code, st.name AS status_name,
       try_cast(r.priority_id AS integer) AS priority, p.name AS priority_name,
       try_cast(r.created_at AS timestamp(6)) AS created_at,
       try_cast(r.planned_start_date AS timestamp(6)) AS planned_start,
       try_cast(r.planned_finish_date AS timestamp(6)) AS planned_finish,
       try_cast(r.all_materials_are_available AS boolean) AS material_date_check,
       o.planned_work_hours, r.load_id
FROM iceberg.raw.w09_repairs r
LEFT JOIN operations o ON r.id = o.repair_id AND r.load_id = o.load_id
LEFT JOIN iceberg.raw.w09_rf_repair_statuses st ON r.status_id = st.id AND r.load_id = st.load_id
LEFT JOIN iceberg.raw.w09_rf_priorities p ON r.priority_id = p.id AND r.load_id = p.load_id
WHERE r.load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND lower(r.tech_is_deleted) = 'false';

-- model core.material_requirements | Потребность SAP, название детали и справочный остаток из той же позиции склада. Остаток не подтверждает наличие на момент ремонта.
SELECT s.aufnr AS sap_order, s.rsnum AS reservation, s.rspos AS reservation_position,
       s.matnr AS material_code, m.short_rus_name AS material_name,
       s.werks AS plant_code, nullif(s.lgort, '') AS warehouse_code,
       try_cast(s.bdter AS date) AS required_on, try_cast(s.bdmng AS decimal(18,3)) AS required_quantity,
       s.meins AS quantity_unit, try_cast(stock.labst AS decimal(18,3)) AS stock_quantity,
       CASE WHEN stock.lfgja <> '' THEN concat(stock.lfgja, '-', stock.lfmon) END AS stock_period,
       try_cast(planned.eindt AS date) AS planned_receipt,
       try_cast(confirmed.eindt AS date) AS confirmed_receipt,
       try_cast(history.budat AS date) AS receipt_posting_date,
       po.ebeln AS purchase_order, po.ebelp AS purchase_position, s.load_id
FROM iceberg.raw.w06_resb s
LEFT JOIN iceberg.raw.w04_core_mf_mtr m ON s.matnr = m.asv_mtr_id AND s.load_id = m.load_id
LEFT JOIN iceberg.raw.w06_mard stock
       ON s.matnr = stock.matnr AND s.werks = stock.werks AND s.lgort = stock.lgort AND s.load_id = stock.load_id
LEFT JOIN iceberg.raw.w06_eban request
       ON s.banfn = request.banfn AND try_cast(s.bnfpo AS integer) = try_cast(request.bnfpo AS integer)
      AND s.load_id = request.load_id
LEFT JOIN iceberg.raw.w06_ekpo po ON request.ebeln = po.ebeln AND request.ebelp = po.ebelp AND request.load_id = po.load_id
LEFT JOIN iceberg.raw.w06_eket planned ON po.ebeln = planned.ebeln AND po.ebelp = planned.ebelp AND po.load_id = planned.load_id
LEFT JOIN iceberg.raw.w06_ekes confirmed ON po.ebeln = confirmed.ebeln AND po.ebelp = confirmed.ebelp AND po.load_id = confirmed.load_id
LEFT JOIN iceberg.raw.w06_ekbe history ON po.ebeln = history.ebeln AND po.ebelp = history.ebelp AND po.load_id = history.load_id
WHERE s.load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND s.is_deleted IN ('0', 'false');

-- model core.defects | Дефекты из обходов недели 9. Ключ оборудования в исходнике внутренний, на выходе используется паспортный код агрегата.
SELECT d.id AS defect_id, e.asset_code, d.name_q AS defect_name,
       try_cast(d.created_timestamp AS timestamp(6)) AS detected_at,
       s.name_q AS defect_status, try_cast(d.repair_exist AS boolean) AS has_repair,
       nullif(d.sap_number, '') AS sap_order, d.created_tour_id AS inspection_id, d.load_id
FROM iceberg.raw.w09_incidents d
LEFT JOIN iceberg.core.equipment e ON d.equipment_id = e.equipment_id AND d.load_id = e.load_id
LEFT JOIN iceberg.raw.w09_rf_incident_statuses s ON d.status_id = s.id AND d.load_id = s.load_id
WHERE d.load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND lower(d.is_deleted) IN ('0', 'false');

-- model core.sensor_readings | Телеметрия IIoT. Одна запись на устройство, датчик и время. Код аппарата берём из привязки тега EKONS, когда она известна.
WITH ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY dev_eui, sensor_id, ts
        ORDER BY tech_load_ts DESC, try_cast(tech_kafka_offset AS bigint) DESC, source_row DESC
    ) AS revision
    FROM iceberg.raw.w08_iiot_data
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
), normalized AS (
    SELECT *, coalesce(nullif(regexp_extract(data, '(?:^|;)tag=([^;]+)', 1), ''),
                       regexp_extract(sensor_name, '([A-Z]+-[0-9]+)$', 1)) AS tag
    FROM ranked WHERE revision = 1
)
SELECT n.dev_eui AS device_id, n.sensor_id, n.tag, n.sensor_name,
       coalesce(t.device, n.position) AS asset_code, n.position AS iiot_position,
       try_cast(n.ts AS timestamp(6)) AS sampled_at, try_cast(n.value AS double) AS reading,
       n.measurement AS unit, try_cast(n.crit_low AS double) AS critical_low,
       try_cast(n.crit_high AS double) AS critical_high,
       try_cast(n.precrit_low AS double) AS warning_low, try_cast(n.precrit_high AS double) AS warning_high,
       d.dev_name AS device_name, n.load_id
FROM normalized n
LEFT JOIN iceberg.raw.w07_tag_metas t
       ON t.tag_id = concat('EXT-02.', n.tag) AND t.load_id = n.load_id AND t.tech_is_deleted = 'false'
LEFT JOIN iceberg.raw.w08_d_device d ON n.dev_eui = d.dev_eui AND n.load_id = d.load_id;

-- model core.ekons_readings | Отдельный ряд технологических замеров EKONS. Значения не смешиваются с одноимёнными датчиками IIoT.
SELECT h.tag_name AS tag, t.device AS asset_code, try_cast(h.ts AS timestamp(6)) AS sampled_at,
       try_cast(h.value AS double) AS reading, h.quality, h.load_id
FROM iceberg.raw.w07_ekons_history h
LEFT JOIN iceberg.raw.w07_tag_metas t ON h.tag_name = t.tag_id AND h.load_id = t.load_id
WHERE h.load_id = (SELECT load_id FROM iceberg.audit.active_load);

-- model core.technology_events | Технологические события недели 7. Агрегат сопоставляется по имени объекта или привязке тега.
SELECT x.eventid AS event_id, coalesce(e.asset_code, tags.device) AS asset_code,
       x.unit AS technology_unit, x.eventtype AS event_type, x.name AS event_name,
       x.tag, try_cast(x.starttime AS timestamp(6)) AS started_at,
       try_cast(x.endtime AS timestamp(6)) AS ended_at, x.engunit AS unit,
       try_cast(x.lowlimit AS double) AS limit_low, try_cast(x.highlimit AS double) AS limit_high,
       try_cast(x.minvalue AS double) AS min_reading, try_cast(x.maxvalue AS double) AS max_reading,
       x.eventreason1 AS recorded_reason, x.load_id
FROM iceberg.raw.w07_detailedreport x
LEFT JOIN iceberg.core.equipment e ON lower(x.object) = lower(e.asset_name) AND x.load_id = e.load_id
LEFT JOIN iceberg.raw.w07_tag_metas tags ON lower(x.tag) = lower(tags.tag_id) AND x.load_id = tags.load_id
WHERE x.load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND lower(x.tech_is_deleted) = 'false';

-- model core.batches | Подтверждённые окна выпуска партии. Совпадение по времени определяется полуинтервалом [start, end).
SELECT p.start_id AS batch_id, p.prod_id AS product_code, b.prod_code AS product_grade,
       p.pu_id AS production_unit_id, try_cast(p.start_time AS timestamp(6)) AS started_at,
       try_cast(p.end_time AS timestamp(6)) AS ended_at, p.load_id
FROM iceberg.raw.w07_production_starts p
LEFT JOIN iceberg.raw.w11_products_base b ON p.prod_id = b.prod_id AND p.load_id = b.load_id
WHERE p.load_id = (SELECT load_id FROM iceberg.audit.active_load)
  AND p.tech_is_deleted = 'false' AND p.confirmed = '1';

-- model core.quality_samples | Действующие лабораторные пробы. Партия сверяется по времени, границы берутся из версии спецификации LIMS.
WITH ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY batch_id, pu_id, var_id, sample_point, sampled_at
        ORDER BY tech_load_ts DESC, source_row ASC
    ) AS revision
    FROM iceberg.raw.w11_quality_task
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
      AND tech_is_deleted = 'false' AND is_cancelled = '0'
      AND try_cast(result AS double) IS NOT NULL
      AND try_cast(sampled_at AS timestamp(6)) <= try_cast(instrument_valid_until AS timestamp(6))
)
SELECT q.task_id AS sample_id, b.batch_id, q.pu_id AS production_unit_id,
       q.var_id AS variable_id, q.sample_point, try_cast(q.sampled_at AS timestamp(6)) AS sampled_at,
       try_cast(q.result AS double) AS result, q.uom AS unit, nullif(q.spec_version, '') AS spec_version,
       try_cast(s.l_control AS double) AS control_low, try_cast(s.u_control AS double) AS control_high,
       nullif(q.decision, '') AS recorded_decision, q.load_id
FROM ranked q
LEFT JOIN iceberg.core.batches b ON q.pu_id = b.production_unit_id AND q.load_id = b.load_id
       AND try_cast(q.sampled_at AS timestamp(6)) >= b.started_at
       AND try_cast(q.sampled_at AS timestamp(6)) < b.ended_at
LEFT JOIN iceberg.raw.w11_spec_versions_20261001_20261231 s
       ON q.spec_version = s.spec_version AND q.var_id = s.var_id AND q.load_id = s.load_id
WHERE q.revision = 1 AND (q.batch_id = '' OR b.batch_id = q.batch_id);

-- model core.model_scores | Почасовой риск и оценка остаточного ресурса. Флаг is_valid обязателен для формирования сигналов.
SELECT prediction_key AS asset_code, prediction_name AS prediction_type,
       model_name, model_version_id AS model_version, try_cast(is_valid AS boolean) AS is_valid,
       try_cast(data_time AS timestamp(6)) AS measured_at,
       try_cast(calculation_time AS timestamp(6)) AS calculated_at,
       try_cast(value_number AS double) AS score, load_id
FROM iceberg.raw.w10_model_predict
WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load);

-- model core.production_trials | Плановые и фактические промышленные прогоны из недели 11. Аппарат привязан напрямую по apparatus_code.
SELECT t.industry_task_id AS trial_id, t.apparatus_code AS asset_code,
       p.project_name, b.prod_code AS product_grade, t.status AS trial_status,
       try_cast(t.fact_start AS timestamp(6)) AS started_at, try_cast(t.fact_end AS timestamp(6)) AS ended_at,
       try_cast(t.mass_t AS decimal(18,3)) AS production_t, t.load_id
FROM iceberg.raw.w11_industry_task t
LEFT JOIN iceberg.raw.w11_project p ON t.project_id = p.project_id AND t.load_id = p.load_id
LEFT JOIN iceberg.raw.w11_products_base b ON t.prod_id = b.prod_id AND t.load_id = b.load_id
WHERE t.load_id = (SELECT load_id FROM iceberg.audit.active_load) AND t.tech_is_deleted = 'false';

-- model core.work_permits | Актуальные допуски ЦНД недели 12. Временные метки явно приведены к UTC.
WITH ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY work_permit_id ORDER BY tech_load_ts DESC, source_row DESC
    ) AS revision
    FROM iceberg.raw.w12_cnd_work_permit
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load) AND tech_is_deleted = 'false'
)
SELECT work_permit_id AS permit_id, apparatus_code AS asset_code, doc_number AS permit_number,
       type AS work_type, status AS permit_status, brigadier_full_name AS brigade_lead,
       cast(from_unixtime(try_cast(start_time AS double) / 1000, 'UTC') AS timestamp(6) with time zone) AS started_at_utc,
       cast(from_unixtime(try_cast(deadline_time AS double) / 1000, 'UTC') AS timestamp(6) with time zone) AS ended_at_utc,
       load_id
FROM ranked WHERE revision = 1;

-- model core.permit_inspections | Проверки допусков ЦНД и их результаты. Связь с аппаратом через конкретный допуск.
SELECT a.audit_id AS inspection_id, p.asset_code, p.permit_id, p.permit_number,
       a.audit_status AS inspection_status, a.audit_comment AS inspection_comment,
       cast(from_unixtime(try_cast(a.create_time AS double) / 1000, 'UTC') AS timestamp(6) with time zone) AS checked_at_utc, a.load_id
FROM iceberg.raw.w12_cnd_audit a
JOIN iceberg.core.work_permits p ON a.work_permit_id = p.permit_id AND a.load_id = p.load_id
WHERE a.tech_is_deleted = 'false';

-- model core.safety_deviations | Последняя ревизия отклонения промбезопасности. Аппарат указывается, только когда facility_id однозначно сопоставим.
WITH apparatus AS (
    SELECT apparatus_id, min(apparatus_code) AS asset_code, load_id
    FROM iceberg.raw.w12_cnd_work_permit
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load) AND tech_is_deleted = 'false'
    GROUP BY apparatus_id, load_id HAVING count(DISTINCT apparatus_code) = 1
), ranked AS (
    SELECT *, row_number() OVER (PARTITION BY id ORDER BY tech_load_ts DESC, source_row DESC) AS revision
    FROM iceberg.raw.w12_gas_api_deviations
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
)
SELECT d.id AS deviation_id, a.asset_code, d.facility_id, d.description,
       d.risk AS risk_level, d.deviation_status AS status_name, nullif(d.incident_id, '') AS incident_code,
       try_cast(d.created_at AS timestamp(6)) AS reported_at, try_cast(d.deadline AS date) AS due_date, d.load_id
FROM ranked d
LEFT JOIN apparatus a ON d.facility_id = a.apparatus_id AND d.load_id = a.load_id
WHERE d.revision = 1;

-- model core.energy_monthly | Месячное потребление и выпуск в энергетической витрине. Удельные показатели используют её собственный выпуск.
WITH ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY plant_cd, production_name, energy_capacity_date
        ORDER BY tech_load_ts DESC, source_row DESC
    ) AS revision
    FROM iceberg.raw.w13_dm_fep_en_eff_energy_capacity_index
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load) AND is_deleted = 'false'
)
SELECT plant_cd AS plant_code, plant_name, factory_name, production_name,
       regexp_extract(production_name, '^EXT-02 / .* ([A-Z]-[0-9]+)$', 1) AS asset_code,
       try_cast(energy_capacity_date AS date) AS period_month,
       try_cast(fact_vol AS decimal(24,5)) AS actual_production_t,
       try_cast(plan_vol AS decimal(24,5)) AS planned_production_t,
       try_cast(fact_res_cons AS decimal(24,5)) AS actual_energy_kwh,
       try_cast(vol_plan_res_cons AS decimal(24,5)) AS planned_at_actual_output_kwh,
       try_cast(plan_res_cons AS decimal(24,5)) AS business_plan_energy_kwh,
       try_cast(benchmark_val AS double) AS benchmark_index,
       nullif(benchmark_src, '') AS benchmark_source, load_id
FROM ranked WHERE revision = 1;

-- model core.resource_consumption | Месячный расход по ресурсу, продукту и аппарату. Приведённые единицы позволяют сравнивать вклад ресурсов.
WITH ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY plant_cd, production_name, cons_date, resource_cd, product_cd
        ORDER BY tech_load_ts DESC, source_row DESC
    ) AS revision
    FROM iceberg.raw.w13_dm_fep_en_eff_cons_norm
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load) AND is_deleted = 'false'
)
SELECT plant_cd AS plant_code, production_name,
       regexp_extract(production_name, '^EXT-02 / .* ([A-Z]-[0-9]+)$', 1) AS asset_code,
       try_cast(cons_date AS date) AS period_month, resource_cd AS resource_code, resource_name,
       product_cd AS product_code, product_name, cons_uom AS unit,
       try_cast(fact_cons AS decimal(24,5)) AS actual_consumption,
       try_cast(fact_cons_unified AS decimal(24,5)) AS actual_energy_kwh,
       try_cast(plan_cons_unified AS decimal(24,5)) AS business_plan_energy_kwh, load_id
FROM ranked WHERE revision = 1;

-- model core.ecology_monthly | Актуальные экологические показатели за месяц. Уровень площадки, производства и аппарата хранится явно.
WITH ranked AS (
    SELECT *,
        row_number() OVER (
            PARTITION BY dash_level, plant_name,
                CASE WHEN production_name = 'EXT-02' THEN 'Линия EXT-02' ELSE production_name END,
                report_date, metric_code, metric_sub_name, source_co2
            ORDER BY tech_load_ts DESC, source_row DESC
        ) AS revision
    FROM iceberg.raw.w13_pre_dm_p2p_ecology_metrics
    WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load) AND metric_sub_name = 'Месяц'
)
SELECT plant_name, dash_level AS reporting_level,
       CASE WHEN production_name = 'EXT-02' THEN 'Линия EXT-02' ELSE production_name END AS production_name,
       try_cast(report_date AS date) AS period_month, metric_code, metric_name, metric_uom AS unit,
       nullif(source_co2, '') AS co2_source, try_cast(numerator AS double) AS actual_value,
       try_cast(plan AS double) AS plan_value, try_cast(target_dir AS integer) AS target_direction, load_id
FROM ranked WHERE revision = 1;
