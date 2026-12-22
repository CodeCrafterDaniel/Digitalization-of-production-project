"""Daily production figures and the status contract for the workshop overview."""

from __future__ import annotations

from datetime import date
from numbers import Real

import pandas as pd
import streamlit as st

from lakehouse.client import read_sql


DOMAINS = {
    "equipment": "Оборудование и датчики",
    "repair": "Ремонт и ТОиР",
    "materials": "Материалы и снабжение",
    "forecast": "Прогноз отказов",
    "quality": "Качество продукции",
    "safety": "Промбезопасность",
    "esg": "Энергия и экология",
}

# The stronger foreground accompanies the subtler plot background.
STATUS_LABELS = {
    "normal": "В норме",
    "watch": "Требует внимания",
    "critical": "Критично",
    "unknown": "Нет оценки",
    "no_orders": "Нет событий",
}
STATUS_BACKGROUND = {
    "normal": "#e5f2e9",
    "watch": "#fff0d6",
    "critical": "#f8dde2",
    "unknown": "#eef1f5",
    "no_orders": "#f8f9fb",
}
STATUS_INK = {
    "normal": "#24764d",
    "watch": "#97550c",
    "critical": "#ad304c",
    "unknown": "#657489",
    "no_orders": "#8793a1",
}

# Illustrative marks for the EXT-02 scenario. They are never used as production evidence.
DEMO_MARKS = {
    ("safety", "11.14"): ("watch", "Пример замечания по наряду-допуску."),
}
UNKNOWN_REASON = "Источник дневных статусов ещё не подключён."
MAX_DAILY_STATUS_DAYS = 31


@st.cache_data(ttl=60, max_entries=1, show_spinner=False)
def production_daily() -> pd.DataFrame:
    frame = read_sql("""
        SELECT plant_code, unit_code, production_date,
               CAST(actual_t AS double) AS actual_t,
               CAST(operational_plan_t AS double) AS plan_t,
               coalesce(missing_plan_rows, 0) AS missing_plan_rows
        FROM iceberg.mart.production_daily
        WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
          AND production_date IS NOT NULL AND unit_code IS NOT NULL
        ORDER BY plant_code, unit_code, production_date
    """)
    frame["day"] = pd.to_datetime(frame["production_date"])
    frame.loc[frame["missing_plan_rows"].gt(0), "plan_t"] = None
    return frame


def select_period(frame: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    return frame.loc[frame["day"].between(pd.Timestamp(start), pd.Timestamp(end))]


def calendar_series(frame: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Keep absent days in the chart and never infer their production."""
    return (
        frame.set_index("day")[["actual_t", "plan_t"]]
        .reindex(pd.date_range(start, end, name="day"))
        .reset_index()
    )


def production_totals(frame: pd.DataFrame) -> dict:
    paired = frame.dropna(subset=["actual_t", "plan_t"])
    comparable_plan = paired["plan_t"].sum()
    delta = (paired["actual_t"] - paired["plan_t"]).sum(min_count=1)
    return {
        "plan": frame["plan_t"].sum(min_count=1),
        "actual": frame["actual_t"].sum(min_count=1),
        "delta": delta,
        "ratio": 100 * paired["actual_t"].sum() / comparable_plan if comparable_plan > 0 else None,
        "paired_days": len(paired),
        "days": len(frame),
    }


def daily_statuses(dates: pd.Series, demo: bool, unit: str, equipment=None, repair=None, supply=None, forecast=None, quality=None) -> pd.DataFrame:
    """Adapters for future real signals must emit these same day/domain columns."""
    rows = []
    for day in dates:
        for domain in DOMAINS:
            status, reason = "unknown", UNKNOWN_REASON
            if domain == "equipment":
                status, reason = (equipment or {}).get(day, (status, "Нет данных для оценки оборудования."))
            elif domain == "repair":
                status, reason = (repair or {}).get(day, (status, "Нет данных для оценки нарядов."))
            elif domain == "materials":
                status, reason = (supply or {}).get(day, (status, "Нет данных для оценки снабжения."))
            elif domain == "forecast":
                status, reason = (forecast or {}).get(day, (status, "Нет данных для оценки прогноза."))
            elif domain == "quality":
                status, reason = (quality or {}).get(day, (status, "Нет данных для оценки качества продукции."))
            elif demo and unit == "EXT-02":
                if domain == "esg":
                    reason = "Для ESG предусмотрен месячный статус."
                else:
                    status, reason = DEMO_MARKS.get(
                        (domain, day.strftime("%m.%d")), ("normal", "Пример дня без отклонений.")
                    )
            rows.append((day, domain, status, reason))
    return pd.DataFrame(rows, columns=["day", "domain", "status", "reason"])


def worst_status(values) -> str:
    statuses = set(values)
    for status in ("critical", "watch", "unknown", "normal", "no_orders"):
        if status in statuses:
            return status
    return "unknown"


def period_summary(statuses: pd.DataFrame) -> list:
    summary = []
    for domain, label in DOMAINS.items():
        days = statuses.loc[statuses["domain"] == domain, "status"]
        summary.append((label, worst_status(days), status_counts(days)))
    return summary


def status_counts(values: pd.Series) -> str:
    counts = values.value_counts()
    status = worst_status(counts.index)
    if status == "critical":
        return f"Дней с критическими сигналами — {counts['critical']}"
    if status == "watch":
        return f"Дней с предупреждениями — {counts['watch']}"
    if status == "normal":
        return f"Дней в норме — {counts['normal']}"
    if status == "no_orders":
        return "Нет событий"
    return f"Дней с оценкой — {len(values) - counts.get('unknown', 0)} из {len(values)}"


def status_periods(details: pd.DataFrame, weekly: bool) -> pd.DataFrame:
    """Group the dates already inside the selection by weeks ending on Sunday."""
    if not weekly:
        return details.assign(start=details["day"], end=details["day"])

    weeks = details["day"].dt.to_period("W-SUN")
    return details.groupby([weeks.rename("week"), "domain"], as_index=False).agg(
        start=("day", "min"),
        end=("day", "max"),
        status=("status", worst_status),
        reason=("status", status_counts),
    )


def brush_dates(selection: dict, first: date, last: date) -> tuple[date, date] | None:
    values = selection.get("plot_time") or selection.get("x")
    if not isinstance(values, (tuple, list)) or len(values) != 2:
        return None

    timestamps = [
        pd.to_datetime(value, unit="ms" if isinstance(value, Real) else None, utc=True, errors="coerce")
        for value in values
    ]
    if any(pd.isna(value) for value in timestamps):
        return None
    left, right = sorted(timestamps)
    # A boundary at midnight is the end of the preceding day's band.
    if right > left:
        right -= pd.Timedelta(nanoseconds=1)
    start, end = max(first, left.date()), min(last, right.date())
    return (start, end) if start <= end else None
