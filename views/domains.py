"""Drill down from the selected period, preserving the scope of each parent."""

import streamlit as st

from views.domain_status import date_label, show_statuses, status_matrix
from views.equipment import PASSPORT_ASSET, render_matrix, render_passport, render_readings
from views.equipment_data import daily_equipment
from views.forecast import forecast_matrix, render_asset, render_prediction, render_failure
from views.forecast_data import forecast_days
from views.materials import material_item, material_matrix, material_order
from views.materials_data import supply_days
from views.navigation import clear_drilldown, dashboard_header, open_overview, open_route
from views.overview import dashboard_context, kpis
from views.overview_data import DOMAINS, STATUS_LABELS, select_period, worst_status
from views.product_quality import quality_batch, quality_indicator, quality_matrix, quality_norm, quality_sample
from views.repair import DATA_ERRORS, render_order, render_matrix as render_repairs
from views.repair_data import repair_days, repair_sources


def show_level(level):
    open_route("Домены", level, returning=True)


def open_domain(domain, interval):
    state = st.session_state
    if state.get(f"{domain}_interval") != interval:
        state.pop(f"{domain}_selected_cell", None)
        if domain == "repair":
            state.pop("repair_list_page", None)
        if domain == "materials":
            state.pop("materials_list_pages", None)
    state[f"{domain}_interval"] = interval
    open_route("Домены", domain)


def open_passport(asset, interval):
    st.session_state.update(passport_asset=asset, passport_interval=interval)
    open_route("Домены", "passport")


def open_repair_order(order, interval, origin="repair"):
    st.session_state.update(repair_order=order, repair_order_interval=interval, repair_origin=origin)
    open_route("Домены", "repair_order")


def set_repair_scope():
    st.session_state["repair_all_assets"] = st.session_state["repair_scope_widget"]
    st.session_state.pop("repair_selected_cell", None)
    st.session_state.pop("repair_list_page", None)


def render_repair_level(level, line, interval):
    state = st.session_state
    period = state.get("repair_interval") or interval
    if level == "repair_order":
        period = state["repair_order_interval"]
    st.markdown(f"**{date_label(*period)}**")
    try:
        if level == "repair":
            all_assets = st.toggle("Все агрегаты площадки", value=state.get("repair_all_assets", False),
                                   key="repair_scope_widget", on_change=set_repair_scope)
            st.caption("Все агрегаты площадки" if all_assets else line[1])
            render_repairs(None if all_assets else line, period, open_repair_order)
        else:
            origin = state.get("repair_origin", "repair")
            label = {"passport": "← К паспорту", "forecast_failure": "← К подтверждённому отказу"}.get(
                origin, "← К списку нарядов"
            )
            st.button(label, on_click=show_level, args=(origin,))
            render_order(state["repair_order"], period)
    except DATA_ERRORS:
        st.error("Данные ТОиР сейчас недоступны. Проверьте подключение к Trino и активную загрузку.")


def domain_header(level):
    state = st.session_state
    titles = {
        "domains": "Домены участка", **DOMAINS,
        "passport": f"Паспорт {state.get('passport_asset', PASSPORT_ASSET)}",
        "readings": "Показания TE-204",
        "quality_batch": f"Партия {state.get('quality_batch')}",
        "quality_sample": f"Проба · {state.get('quality_sample_label')}",
        "quality_indicator": state.get("quality_indicator_label", "Показатель"),
        "quality_norm": f"Норматив {state.get('quality_norm_label')}",
        "forecast_asset": f"Прогнозы {state.get('forecast_asset')}",
        "forecast_detail": f"Прогноз · {state.get('forecast_prediction_label')}",
        "forecast_failure": "Подтверждённый отказ",
        "materials_order": f"Наряд № {state.get('materials_order')}",
        "materials_item": f"Материал {state.get('materials_item_label')}",
        "materials_delivery": "Поставка",
        "repair_order": f"Наряд № {state.get('repair_order')}",
    }
    parent = {"equipment": "domains", "repair": "domains", "passport": "equipment",
              "readings": "passport", "repair_order": state.get("repair_origin", "repair")}
    parent.update(materials="domains", materials_order="materials",
                  materials_item="materials_order", materials_delivery="materials_item")
    parent.update(forecast="domains", forecast_asset="forecast", forecast_detail="forecast_asset",
                  forecast_failure="forecast_detail")
    parent.update(quality="domains", quality_batch="quality", quality_sample="quality_batch",
                  quality_indicator="quality_sample", quality_norm="quality_indicator")
    parents = []
    current = level
    while current in parent:
        current = parent[current]
        parents.insert(0, (titles[current], current, show_level))
    dashboard_header(titles[level], parents)


