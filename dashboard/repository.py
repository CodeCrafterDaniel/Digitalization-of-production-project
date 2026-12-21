"""Trino access. No CSV/JSON fallback; the active delivery is explicit."""
from dataclasses import dataclass
import os
import pandas as pd
import requests
from trino.dbapi import connect
from trino.auth import BasicAuthentication

@dataclass(frozen=True)
class Settings:
    host: str = '127.0.0.1'
    port: int = 8081
    user: str = 'streamlit_reader'
    scheme: str = 'http'
    password: str = ''

    @classmethod
    def from_env(cls):
        return cls(os.getenv('TRINO_HOST','127.0.0.1'),int(os.getenv('TRINO_PORT','8081')),
                   os.getenv('TRINO_USER','streamlit_reader'),os.getenv('TRINO_SCHEME','http'),os.getenv('TRINO_PASSWORD',''))

def query(settings,sql,params=None):
    if settings.password and settings.scheme!='https':
        raise ValueError('Пароль Trino допускается только через HTTPS.')
    session=requests.Session();session.trust_env=False
    conn=None
    try:
        conn=connect(host=settings.host,port=settings.port,user=settings.user,catalog='iceberg',schema='mart',
                     http_scheme=settings.scheme,auth=BasicAuthentication(settings.user,settings.password) if settings.password else None,
                     http_session=session,request_timeout=20,max_attempts=2)
        with conn.cursor() as cursor:
            cursor.execute(sql,params or [])
            rows=cursor.fetchall()
            return pd.DataFrame(rows,columns=[d[0] for d in cursor.description])
    finally:
        if conn is not None:conn.close()
        session.close()

