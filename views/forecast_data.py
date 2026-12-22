"""Historical prediction and outcome evidence for the 14-day failure model."""

import pandas as pd
import streamlit as st

from lakehouse.client import read_sql
from views.overview_data import worst_status
from views.repair_data import ACTIVE, repair_assets, repair_sources


MODEL = "pdm_bearing_failure_14d"
THRESHOLD = 0.103
RISK = "failure_risk_14d"
RUL = "rul_days"
HOURS_PER_DAY = 24


@st.cache_data(ttl=120, show_spinner=False)
def forecast_sources():
    scores = read_sql(f"""
        SELECT execution_id, prediction_key AS asset_code, prediction_name AS kind,
               model_name, model_version_id AS version, deploy_id,
               try_cast(is_valid AS boolean) AS valid,
               try_cast(data_time AS timestamp(6)) AS measured_at,
               try_cast(calculation_time AS timestamp(6)) AS available_at,
               try_cast(from_time AS timestamp(6)) AS horizon_start,
               try_cast(to_time AS timestamp(6)) AS horizon_end,
               try_cast(value_number AS double) AS value
        FROM iceberg.raw.w10_model_predict WHERE {ACTIVE}
    """)
    outcomes = read_sql(f"""
        SELECT asset_code, repair_id, sap_order,
               try_cast(failure_ts AS timestamp(6)) AS occurred_at,
               try_cast(downtime_hours AS double) AS downtime_hours, confirmed_by
        FROM iceberg.raw.w10_failures_20261001_20261231 WHERE {ACTIVE}
    """)
    for field in ("measured_at", "available_at", "horizon_start", "horizon_end"):
        scores[field] = pd.to_datetime(scores[field])
    outcomes["occurred_at"] = pd.to_datetime(outcomes.occurred_at)
    if scores.duplicated(["execution_id", "asset_code", "kind", "measured_at"]).any():
        raise ValueError("Повтор записи прогноза")
    if outcomes.duplicated(["asset_code", "occurred_at"]).any():
        raise ValueError("Повтор подтверждённого отказа")
    return scores, outcomes


@st.cache_data(ttl=120, show_spinner=False)
def forecast_monitors(version, deployment, as_of):
    return read_sql(f"""
        SELECT monitor_name, current_state, try_cast(current_value AS double) AS value,
               try_cast(time AS timestamp(6)) AS checked_at
        FROM iceberg.raw.w10_model_metric
        WHERE {ACTIVE} AND model_name = ? AND model_version_id = ? AND deploy_id = ?
            AND try_cast(time AS timestamp(6)) < ?
        ORDER BY checked_at DESC, monitor_name
    """, [MODEL, version, deployment, pd.Timestamp(as_of).to_pydatetime()])


def end_of(interval):
    return pd.Timestamp(interval[1]).normalize() + pd.Timedelta(days=1)


def model_risk(scores):
    return scores[scores.kind.eq(RISK) & scores.model_name.eq(MODEL)]


def assessable(scores):
    return (scores.valid.eq(True) & scores.value.between(0, 1)
            & scores.measured_at.notna() & scores.available_at.ge(scores.measured_at)
            & scores.horizon_start.eq(scores.measured_at)
            & scores.horizon_end.eq(scores.measured_at + pd.Timedelta(days=14)))


def known_outcomes(outcomes, asset, interval):
    return outcomes[outcomes.asset_code.eq(asset)
                    & outcomes.occurred_at.ge(pd.Timestamp(interval[0]))
                    & outcomes.occurred_at.lt(end_of(interval))].sort_values("occurred_at")


def matching_failures(prediction, outcomes, cutoff):
    """Match only same-asset outcomes strictly after issue and within the source horizon."""
    if not prediction.usable:
        return outcomes.iloc[0:0]
    return outcomes[outcomes.asset_code.eq(prediction.asset_code)
                    & outcomes.occurred_at.gt(max(prediction.horizon_start, prediction.available_at))
                    & outcomes.occurred_at.le(prediction.horizon_end)
                    & outcomes.occurred_at.lt(cutoff)].sort_values("occurred_at")


@st.cache_data(ttl=120, max_entries=12, show_spinner=False)
def forecast_days(line, interval):
    assets = repair_assets(repair_sources()[0], line)
    index = pd.MultiIndex.from_product([pd.date_range(*interval), assets.asset_code], names=["day", "domain"])
    scores, outcomes = forecast_sources()
    risk = model_risk(scores)
    risk = risk[assessable(risk) & risk.asset_code.isin(assets.asset_code)].copy()
    risk["day"] = risk.measured_at.dt.normalize()
    # A forecast issued the following day is not evidence in the earlier matrix cell.
    risk = risk[risk.available_at.lt(risk.day + pd.Timedelta(days=1))]
    peak = risk.groupby(["day", "asset_code"]).value.agg(["max", "count"])
    count = risk.groupby(["day", "asset_code"]).measured_at.nunique()
    daily = peak.assign(hours=count).reindex(index).reset_index()
    daily["status"] = "unknown"
    daily.loc[daily.hours.eq(HOURS_PER_DAY), "status"] = "normal"
    daily.loc[daily["max"].ge(THRESHOLD), "status"] = "watch"
    daily["reason"] = "Недостаточно валидных почасовых прогнозов."
    evaluated = daily.status.ne("unknown")
    daily.loc[evaluated, "reason"] = daily.loc[evaluated].apply(
        lambda row: f"Максимальный валидный скор {row['max']:.3f}. Порог {THRESHOLD:.3f}. "
                    f"Валидных часов {row.hours:.0f}/{HOURS_PER_DAY}.", axis=1
    )
    for event in outcomes.itertuples():
        matched = daily.day.eq(event.occurred_at.normalize()) & daily.domain.eq(event.asset_code)
        daily.loc[matched, "status"] = "critical"
        daily.loc[matched, "reason"] = f"Подтверждённый отказ в {event.occurred_at:%H:%M}. Наряд № {event.repair_id}."
    return daily[["day", "domain", "status", "reason"]]


def forecast_domain_statuses(line, interval):
    days = forecast_days(line, interval)
    result = {}
    for day, rows in days.groupby("day"):
        status = worst_status(rows.status)
        highest = rows[rows.status.eq(status)]
        example = highest.iloc[0]
        result[day] = (status, f"{example.domain} · {example.reason}" if len(highest) == 1
                       else f"Агрегатов с этим статусом — {len(highest)}. {example.domain} · {example.reason}")
    return result


def asset_forecasts(asset, interval):
    scores, _ = forecast_sources()
    risk = model_risk(scores)
    rows = risk[risk.asset_code.eq(asset)
                & risk.measured_at.ge(pd.Timestamp(interval[0]))
                & risk.measured_at.lt(end_of(interval))
                & risk.available_at.lt(end_of(interval))].copy()
    rows["usable"] = assessable(rows)
    return rows.sort_values(["measured_at", "available_at", "execution_id"]).reset_index(drop=True)
