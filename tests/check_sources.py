"""Independent, read-only CSV controls for the Track A navigation scenarios."""

import csv
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "Data_Track_A"


def rows(week, source, delimiter="|"):
    with (ROOT / f"week-{week:02d}" / f"{source}.csv").open(encoding="utf-8-sig") as file:
        yield from csv.DictReader(file, delimiter=delimiter)


def unique(source, key="id"):
    result = {}
    for row in rows(9, source):
        assert row[key] and row[key] not in result, (source, row[key])
        result[row[key]] = row
    return result


def production():
    revisions = {}
    for i, row in enumerate(rows(1, "MIV_MI_PRDNDATA", ";")):
        if row["tech_is_deleted"] == "false":
            rank = row["tech_load_ts"], int(row["lock_seq_nbr"]), i
            key = row["enty_key"]
            if key not in revisions or revisions[key][0] < rank:
                revisions[key] = rank, row
    assert len(revisions) == 460
    by_line = Counter()
    for _, row in revisions.values():
        unit = row["isun_external_id_c"]
        by_line[unit] += 1
    assert len(by_line) == 5 and set(by_line.values()) == {92}
    line = [r for _, r in revisions.values() if r["isun_external_id_c"] == "EXT-02"]
    actual = sum(Decimal(r["mi_prdndata_actual_n"]) for r in line)
    plan = sum(Decimal(r["mi_prdndata_shtrng_plan_n"]) for r in line)
    assert (actual, plan) == (Decimal("10553.0"), Decimal("11468.9"))
    assert sum(not r["mi_prdndata_shtrng_plan_n"] for _, r in revisions.values()) == 4
    print("EXT-02", actual, plan, actual - plan)


def repairs():
    assets = unique("RF_EQUIPMENTS", "external_id")
    orders = unique("REPAIRS")
    history = unique("REPAIR_STATUS_HISTORY")
    assert len(assets) == 24 and len(orders) == 2544 and len(history) == 18239
    assert all(o["equipment_external_id"] in assets for o in orders.values())
    assert all(h["repair_id"] in orders for h in history.values())
    operations = unique("OPERATIONS")
    assert all(op["repair_id"] in orders for op in operations.values())
    assert all(h["operation_id"] in operations for h in unique("OPERATION_STATUS_HISTORY").values())
    early = [h for h in history.values() if h["created_at"] < orders[h["repair_id"]]["created_at"]]
    print("History before creation", len(early), "rows for", len({h["repair_id"] for h in early}), "orders")
    codes = unique("RF_REPAIR_STATUSES")
    for number, day, expected in [
        ("510004", "2026-11-21", "DONE"), ("510004", "2026-11-22", "CLOSED"),
        ("510010", "2026-10-25", "WAITING_MATERIALS"), ("510010", "2026-10-26", "WAITING_MATERIALS"),
    ]:
        last = max((h for h in history.values() if h["repair_id"] == number and h["created_at"][:10] <= day),
                   key=lambda r: (r["created_at"], int(r["id"])))
        assert codes[last["status_id"]]["code"] == expected
    failure, = rows(10, "failures_20261001-20261231")
    order = orders[failure["repair_id"]]
    assert failure["asset_code"] == order["equipment_external_id"] == "E-204"
    assert failure["sap_order"] == order["external_id"] == "901934"
    windows = {(r["window_start"], r["window_end"]) for r in rows(8, "overheat_20411")}
    assert len(windows) == 7
    assert ("2026-11-16 08:00:00", "2026-11-16 10:00:00") in windows
    assert any(start <= failure["failure_ts"] < end for start, end in windows)


if __name__ == "__main__":
    production()
    repairs()
