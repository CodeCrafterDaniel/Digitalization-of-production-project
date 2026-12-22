"""Track A production overview."""

from datetime import timedelta

import pandas as pd
import streamlit as st
from trino.exceptions import TrinoConnectionError, TrinoQueryError

from views.domain_status import date_label, show_statuses, status_legend, status_matrix
from views.equipment_data import equipment_domain_statuses, equipment_evidence, equipment_on_line
from views.forecast_data import forecast_domain_statuses
from views.materials_data import supply_domain_statuses
from views.product_quality_data import quality_domain_statuses
from views.navigation import clear_drilldown, dashboard_header, open_route
from views.repair_data import repair_domain_statuses
from views.overview_charts import number_label, percent_label, production_chart
from views.overview_data import (
    DOMAINS,
    brush_dates,
    calendar_series,
    daily_statuses,
    production_daily,
    production_totals,
    select_period,
)


STYLES = """
<style>
[data-testid="stMain"] .block-container { padding:3.75rem clamp(1rem,3vw,2.4rem) 2rem; }
.ov-kpis { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; margin:4px 0 16px; }
.ov-kpi { background:#f6f8fc; border:1px solid #e6ecf5; border-radius:9px; padding:10px 12px; }
.ov-kpi span { display:block; font-size:.78rem; color:#52617a; }
.ov-kpi strong { display:block; color:#172b48; font-size:clamp(1rem,2vw,1.42rem); font-variant-numeric:tabular-nums; }
.ov-negative strong { color:#ad304c; }
.ov-positive strong { color:#24764d; }
.ov-legend { display:flex; flex-wrap:wrap; gap:5px 16px; color:#52617a; font-size:.82rem; margin:3px 0; }
.ov-line { display:inline-block; width:17px; vertical-align:middle; margin-right:6px; border-top:2px solid #2355bd; }
.ov-dashed { border-top:2px dashed #64748b; }
.ov-domain { display:grid; grid-template-columns:9px minmax(0,1fr); gap:5px 10px;
             padding:10px 0; border-top:1px solid #e5ebf3; font-size:.88rem; }
.ov-domain-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(158px,100%),1fr)); gap:8px; }
.ov-domain-grid .ov-domain { padding:10px; border:1px solid #e5ebf3; border-radius:8px; }
.ov-dot { margin-top:.4em; display:inline-block; width:8px; height:8px; border-radius:50%; background:var(--status); }
.ov-domain strong { display:block; line-height:1.28; }
.ov-domain small { display:block; color:#52617a; line-height:1.38; font-size:.78rem; }
.ov-status { color:var(--status); }
.ov-legend .ov-dot { margin:0 5px 0 0; vertical-align:baseline; }
.st-key-overview-statuses h3 { font-size:1.2rem; }
.st-key-dashboard-header { gap:.15rem; }
.st-key-dashboard-path { min-height:2.5rem; }
.st-key-dashboard-path [data-testid="stHorizontalBlock"] { gap:.45rem; }
.st-key-dashboard-path p { margin:0; font-size:.93rem; color:#253956; line-height:1.5; }
.st-key-dashboard-path button p { color:#2355a5; }
.st-key-dashboard-path button:hover p { text-decoration:underline; }
.st-key-dashboard-path [data-testid="stElementContainer"] { width:fit-content; }

/* Standalone Markdown has a negative bottom margin in Streamlit. */
.st-key-dashboard-path [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] {
  margin-bottom:0;
}
.st-key-dashboard-header h1 { font-size:clamp(1.65rem,3vw,2.2rem); padding:.3rem 0 .65rem; }
.ov-kpi span { min-height:2.4em; line-height:1.2; }
.st-key-page-scroll { position:absolute; width:0; height:0; overflow:hidden; }
[data-testid="stSidebar"] .stButton { margin-bottom:-.6rem; }
@media (max-width: 760px) {
  .ov-kpis { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
</style>
"""


def kpis(frame):
    totals = production_totals(frame)
    values = [
        ("Оперативный план, т", number_label(totals["plan"]), ""),
        ("Факт, т", number_label(totals["actual"]), ""),
        ("Отклонение, т", number_label(totals["delta"], signed=True),
         "" if pd.isna(totals["delta"]) else " ov-negative" if totals["delta"] < 0 else " ov-positive" if totals["delta"] > 0 else ""),
        ("Выполнение", percent_label(totals["ratio"]), ""),
    ]
    blocks = [
        f'<div class="ov-kpi{style}"><span>{label}</span><strong>{value}</strong></div>'
        for label, value, style in values
    ]
    st.markdown('<div class="ov-kpis">' + "".join(blocks) + "</div>", unsafe_allow_html=True)
    if totals["paired_days"] < totals["days"]:
        st.caption(
            f"Сравнимых дней: {totals['paired_days']} из {totals['days']}. "
            "Отклонение и выполнение рассчитаны по дням с планом и фактом."
        )


