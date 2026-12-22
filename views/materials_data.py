"""Supply assessment on the date of the selected repair or matrix cell."""

from pathlib import Path

import pandas as pd
import streamlit as st

from lakehouse.client import read_sql
from views.overview_data import worst_status
from views.repair_data import repair_assets, repair_days, repair_snapshots, repair_sources


ITEM_KEY = ["client", "reservation", "position"]
RANK = {"critical": 0, "watch": 1, "unknown": 2, "normal": 3, "no_orders": 4}


@st.cache_data(ttl=120, show_spinner=False)
def supply_sources():
    items = read_sql(Path(__file__).with_name("materials.sql").read_text(encoding="utf-8"))
    if items.duplicated(ITEM_KEY).any():
        raise ValueError("Повтор позиции резервирования в связях SAP")
    dates = ("required_on", "order_created", "request_created", "purchased_on",
             "planned_on", "confirmed_at", "confirmed_on", "posted_on", "recorded_on")
    for field in dates:
        items[field] = pd.to_datetime(items[field])
    for field in ("required_qty", "receipt_qty", "ordered_qty", "stock_qty"):
        items[field] = pd.to_numeric(items[field], errors="coerce").astype(float)
    return items


def assess(rows):
    day = rows.day
    known = rows.request_created.le(day) & rows.order_created.le(day)
    ordered = known & rows.purchased_on.le(day) & rows.purchase_order.notna()
    confirmed = ordered & rows.confirmed_at.le(day)
    receipt_seen = ordered & rows.posted_on.le(day) & rows.recorded_on.le(day)
    receipt = receipt_seen & rows.receipt_qty.notna()
    valid = known & ordered & rows.required_on.notna() & rows.required_qty.gt(0)
    # A missing posting is evidence of no confirmed receipt. Ambiguous movement
    # documents must not be used to calculate a shortfall or fulfilment.
    ambiguous = (rows.posting_count.gt(1) & ~receipt) | (receipt_seen & ~receipt)
    enough = receipt & rows.receipt_qty.ge(rows.required_qty)
    on_time = enough & rows.posted_on.le(rows.required_on)
    late_fact = enough & rows.posted_on.gt(rows.required_on)
    overdue = ~enough & rows.required_on.lt(day)
    expected = rows.confirmed_on.where(confirmed).combine_first(rows.planned_on.where(ordered))
    forecast = ~enough & expected.gt(rows.required_on)

    rows = rows.assign(status="unknown", reason="Недостаточно данных для оценки поставки",
                       ordered=ordered, confirmed=confirmed, receipt_seen=receipt)
    rows.loc[on_time, ["status", "reason"]] = "normal", "Объём поставлен к дате потребности"
    rows.loc[late_fact, ["status", "reason"]] = "watch", "Полный объём поступил позже даты потребности"
    rows.loc[forecast, ["status", "reason"]] = "watch", "Ожидаемая поставка позже даты потребности"
    rows.loc[overdue, ["status", "reason"]] = "watch", "Срок потребности прошёл, полного прихода нет"
    urgent = overdue & rows.waiting & rows.priority.isin([1, 2]) & ~rows.shared_order
    urgent &= rows.planned_start.lt(day + pd.Timedelta(days=1))
    rows.loc[urgent, ["status", "reason"]] = "critical", "Срочный наряд ждёт материал после планового старта"
    rows.loc[~valid | ambiguous | ~rows.covered, ["status", "reason"]] = "unknown", "Недостаточно данных для оценки поставки"
    return rows


@st.cache_data(ttl=120, max_entries=8, show_spinner=False)
def supply_snapshots(line, interval):
    assets, orders, _ = repair_sources()
    assets = repair_assets(assets, line)
    if assets.empty:
        return pd.DataFrame()
    repairs = repair_snapshots(line, interval)
    repairs = repairs[~repairs.state.eq("CANCELLED")]
    repairs = repairs[["repair_id", "asset_code", "sap_order", "day", "priority",
                       "planned_start", "waiting", "covered"]].copy()
    repairs["plant_code"] = line[0]
    shared = orders.groupby("sap_order").repair_id.nunique().gt(1)
    repairs["shared_order"] = repairs.sap_order.map(shared).fillna(False)
    items = supply_sources()
    rows = repairs.merge(items, on=["plant_code", "sap_order"], how="left")
    return assess(rows)


@st.cache_data(ttl=120, max_entries=8, show_spinner=False)
def supply_days(line, interval):
    base = repair_days(line, interval)
    if base.empty:
        return base[["day", "domain", "status", "reason"]]
    rows = supply_snapshots(line, interval)
    # Include uncertain repair days as unknown. Only an observed absence of
    # relevant repairs can produce the neutral no-orders state.
    grouped = rows.groupby(["day", "asset_code"]).status.agg(worst_status).rename("supply_status")
    base = base.merge(grouped, left_on=["day", "domain"], right_index=True, how="left")
    empty = base.covered & base.supply_status.isna()
    base["status"] = base.supply_status.fillna("unknown")
    base.loc[empty, "status"] = "no_orders"
    reasons = {
        "critical": "Есть срочный наряд в ожидании материалов с просроченной потребностью.",
        "watch": "Есть просроченная потребность, отставание поставки или риск по дате.",
        "normal": "По оценённым позициям полный приход подтверждён в срок.",
        "unknown": "Не хватает сведений о наряде, потребности или поставке.",
        "no_orders": "Нет актуальных нарядов.",
    }
    return base[["day", "domain", "status"]].assign(reason=base.status.map(reasons))


def supply_domain_statuses(line, interval):
    rows = supply_days(line, interval)
    return {
        day: (status, f"{group.loc[group.status.eq(status), 'reason'].iloc[0]} "
                      f"Агрегатов с этим статусом — {int(group.status.eq(status).sum())}.")
        for day, group in rows.groupby("day")
        for status in [worst_status(group.status)]
    }
