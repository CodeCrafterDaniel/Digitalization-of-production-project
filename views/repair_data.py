"""Historical repair statuses and order details from the active lakehouse load."""

import pandas as pd
import streamlit as st

from lakehouse.client import read_sql
from views.overview_data import worst_status


WORK_COMPLETE = ("DONE", "CLOSED", "CANCELLED")
ASSESSMENT_RANK = {"critical": 0, "watch": 1, "unknown": 2, "normal": 3, "no_orders": 4}
SLA_HOURS = {1: 24, 2: 72, 3: 30 * 24, 4: 365 * 24}
ACTIVE = "load_id = (SELECT load_id FROM iceberg.audit.active_load)"


@st.cache_data(ttl=120, max_entries=1, show_spinner=False)
def repair_sources():
    assets = read_sql(f"SELECT asset_code, asset_name, unit_name, plant_code FROM iceberg.core.equipment WHERE {ACTIVE}")
    orders = read_sql(f"""
        SELECT repair_id, sap_order, asset_code, repair_name, repair_type, priority, priority_name,
               created_at, planned_start, planned_finish, planned_work_hours
        FROM iceberg.core.repair_orders WHERE {ACTIVE}
    """)
    history = read_sql(f"""
        SELECT h.id AS change_id, h.repair_id, try_cast(h.created_at AS timestamp(6)) AS changed_at,
               try_cast(h.tech_load_ts AS timestamp(6)) AS loaded_at,
               s.code AS state, s.name AS state_name, h.comment, l.name AS recorded_cause
        FROM iceberg.raw.w09_repair_status_history h
        LEFT JOIN iceberg.raw.w09_rf_repair_statuses s ON h.status_id=s.id AND h.load_id=s.load_id
        LEFT JOIN iceberg.raw.w09_rf_net_working_time_losses l
          ON h.net_working_time_loss_id=l.id AND h.load_id=l.load_id
        WHERE h.{ACTIVE} AND lower(h.tech_is_deleted)='false'
    """)
    for frame, fields in ((orders, ("created_at", "planned_start", "planned_finish")),
                          (history, ("changed_at", "loaded_at"))):
        for field in fields:
            frame[field] = pd.to_datetime(frame[field])
    return assets, orders, history


def repair_assets(assets, line):
    if line is None:
        return assets
    plant, unit = line
    return assets[assets.plant_code.eq(plant) & assets.unit_name.isin((unit, f"Линия {unit}"))]


@st.cache_data(ttl=120, max_entries=8, show_spinner=False)
def repair_snapshots(line, interval):
    assets, orders, history = repair_sources()
    assets = repair_assets(assets, line)
    days = pd.DataFrame({"day": pd.date_range(*interval)})
    source_start = history.changed_at.dt.normalize().min()
    source_end = history.loaded_at.max()
    scoped = orders[orders.asset_code.isin(assets.asset_code)]
    snapshots = scoped.merge(days, how="cross")
    snapshots["cutoff"] = snapshots.day + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    changes = history.dropna(subset=["changed_at"]).sort_values(["changed_at", "change_id"])
    snapshots = pd.merge_asof(
        snapshots.sort_values("cutoff"), changes[["repair_id", "changed_at", "state", "state_name"]],
        by="repair_id", left_on="cutoff", right_on="changed_at",
    )
    plan_in_day = snapshots.planned_start.le(snapshots.cutoff) & snapshots.planned_finish.gt(snapshots.day)
    created = snapshots.created_at.le(snapshots.cutoff)
    # A planned window or an inconsistent early history entry cannot establish creation.
    snapshots = snapshots[created].copy()
    snapshots["covered"] = snapshots.day.ge(source_start) & snapshots.cutoff.le(source_end)
    snapshots["unfinished"] = snapshots.state.notna() & ~snapshots.state.isin(WORK_COMPLETE)
    plan_valid = snapshots.planned_start.notna() & snapshots.planned_finish.ge(snapshots.planned_start)
    snapshots["overdue"] = snapshots.unfinished & plan_valid & snapshots.cutoff.gt(snapshots.planned_finish)
    snapshots["waiting"] = snapshots.state.eq("WAITING_MATERIALS")
    blocked_after_start = snapshots.waiting & snapshots.cutoff.gt(snapshots.planned_start)
    snapshots["critical"] = snapshots.priority.isin((1, 2)) & (snapshots.overdue | blocked_after_start)
    snapshots["uncertain"] = snapshots.state.isna() | (snapshots.unfinished & (~plan_valid | snapshots.priority.isna()))
    snapshots["relevant"] = (
        snapshots.unfinished | snapshots.state.isna() | plan_in_day.reindex(snapshots.index)
        | snapshots.changed_at.ge(snapshots.day)
    )
    snapshots = snapshots[snapshots.relevant].copy()
    snapshots["status"] = "normal"
    snapshots.loc[snapshots.uncertain, "status"] = "unknown"
    snapshots.loc[snapshots.overdue | (snapshots.waiting & snapshots.planned_start.notna()), "status"] = "watch"
    snapshots.loc[snapshots.critical, "status"] = "critical"
    snapshots.loc[~snapshots.covered, "status"] = "unknown"
    return snapshots


