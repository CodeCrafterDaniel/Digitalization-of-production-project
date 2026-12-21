-- model mart.production_daily | Главный экран. Суточный выпуск пяти установок, планы, потери и процент выполнения оперативного плана.
SELECT *, actual_t - operational_plan_t AS operational_deviation_t,
       100.0 * cast(actual_t AS double) / nullif(cast(operational_plan_t AS double), 0) AS operational_plan_percent
FROM iceberg.core.production_daily;

-- model mart.equipment_attention | Очередь ТОиР и предиктивные сигналы для главного экрана. Статус материала по датам и статус наряда остаются разными полями.
WITH last_scores AS (
    SELECT *, row_number() OVER (PARTITION BY asset_code ORDER BY measured_at DESC, calculated_at DESC) AS seq
    FROM iceberg.core.model_scores WHERE prediction_type = 'failure_risk_14d'
)
SELECT r.asset_code, e.asset_name, e.criticality, 'Наряд' AS signal_type, r.repair_id AS source_id,
       r.repair_name AS summary, r.status_name AS signal_status, r.priority,
       r.planned_work_hours, r.created_at AS event_time, cast(NULL AS double) AS risk_score,
       r.material_date_check, r.load_id
FROM iceberg.core.repair_orders r
LEFT JOIN iceberg.core.equipment e ON r.asset_code = e.asset_code AND r.load_id = e.load_id
WHERE r.status_code IN ('CREATED', 'ASSIGNED', 'WAITING_MATERIALS')
UNION ALL
SELECT s.asset_code, e.asset_name, e.criticality, 'Прогноз отказа', s.model_version,
       'Проверить агрегат', 'Учебный порог 0,103', cast(NULL AS integer),
       cast(NULL AS decimal(38,3)), s.calculated_at, s.score, cast(NULL AS boolean), s.load_id
FROM last_scores s
LEFT JOIN iceberg.core.equipment e ON s.asset_code = e.asset_code AND s.load_id = e.load_id
WHERE s.seq = 1 AND s.is_valid AND s.score >= 0.103;

-- model mart.equipment_timeline | Временная шкала событий оборудования: режим, дефекты, ремонт, подтверждённый отказ, работы и качество. Ось времени источника указана явно.
SELECT asset_code, 'Технологическое событие' AS event_kind, event_id AS source_id,
       started_at AS started_at, ended_at AS ended_at, 'Время источника' AS time_basis,
       concat(event_type, ': ', event_name) AS summary, load_id
FROM iceberg.core.technology_events
UNION ALL
SELECT 'E-204', 'Размеченный перегрев IIoT', concat(sensor_id, ' / ', window_start),
       try_cast(window_start AS timestamp(6)), try_cast(window_end AS timestamp(6)),
       'Время источника', 'Окно перегрева TE-204', load_id
FROM iceberg.raw.w08_overheat_20411
WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
GROUP BY sensor_id, window_start, window_end, load_id
UNION ALL
SELECT asset_code, 'Дефект', defect_id, detected_at, cast(NULL AS timestamp(6)),
       'Время источника', defect_name, load_id
FROM iceberg.core.defects
UNION ALL
SELECT asset_code, 'Ремонтный наряд', repair_id, planned_start, planned_finish,
       'План, время источника', repair_name, load_id
FROM iceberg.core.repair_orders
UNION ALL
SELECT asset_code, 'Подтверждённый отказ', repair_id, try_cast(failure_ts AS timestamp(6)),
       cast(NULL AS timestamp(6)), 'Время источника', concat('Наряд ', repair_id), load_id
FROM iceberg.raw.w10_failures_20261001_20261231
WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
UNION ALL
SELECT null, 'Приёмка партии', q.batch_id, q.sampled_at, cast(NULL AS timestamp(6)),
       'Время источника', concat('ПТР ', cast(q.result AS varchar), ' ', q.unit, ' / ', q.recorded_decision), q.load_id
FROM iceberg.core.quality_samples q
JOIN iceberg.core.batches b ON q.batch_id = b.batch_id AND q.load_id = b.load_id
WHERE q.variable_id = '20401' AND q.sample_point = 'FINAL' AND q.recorded_decision IS NOT NULL
  AND q.sampled_at = date_add(
      'millisecond', cast(round(date_diff('millisecond', b.started_at, b.ended_at) * 0.85e0) AS bigint), b.started_at)
UNION ALL
SELECT asset_code, 'Промышленный прогон', trial_id, started_at, ended_at,
       'Время источника', coalesce(project_name, trial_id), load_id
FROM iceberg.core.production_trials WHERE started_at IS NOT NULL
UNION ALL
SELECT asset_code, 'Наряд-допуск', permit_number,
       cast(started_at_utc AS timestamp(6)), cast(ended_at_utc AS timestamp(6)),
       'UTC', concat(work_type, ' / ', permit_status), load_id
FROM iceberg.core.work_permits;

-- model mart.esg_monthly | Удельное потребление по месяцу, бизнес-план и отклонение. Расход аппарата распределён в витрине; это не отдельный счётчик.
WITH intensity AS (
    SELECT *,
       cast(actual_energy_kwh AS double) / nullif(cast(actual_production_t AS double), 0) AS actual_kwh_per_t,
       cast(planned_at_actual_output_kwh AS double) / nullif(cast(actual_production_t AS double), 0) AS plan_at_actual_kwh_per_t,
       cast(business_plan_energy_kwh AS double) / nullif(cast(planned_production_t AS double), 0) AS business_plan_kwh_per_t
    FROM iceberg.core.energy_monthly
    WHERE plant_code = '9011'
)
SELECT *, 100.0 * (actual_kwh_per_t / nullif(business_plan_kwh_per_t, 0) - 1) AS business_plan_deviation_percent,
       actual_kwh_per_t > 1.05 * business_plan_kwh_per_t AS business_plan_alert
FROM intensity;