def open_domains(interval):
    if st.session_state.get("domains_interval") != interval:
        clear_drilldown()
    st.session_state["domains_interval"] = interval
    open_route("Домены", "domains")


def reset_report():
    clear_drilldown()
    st.session_state["overview_report"] = None
    st.session_state["overview_last_brush"] = None
    st.session_state["overview_chart_revision"] = st.session_state.get("overview_chart_revision", 0) + 1


def scope_changed():
    state = st.session_state
    if state.active_page == "Домены" and state.domains_level != "domains":
        open_route("Домены", "domains")
    reset_report()


def overview_filters(frame):
    options = list(
        frame[["plant_code", "unit_code"]].drop_duplicates().itertuples(index=False, name=None)
    )
    default = next((index for index, option in enumerate(options) if option[1] == "EXT-02"), 0)
    line_col, date_col, demo_col = st.columns([1.1, 1.8, 1], gap="medium")
    line = line_col.selectbox(
        "Линия", options, index=default, key="overview_line", on_change=scope_changed,
        format_func=lambda value: value[1] if len({code for code, _ in options}) == 1
        else f"{value[1]} · {value[0]}",
    )
    data = frame[(frame["plant_code"] == line[0]) & (frame["unit_code"] == line[1])]
    lower, upper = data["day"].min().date(), data["day"].max().date()
    chosen = date_col.date_input(
        "Общий период", (max(lower, upper - timedelta(days=91)), upper),
        min_value=lower, max_value=upper, key=f"overview_dates_{line[0]}_{line[1]}",
        format="DD.MM.YYYY", on_change=scope_changed,
    )
    demo = demo_col.toggle(
        "Демо-статусы", key="overview_demo", disabled=line[1] != "EXT-02",
        help="Учебные отметки для просмотра заливки на линии EXT-02.",
    )
    return line, data, chosen, demo and line[1] == "EXT-02"


def chart_filters():
    mode_col, domains_col = st.columns([1, 2.45], gap="medium")
    separated = mode_col.radio(
        "Фон", ["Сводно", "Раздельно"], horizontal=True, key="overview_fill_widget",
        index=int(st.session_state.get("overview_separated", False)),
    ) == "Раздельно"
    options = ["all", *DOMAINS]
    widget_key = "overview_domains_widget"

    def resolve_filter():
        selected = st.session_state[widget_key]
        previous = st.session_state.get("overview_domains", ["equipment", "repair"])
        if "all" in selected and len(selected) > 1:
            st.session_state[widget_key] = ["all"] if "all" not in previous else [d for d in selected if d != "all"]

    options_selected = domains_col.multiselect(
        "Домены на графике", options, key=widget_key,
        default=None if widget_key in st.session_state else st.session_state.get("overview_domains", ["equipment", "repair"]),
        format_func=lambda key: "Все домены" if key == "all" else DOMAINS[key],
        on_change=resolve_filter,
    )
    st.session_state["overview_domains"] = options_selected
    st.session_state["overview_separated"] = separated
    return list(DOMAINS) if "all" in options_selected else options_selected, separated


def manual_period(period):
    with st.popover("Указать даты отчёта"):
        with st.form("overview_range_form"):
            bounds = st.date_input(
                "Период отчёта", st.session_state.get("overview_report") or period,
                min_value=period[0], max_value=period[1], format="DD.MM.YYYY",
            )
            if st.form_submit_button("Показать отчёт"):
                if len(bounds) == 2:
                    clear_drilldown()
                    st.session_state["overview_report"] = bounds
                    return True
                else:
                    st.info("Укажи обе даты.")
    return False


@st.dialog("Отчёт по выделению", width="large")
def report_dialog(series, statuses, interval, demo):
    st.subheader(date_label(*interval))
    marks = select_period(statuses, *interval)
    section_col, link_col = st.columns([1.3, 1], gap="small")
    section = section_col.radio(
        "Раздел отчёта", ["План и факт", "Светофор доменов"], horizontal=True,
        label_visibility="collapsed", key=f"overview_report_section_{interval}",
    )
    if link_col.button("Открыть страницу «Домены» →", key="overview_drill"):
        open_domains(interval)
        st.rerun()
    if section == "Светофор доменов":
        show_statuses(marks, interval, demo, selected=True, grid=True)
        status_matrix(marks, interval, chart_key=f"overview_report_cells_{interval}_{demo}",
                      selection_key="report_selected_cell")
        return

    kpis(select_period(series, *interval))
    critical = marks[marks["status"] == "critical"]
    attention = critical if not critical.empty else marks[marks["status"] == "watch"]
    if not attention.empty:
        mark = attention.iloc[0]
        label = "Демо-отметка" if demo and mark.domain not in {"equipment", "repair", "materials", "forecast", "quality"} else "Отметка"
        st.caption(f"{label} · {mark.day:%d.%m} · {DOMAINS[mark.domain]}. {mark.reason}")
    elif marks["status"].eq("unknown").all():
        st.caption("Для выбранных дат пока нет оценок по доменам.")
    else:
        st.caption("В доступных отметках за этот период сигналов внимания нет.")


