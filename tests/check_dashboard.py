"""Read-only integration tests. Run in the app container against Track A."""

import logging
from datetime import date

import pandas as pd
from streamlit.testing.v1 import AppTest

from views.data_quality.queries import get_quality_checks
from views.equipment_data import equipment_evidence, equipment_on_line, equipment_domain_statuses, te204_readings
from views.overview_data import (
    brush_dates, calendar_series, production_daily, production_totals, status_periods, worst_status,
)
from views.repair import orders_for_cell
from views.repair_data import repair_sources, repair_snapshots, repair_days, order_details

logging.disable(logging.WARNING)
LINE = ("9011", "EXT-02")
Q4 = date(2026, 10, 1), date(2026, 12, 31)
WEEK = date(2026, 11, 16), date(2026, 11, 22)
FAILURE = (date(2026, 11, 21),) * 2


def check_data():
    frame = production_daily()
    assert len(frame) == 460 and frame.plan_t.isna().sum() == 4
    assert not frame.duplicated(["plant_code", "unit_code", "day"]).any()
    totals = production_totals(calendar_series(frame[frame.unit_code.eq("EXT-02")], *Q4))
    assert round(totals["actual"], 1) == 10553 and round(totals["delta"], 1) == -915.9
    assert totals["paired_days"] == 92
    assert brush_dates({"x": ["2026-11-16", "2026-11-23"]}, *Q4) == WEEK
    assert brush_dates({"x": []}, *Q4) is None
    assets = equipment_on_line(equipment_evidence(), LINE)
    assert assets.asset_code.nunique() == 9
    assert len(assets[assets.event_kind.notna()]) == 8
    statuses = equipment_domain_statuses(assets, WEEK)
    assert [statuses[pd.Timestamp(2026, 11, d)][0] for d in [16, 17, 21]] == ["watch", "unknown", "critical"]
    assert worst_status(s for s, _ in statuses.values()) == "critical"
    assert equipment_on_line(equipment_evidence(), ("9011", "EXT-01")).empty
    readings = te204_readings(*FAILURE)
    assert len(readings) == 144 and readings.sampled_at.is_unique
    print("TE-204", readings.reading.min(), readings.reading.max())
    assets, orders, history = repair_sources()
    assert len(assets) == 24 and assets.asset_code.is_unique
    assert len(orders) == 2544 and orders.repair_id.is_unique
    assert len(history) == 18239 and history.change_id.is_unique
    rows = repair_snapshots(LINE, Q4)
    assert not rows.duplicated(["day", "repair_id"]).any()
    assert (rows.created_at <= rows.cutoff).all() and (rows.changed_at.dropna() <= rows.loc[rows.changed_at.notna(), "cutoff"]).all()
    for order, stamp, state, status in [
        ("510010", "2026-10-25", "WAITING_MATERIALS", "watch"),
        ("510010", "2026-10-26", "WAITING_MATERIALS", "critical"),
        ("510004", "2026-11-21", "DONE", "normal"),
        ("510004", "2026-11-22", "CLOSED", "normal"),
    ]:
        selected = rows[rows.repair_id.eq(order) & rows.day.eq(pd.Timestamp(stamp))]
        assert len(selected) == 1 and (selected.iloc[0].state, selected.iloc[0].status) == (state, status), selected
    matrix = repair_days(LINE, Q4)
    assert len(matrix) == 9 * 92 and "no_orders" in set(matrix.status)
    print("TOиР", matrix.status.value_counts().to_dict())
    weekly = status_periods(matrix, True)
    assert len(weekly) == 14 * 9
    assert weekly.start.min().date() == Q4[0] and weekly.end.max().date() == Q4[1]
    unknown = repair_days(LINE, (date(2026, 9, 30),) * 2)
    assert unknown.status.eq("unknown").all() and unknown.total.isna().all()
    assert repair_days(("9011", "EXT-01"), WEEK).empty
    grouped = orders_for_cell(rows, "E-204", WEEK)
    assert grouped.repair_id.is_unique and "510004" in set(grouped.repair_id)
    operations, _, materials = order_details("510004", "E-204", "901934", pd.Timestamp("2026-11-22"))
    assert not operations.empty and operations.operation_id.is_unique
    assert pd.to_datetime(materials.receipt_posting_date).dropna().lt(pd.Timestamp("2026-11-22")).all()
    checks = get_quality_checks()
    assert len(checks) == 335 and checks.status.eq("Success").sum() == 331
    assert not checks.duplicated(["table_name", "check_name"]).any()
    print("Data OK")


