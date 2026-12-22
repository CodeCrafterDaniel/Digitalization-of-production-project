"""Evidence for the Equipment and sensors domain from the active lakehouse load."""

from datetime import timedelta

import pandas as pd
import streamlit as st

from lakehouse.client import read_sql
from views.overview_data import worst_status


FAILURE = "Подтверждённый отказ"
OVERHEAT = "Размеченный перегрев IIoT"
NO_ASSESSMENT = "За этот день нет подтверждённых сигналов. Оценка по датчикам ещё не настроена."


@st.cache_data(ttl=60, max_entries=1, show_spinner=False)
def equipment_evidence():
    frame = read_sql("""
        SELECT e.plant_code, e.unit_name, e.asset_code, e.asset_name, e.technical_place,
               e.criticality, e.brand_name, e.serial_number,
               t.event_kind, t.source_id, t.started_at, t.ended_at, t.summary
        FROM iceberg.core.equipment e
        LEFT JOIN iceberg.mart.equipment_timeline t
               ON t.load_id = e.load_id AND t.asset_code = e.asset_code
              AND t.event_kind IN ('Подтверждённый отказ', 'Размеченный перегрев IIoT')
              AND t.started_at IS NOT NULL
        WHERE e.load_id = (SELECT load_id FROM iceberg.audit.active_load)
        ORDER BY e.asset_code, t.started_at
    """)
    frame["started_at"] = pd.to_datetime(frame["started_at"])
    frame["ended_at"] = pd.to_datetime(frame["ended_at"])
    return frame


def equipment_on_line(evidence, line):
    if evidence is None:
        return None
    plant, unit = line
    return evidence[evidence["plant_code"].eq(plant) & evidence["unit_name"].eq(f"Линия {unit}")]


def equipment_events(frame, interval):
    start = pd.Timestamp(interval[0])
    end = pd.Timestamp(interval[1]) + pd.Timedelta(days=1)
    return frame[
        (frame["started_at"] < end)
        & ((frame["started_at"] >= start) | (frame["ended_at"] > start))
    ].sort_values("started_at")


def daily_equipment(frame, interval):
    """Use recorded evidence only. A day without evidence has no health assessment."""
    days = pd.date_range(*interval, name="day")
    codes = frame["asset_code"].unique()
    daily = pd.DataFrame(index=pd.MultiIndex.from_product([days, codes], names=["day", "domain"]))
    daily["status"] = "unknown"
    daily["reason"] = NO_ASSESSMENT
    for event in equipment_events(frame, interval).itertuples():
        first = max(event.started_at.normalize(), days[0])
        finish = event.started_at
        if pd.notna(event.ended_at) and event.ended_at > event.started_at:
            finish = event.ended_at - pd.Timedelta(nanoseconds=1)
        last = min(finish.normalize(), days[-1])
        is_failure = event.event_kind == FAILURE
        status = "critical" if is_failure else "watch"
        if is_failure:
            reason = f"Подтверждённый отказ в {event.started_at:%H:%M}. {event.summary}."
        else:
            reason = f"Размеченный перегрев TE‑204 с {event.started_at:%H:%M}"
            reason += f" до {event.ended_at:%H:%M}." if pd.notna(event.ended_at) else "."
        for day in pd.date_range(first, last):
            key = (day, event.asset_code)
            if daily.at[key, "status"] != "critical":
                daily.loc[key, ["status", "reason"]] = status, reason
    return daily.reset_index()


def equipment_domain_statuses(frame, interval):
    if frame is None or frame.empty:
        return {}
    result = {}
    for day, assets in daily_equipment(frame, interval).groupby("day", sort=False):
        status = worst_status(assets["status"])
        marked = assets[assets["status"].eq(status)]
        reason = NO_ASSESSMENT if status == "unknown" else " ".join(
            f"{row.domain} · {row.reason}" for row in marked.itertuples()
        )
        result[day] = (status, reason)
    return result


@st.cache_data(ttl=60, max_entries=16, show_spinner=False)
def te204_readings(start, end):
    exclusive_end = end + timedelta(days=1)
    frame = read_sql(f"""
        SELECT sampled_at, reading, critical_high
        FROM iceberg.core.sensor_readings
        WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
          AND asset_code = 'E-204' AND tag = 'TE-204'
          AND reading IS NOT NULL
          AND sampled_at >= TIMESTAMP '{start.isoformat()} 00:00:00'
          AND sampled_at < TIMESTAMP '{exclusive_end.isoformat()} 00:00:00'
        ORDER BY sampled_at
    """)
    frame["sampled_at"] = pd.to_datetime(frame["sampled_at"])
    return frame
