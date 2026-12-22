"""Reconcile the materials drilldown against the active Track A load."""

from datetime import date

from views.materials import order_items
from views.materials_data import ITEM_KEY, supply_days, supply_snapshots, supply_sources


LINE = ("9011", "EXT-02")


def item_as_of(day, pos="0001"):
    order, items = order_items(LINE, "510010", "E-204", (day, day))
    if order is None or items.empty:
        return None
    return items.set_index("position").loc[pos]


def main():
    items = supply_sources()
    assert len(items) == 14542
    assert not items.duplicated(ITEM_KEY).any()
    assert items.purchase_order.notna().all()
    assert items.receipt_qty.eq(items.required_qty).all()
    assert items.posted_on.gt(items.required_on).sum() == 9274
    assert items.stock_qty.isna().sum() == 2166

    assert item_as_of(date(2026, 10, 24)) is None
    before_gr = item_as_of(date(2026, 10, 25))
    assert before_gr.status == "watch" and before_gr.confirmed and not before_gr.receipt_seen
    blocked = item_as_of(date(2026, 10, 26))
    assert blocked.status == "critical" and not blocked.receipt_seen
    received = item_as_of(date(2026, 11, 4))
    assert received.status == "watch" and received.receipt_seen
    assert received.purchase_order == "4500013340" and received.purchase_position == "10"
    assert received.receipt_doc == "5000013340" and received.receipt_qty == 26
    assert received.required_on.date() == date(2026, 10, 25)
    assert received.posted_on.date() == date(2026, 11, 4)

    interval = date(2026, 10, 1), date(2026, 12, 31)
    daily = supply_days(LINE, interval)
    assert len(daily) == 9 * 92
    assert set(daily.status) == {"no_orders", "unknown", "watch", "critical"}
    assert supply_days(("9011", "EXT-01"), interval).empty
    snapshots = supply_snapshots(LINE, interval)
    assert not snapshots[snapshots.status.eq("critical")].shared_order.any()
    on_time = snapshots[snapshots.status.eq("normal")].iloc[0]
    assert on_time.receipt_seen and on_time.posted_on <= on_time.required_on
    print("Контроль пройден. Пример своевременного прихода:",
          on_time.asset_code, on_time.repair_id, on_time.purchase_order, on_time.posted_on.date())


if __name__ == "__main__":
    main()