@st.cache_data(ttl=120, max_entries=12, show_spinner=False)
def repair_days(line, interval):
    assets, _, history = repair_sources()
    days = pd.date_range(*interval)
    index = pd.MultiIndex.from_product([days, repair_assets(assets, line).asset_code], names=["day", "domain"])
    snapshots = repair_snapshots(line, interval)
    observed = snapshots[snapshots.covered].copy()
    observed["other_alert"] = observed.status.eq("watch") & ~observed.waiting
    counts = observed.groupby(["day", "asset_code"]).agg(
        assessed=("status", worst_status), total=("repair_id", "size"), critical=("critical", "sum"),
        overdue=("overdue", "sum"), waiting=("waiting", "sum"), other_alert=("other_alert", "sum"),
    ).reindex(index).reset_index()
    covered = counts.day.ge(history.changed_at.dt.normalize().min()) & (
        counts.day + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    ).le(history.loaded_at.max())
    counts["status"] = counts.assessed.fillna("no_orders").where(covered, "unknown")
    counts["covered"] = covered
    for field in ("total", "critical", "overdue", "waiting", "other_alert"):
        counts[field] = counts[field].fillna(0).astype("Int64").where(covered)
    counts["reason"] = [
        "Дата вне доступной истории ТОиР." if not is_covered else
        "Нет нарядов." if not r.total else
        "Для части работ не хватает статуса, приоритета или плановых дат." if r.status == "unknown" else
        f"Срочных требуют вмешательства: {r.critical} · Вышли за план: {r.overdue} · Ждут материалы: {r.waiting}"
        for is_covered, r in zip(covered, counts.itertuples())
    ]
    return counts


def repair_domain_statuses(line, interval):
    daily = repair_days(line, interval)
    return {
        day: (worst_status(rows.status),
              f"Вышли за план: {rows.overdue.sum()} · Срочных требуют вмешательства: {rows.critical.sum()} · "
              f"Ждут материалы: {rows.waiting.sum()}" if rows.status.ne("unknown").any()
              else "Недостаточно данных для оценки нарядов.")
        for day, rows in daily.groupby("day", sort=False)
    }


def summarize_operations(log):
    rows = []
    for operation_id, events in log.groupby("operation_id", sort=False):
        operation = events.iloc[0]
        started = last_stop = open_since = None
        state = state_name = None
        hours = 0.0
        for event in events.dropna(subset=["changed_at", "state"]).itertuples():
            state, state_name = event.state, event.state_name
            if state == "IN_PROGRESS":
                if open_since is None:
                    open_since = event.changed_at
                    if started is None:
                        started = open_since
            elif open_since is not None:
                hours += (event.changed_at - open_since).total_seconds() / 3600
                last_stop, open_since = event.changed_at, None
        rows.append({
            "operation_id": operation_id, "name": operation["name"],
            "planned_duration": operation.planned_duration,
            "planned_duration_unit_of_measure": operation.planned_duration_unit_of_measure,
            "started_at": started, "accounted_until": last_stop, "open_since": open_since,
            "state": state, "state_name": state_name,
            "actual_hours": hours if last_stop is not None else None,
        })
    return pd.DataFrame(rows)


@st.cache_data(ttl=120, max_entries=32, show_spinner=False)
def order_details(repair_id, asset_code, sap_order, cutoff):
    log = read_sql(f"""
        SELECT o.id AS operation_id, o.name, o.planned_duration, o.planned_duration_unit_of_measure,
               try_cast(h.created_at AS timestamp(6)) AS changed_at, s.code AS state, s.name AS state_name
        FROM iceberg.raw.w09_operations o
        LEFT JOIN iceberg.raw.w09_operation_status_history h
          ON h.operation_id=o.id AND h.load_id=o.load_id AND lower(h.tech_is_deleted)='false'
         AND try_cast(h.created_at AS timestamp(6)) < CAST(? AS timestamp(6))
        LEFT JOIN iceberg.raw.w09_rf_operation_statuses s ON h.status_id=s.id AND h.load_id=s.load_id
        WHERE o.{ACTIVE} AND o.repair_id=? AND lower(o.tech_is_deleted)='false'
          AND try_cast(o.created_at AS timestamp(6)) < CAST(? AS timestamp(6))
        ORDER BY o.id, changed_at, try_cast(h.id AS bigint), h.id
    """, [cutoff.isoformat(sep=" "), repair_id, cutoff.isoformat(sep=" ")])
    operations = summarize_operations(log)
    defects = read_sql(f"""
        SELECT defect_id, defect_name, detected_at
        FROM iceberg.core.defects WHERE {ACTIVE} AND asset_code=? AND sap_order=?
        ORDER BY detected_at
    """, [asset_code, sap_order])
    materials = read_sql(f"""
        SELECT DISTINCT material_code, material_name, reservation, reservation_position, required_on,
               required_quantity, quantity_unit, planned_receipt, confirmed_receipt,
               CASE WHEN receipt_posting_date < CAST(? AS date) THEN receipt_posting_date END AS receipt_posting_date
        FROM iceberg.core.material_requirements WHERE {ACTIVE} AND sap_order=?
        ORDER BY required_on, reservation, reservation_position
    """, [cutoff.date().isoformat(), sap_order])
    return operations, defects, materials