def dashboard_context():
    try:
        frame = production_daily()
    except (TrinoConnectionError, TrinoQueryError, OSError):
        st.error("Данные выпуска недоступны. Проверь подключение к Trino и загрузку витрин.")
        return
    if frame.empty:
        st.info("В текущей поставке нет данных по выпуску.")
        return

    line, frame, period, demo = overview_filters(frame)
    if len(period) != 2:
        st.info("Выбери начало и конец общего периода.")
        return
    scope = (*line, *period)
    if st.session_state.get("overview_scope") != scope:
        st.session_state["overview_scope"] = scope
        reset_report()

    series = calendar_series(frame, *period)
    try:
        equipment = equipment_on_line(equipment_evidence(), line)
    except (TrinoConnectionError, TrinoQueryError, OSError):
        equipment = None
    equipment_statuses = equipment_domain_statuses(equipment, period)
    try:
        repairs = repair_domain_statuses(line, period)
    except (TrinoConnectionError, TrinoQueryError, OSError):
        repairs = {}
    try:
        supply = supply_domain_statuses(line, period)
    except (TrinoConnectionError, TrinoQueryError, OSError, ValueError):
        supply = {}
    try:
        forecasts = forecast_domain_statuses(line, period)
    except (TrinoConnectionError, TrinoQueryError, OSError, ValueError):
        forecasts = {}
    try:
        quality = quality_domain_statuses(line, period)
    except (TrinoConnectionError, TrinoQueryError, OSError, ValueError):
        quality = {}
    statuses = daily_statuses(series["day"], demo, line[1], equipment_statuses, repairs, supply, forecasts, quality)
    return line, period, demo, series, statuses, equipment


def render():
    dashboard_header("Обзор участка")
    context = dashboard_context()
    if context is None:
        return
    _, period, demo, series, statuses, _ = context
    active = st.session_state.get("overview_report")

    graph_col, status_col = st.columns([2.45, 1], gap="medium")
    with status_col:
        show_statuses(statuses, period, demo)

    with graph_col:
        with st.container(border=True):
            st.subheader("План и факт выпуска")
            kpis(series)
            domains, separated = chart_filters()
            st.markdown(
                '<div class="ov-legend"><span><span class="ov-line ov-dashed"></span>Оперативный план</span>'
                '<span><span class="ov-line"></span>Факт</span></div>',
                unsafe_allow_html=True,
            )
            if domains:
                status_legend()
            if separated and len(domains) > 1:
                st.caption("Фон сверху вниз · " + " / ".join(DOMAINS[domain] for domain in domains))
            if demo:
                st.caption("Оборудование, ремонт, материалы, прогнозы и качество оценены по источникам. В остальных доменах показаны демо-статусы.")
            chart_event = st.altair_chart(
                production_chart(series, statuses, *period, domains, separated, active),
                theme=None, use_container_width=True, on_select="rerun",
                key=f"overview_chart_{st.session_state['overview_chart_revision']}",
            )
            brush = brush_dates(chart_event.selection.get("overview_range", {}), *period)
            open_report = bool(brush and brush != st.session_state.get("overview_last_brush"))
            if open_report:
                clear_drilldown()
                st.session_state["overview_last_brush"] = brush
                st.session_state["overview_report"] = brush
            hint, action = st.columns([2.1, 1], gap="small")
            hint.caption("Выдели даты мышью на графике. В окне отчёта можно открыть светофор за эти даты.")
            with action:
                manual_selected = manual_period(period)
            if interval := st.session_state.get("overview_report"):
                report_col, reset_col = st.columns([2.1, 1], gap="small")
                reopen = report_col.button(f"Отчёт · {date_label(*interval)}", key="overview_reopen")
                reset_col.button("Сбросить выделение", key="overview_clear", on_click=reset_report)
                if open_report or manual_selected or reopen:
                    report_dialog(series, statuses, interval, demo)