# Fixed query templates, never identifiers supplied by the browser.
QUERIES={
'active':'SELECT load_id FROM iceberg.audit.active_load',
'equipment':'SELECT asset_code, asset_name, criticality FROM iceberg.core.equipment WHERE load_id = ? ORDER BY asset_code',
'period':'''SELECT min(d) AS first_date, max(d) AS last_date FROM (
 SELECT production_date AS d FROM iceberg.mart.production_daily WHERE load_id = ?
 UNION ALL SELECT cast(measured_at AS date) FROM iceberg.core.model_scores WHERE load_id = ?
 UNION ALL SELECT period_month FROM iceberg.mart.esg_monthly WHERE load_id = ?)''',
'production':'''SELECT production_date, unit_code, actual_t, operational_plan_t, business_plan_t, losses_t, missing_plan_rows
 FROM iceberg.mart.production_daily WHERE load_id = ? AND production_date BETWEEN cast(? AS date) AND cast(? AS date)
 AND (? = 'Все' OR unit_code = ?) ORDER BY production_date, unit_code''',
'attention':'''SELECT asset_code, criticality, signal_type, source_id, summary, signal_status, priority, planned_work_hours,
 event_time, risk_score, material_date_check FROM iceberg.mart.equipment_attention
 WHERE load_id = ? AND (? = 'Все' OR asset_code = ?) ORDER BY criticality NULLS LAST, priority NULLS LAST, event_time''',
'repairs':'''SELECT repair_id, asset_code, repair_type, status_code, priority, created_at, planned_start, planned_finish,
 planned_work_hours, material_date_check FROM iceberg.core.repair_orders WHERE load_id = ?
 AND (? = 'Все' OR asset_code = ?) AND cast(planned_start AS date) BETWEEN cast(? AS date) AND cast(? AS date)''',
'scores':'''SELECT asset_code, measured_at, model_version, score FROM iceberg.core.model_scores
 WHERE load_id = ? AND is_valid AND prediction_type = 'failure_risk_14d' AND score IS NOT NULL
 AND (? = 'Все' OR asset_code = ?) AND cast(measured_at AS date) BETWEEN cast(? AS date) AND cast(? AS date)
 ORDER BY measured_at, asset_code''',
'sensors':'''SELECT asset_code, sensor_id, sensor_name, date_trunc('hour',sampled_at) AS sampled_at,
 avg(reading) AS reading, min(critical_low) AS critical_low, max(critical_high) AS critical_high, max(unit) AS unit
 FROM iceberg.core.sensor_readings WHERE load_id = ? AND (? = 'Все' OR asset_code = ?)
 AND cast(sampled_at AS date) BETWEEN cast(? AS date) AND cast(? AS date)
 GROUP BY 1,2,3,4 ORDER BY 4''',
'events':'''SELECT event_id, asset_code, event_type, tag, started_at, ended_at FROM iceberg.core.technology_events
 WHERE load_id = ? AND (? = 'Все' OR asset_code = ?) AND cast(started_at AS date) BETWEEN cast(? AS date) AND cast(? AS date)
 ORDER BY started_at''',
'quality':'''SELECT sample_id, batch_id, sample_point, sampled_at, result, control_low, control_high, spec_version, recorded_decision
 FROM iceberg.core.quality_samples WHERE load_id = ? AND variable_id = '20401' AND sample_point IN ('FINAL','RETEST')
 AND cast(sampled_at AS date) BETWEEN cast(? AS date) AND cast(? AS date) ORDER BY sampled_at''',
'esg':'''SELECT * FROM iceberg.mart.esg_monthly WHERE load_id = ? AND production_name = ?
 AND period_month BETWEEN cast(? AS date) AND cast(? AS date) ORDER BY period_month''',
'energy_objects':'''SELECT DISTINCT production_name FROM iceberg.mart.esg_monthly WHERE load_id = ? ORDER BY 1''',
'ecology':'''SELECT period_month, metric_name, metric_code, unit, co2_source, actual_value, plan_value, target_direction
 FROM iceberg.core.ecology_monthly WHERE load_id = ? AND plant_name = 'Томскнефтехим' AND production_name = ?
 AND period_month BETWEEN cast(? AS date) AND cast(? AS date) ORDER BY period_month, metric_code, co2_source''',
'permits':'''SELECT permit_id, asset_code, permit_number, work_type, permit_status, started_at_utc, ended_at_utc
 FROM iceberg.core.work_permits WHERE load_id = ? AND (? = 'Все' OR asset_code = ?)
 AND cast(started_at_utc AS date) BETWEEN cast(? AS date) AND cast(? AS date) ORDER BY started_at_utc''',
'timeline':'''SELECT asset_code,event_kind,source_id,started_at,ended_at,time_basis,summary FROM iceberg.mart.equipment_timeline
 WHERE load_id = ? AND (? = 'Все' OR asset_code = ?)
 AND cast(started_at AS date) BETWEEN cast(? AS date) AND cast(? AS date)
 AND (? = 'UTC' AND time_basis = 'UTC' OR ? = 'Источник' AND time_basis <> 'UTC') ORDER BY started_at''',
'dq':'''SELECT table_name, check_name, description, failed_rows, status, checked_at_ms FROM (
 SELECT *, row_number() OVER (PARTITION BY table_name,check_name ORDER BY checked_at_ms DESC) AS rn
 FROM iceberg.audit.quality_results WHERE load_id = ?) WHERE rn = 1 ORDER BY failed_rows DESC, table_name''',
}

class Repository:
    def __init__(self, settings=None, executor=None):
        self.settings=settings or Settings.from_env();self.executor=executor or query
    def read(self,name,params=None):
        return self.executor(self.settings,QUERIES[name],params or [])
    def active_load(self):
        df=self.read('active')
        if len(df)!=1 or not df.iloc[0]['load_id']:raise ValueError('Ожидается одна активная поставка. Запустите загрузку lakehouse.')
        return str(df.iloc[0]['load_id'])
    def assert_load(self,load_id):
        if self.active_load()!=load_id:raise RuntimeError('Во время запроса сменилась поставка. Обновите экран.')