def related_assets(cell, line, equipment):
    dates = cell.start.date(), cell.end.date()
    domain = cell.domain
    st.button(f"{DOMAINS[domain]} за эти даты →", on_click=open_domain, args=(domain, dates))
    if domain == "equipment":
        if equipment is None or equipment.empty:
            st.info("Нет данных по агрегатам линии.")
            return
        daily = daily_equipment(equipment, dates)
        assets = equipment
    else:
        try:
            load_days = {"materials": supply_days, "forecast": forecast_days, "repair": repair_days}[domain]
            daily = load_days(line, dates)
            assets = repair_sources()[0]
        except DATA_ERRORS:
            st.warning("Нет доступа к журналу ТОиР.")
            return
    names = dict(zip(assets.asset_code, assets.asset_name))
    statuses = daily.groupby("domain").status.agg(worst_status)
    if statuses.empty:
        st.caption("В справочнике нет точной привязки агрегатов к линии.")
        return
    st.markdown("**Агрегаты линии за выбранные даты**")
    for code, status in statuses.items():
        st.caption(f"{names[code]} · {STATUS_LABELS[status]}")


def render():
    state = st.session_state
    level = state.get("domains_level") or "domains"
    domain_header(level)
    context = dashboard_context()
    if context is None:
        return
    line, period, demo, series, statuses, equipment = context
    selected = state.get("domains_interval")
    interval = selected or period
    if level.startswith("quality"):
        try:
            if level == "quality":
                quality_matrix(line, state.get("quality_interval") or interval)
            else:
                pages = {"quality_batch": quality_batch, "quality_sample": quality_sample,
                         "quality_indicator": quality_indicator, "quality_norm": quality_norm}
                pages[level](state)
        except (*DATA_ERRORS, ValueError):
            st.error("Данные приёмки недоступны. Проверьте активную загрузку и связи LIMS.")
        return
    if level.startswith("forecast"):
        try:
            if level == "forecast":
                forecast_matrix(line, state.get("forecast_interval") or interval)
            elif level == "forecast_asset":
                render_asset(state)
            elif level == "forecast_detail":
                render_prediction(state)
            else:
                render_failure(state, open_repair_order)
        except (*DATA_ERRORS, ValueError):
            st.error("Данные прогнозов недоступны. Проверьте активную загрузку и связи моделей.")
        return
    if level.startswith("materials"):
        try:
            if level == "materials":
                material_matrix(line, state.get("materials_interval") or interval)
            elif level == "materials_order":
                material_order(line, state)
            else:
                material_item(line, state, delivery=level == "materials_delivery")
        except (*DATA_ERRORS, ValueError):
            st.error("Данные снабжения недоступны. Проверьте связи SAP и активную загрузку.")
        return
    if level.startswith("repair"):
        render_repair_level(level, line, interval)
        return
    if level != "domains":
        dates = state.get("equipment_interval") or interval
        if level in {"passport", "readings"}:
            dates = state.get("passport_interval") or dates
        st.markdown(f"**{line[1]} · {date_label(*dates)}**")
        if level == "readings":
            st.button("← К паспорту", on_click=show_level, args=("passport",))
            render_readings(equipment, dates)
        elif level == "passport":
            render_passport(equipment, dates, state["passport_asset"], open_repair_order)
        else:
            render_matrix(equipment, dates, line, open_passport)
        return

    scope_col, action_col = st.columns([2, 1], gap="medium")
    scope = "Выделено на обзоре" if selected else "Общий период"
    scope_col.markdown(f"**{scope} · {date_label(*interval)}**")
    scope_col.caption(
        "Оборудование, ремонт, материалы, прогнозы и качество оценены по источникам. Для остальных доменов включён демонстрационный режим." if demo
        else "Доступны журналы оборудования и ТОиР, документы SAP, прогнозы отказов и приёмочные пробы."
    )
    if selected:
        action_col.button("Показать общий период", on_click=clear_drilldown)
    action_col.button("← К обзору", on_click=open_overview)

    kpis(select_period(series, *interval))
    details = select_period(statuses, *interval)
    show_statuses(details, interval, demo, selected=bool(selected), grid=True)
    with st.container(horizontal=True):
        for domain in ("equipment", "repair", "materials", "forecast", "quality"):
            st.button(f"{DOMAINS[domain]} →", on_click=open_domain, args=(domain, interval))
    with st.container(border=True):
        cell = status_matrix(details, interval, chart_key=f"domains_cells_{line}_{interval}_{demo}",
                             selection_key="domains_selected_cell")
        if cell is not None and cell.domain in {"equipment", "repair", "materials", "forecast"}:
            related_assets(cell, line, equipment)
        if cell is not None and cell.domain == "quality":
            dates = cell.start.date(), cell.end.date()
            st.button("Качество продукции за эти даты →", on_click=open_domain, args=("quality", dates))