def check_ui():
    app = AppTest.from_file("app.py", default_timeout=60).run()
    state = app.session_state

    def verify(title):
        assert not app.exception, [e.message for e in app.exception]
        assert not app.error, [e.value for e in app.error]
        assert app.title[0].value == title, [e.value for e in app.title]

    def click(label, title):
        choices = [b for b in app.button if b.label == label]
        assert len(choices) == 1, (label, [b.label for b in app.button])
        choices[0].click().run()
        verify(title)

    verify("Обзор участка")
    app.radio(key="overview_fill_widget").set_value("Раздельно").run()
    app.multiselect(key="overview_domains_widget").set_value(["all"]).run()
    assert state["overview_domains"] == ["all"]
    app.date_input[1].set_value(WEEK)
    click("Показать отчёт", "Обзор участка")
    click("Открыть страницу «Домены» →", "Домены участка")
    assert state["domains_interval"] == WEEK
    state["domains_selected_cell"] = {"period_key": "2026-11-21", "domain": "equipment"}
    app.run()
    click("Оборудование и датчики за эти даты →", "Оборудование и датчики")
    state["equipment_selected_cell"] = {"period_key": "2026-11-21", "domain": "E-204"}
    app.run()
    click("Паспорт E-204 за эти даты →", "Паспорт E-204")
    click("Показания TE-204 →", "Показания TE-204")
    assert len(app.dataframe[0].value) == 144
    click("← К паспорту", "Паспорт E-204")
    click("Наряд № 510004 →", "Наряд № 510004")
    assert len(app.dataframe[0].value) == 8
    click("← К паспорту", "Паспорт E-204")
    click("› Оборудование и датчики", "Оборудование и датчики")
    assert state["equipment_selected_cell"]["domain"] == "E-204"
    click("› Домены участка", "Домены участка")
    assert state["domains_selected_cell"]["domain"] == "equipment"
    click("Ремонт и ТОиР →", "Ремонт и ТОиР")
    state["repair_selected_cell"] = {"period_key": "2026-11-21", "domain": "E-204"}
    app.run()
    order = next(b.label for b in app.button if b.label.startswith("№ 510010"))
    click(order, "Наряд № 510010")
    click("← К списку нарядов", "Ремонт и ТОиР")
    assert order in [b.label for b in app.button]
    app.toggle(key="repair_scope_widget").set_value(True).run()
    assert state["repair_all_assets"] and not state.get("repair_selected_cell")
    click("Домены участка", "Домены участка")
    assert state["domains_interval"] == WEEK
    click("← К обзору", "Обзор участка")
    assert state["overview_report"] == WEEK and state["overview_domains"] == ["all"] and state["overview_separated"]
    app.date_input[0].set_value(WEEK).run()
    assert not state.get("overview_report") and not state.get("domains_interval")
    click("Качество данных", "Качество данных")
    assert len(app.dataframe[0].value) == 335
    click("ESG", "ESG · Экологические показатели")
    print("ESG", [(s.key, s.options) for s in app.selectbox])
    click("Качество данных", "Качество данных")
    app.button(key="nav_Обзор").click().run()
    verify("Обзор участка")
    assert tuple(app.date_input[0].value) == WEEK
    app.selectbox(key="overview_line").select(("9011", "EXT-01")).run()
    app.date_input[0].set_value((date(2026, 10, 25), date(2026, 10, 26))).run()
    verify("Обзор участка")
    assert any("Сравнимых дней: 0 из 2" in c.value for c in app.caption)
    click("Домены участка", "Домены участка")
    click("Оборудование и датчики →", "Оборудование и датчики")
    assert any("нет привязанных" in i.value for i in app.info)
    print("Navigation OK")


if __name__ == "__main__":
    check_data()
    check_ui()
