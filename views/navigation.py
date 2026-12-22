"""Navigation within a Streamlit session. Only opaque visit IDs leave the server."""

from pathlib import Path
from uuid import uuid4

import streamlit as st


# Keep the analytical state separate from ephemeral charts, buttons and forms.
CONTEXT = {
    "active_page", "domains_level", "domains_interval", "domains_selected_cell", "report_selected_cell",
    "equipment_interval", "equipment_selected_cell", "passport_interval", "passport_asset",
    "repair_interval", "repair_selected_cell", "repair_order", "repair_order_interval",
    "quality_interval", "quality_selected_cell", "quality_batch", "quality_batch_interval",
    "quality_phase", "quality_sample_label", "quality_task", "quality_indicator_label", "quality_norm_label",
    "forecast_interval", "forecast_selected_cell", "forecast_asset", "forecast_asset_interval",
    "forecast_prediction", "forecast_prediction_label", "forecast_event", "forecast_selected_hour",
    "materials_interval", "materials_selected_cell", "materials_list_pages", "materials_asset",
    "materials_order", "materials_order_interval", "materials_item", "materials_item_label",
    "repair_origin", "repair_all_assets", "repair_list_page", "overview_domains",
    "overview_separated", "overview_report", "overview_scope", "overview_last_brush",
}
FILTERS = {"overview_line", "overview_demo", "context_site", "context_factory",
           "context_production", "context_asset", "esg_price", "esg_plan", "esg_month"}
HISTORY_LIMIT = 60


def filter_keys():
    return FILTERS.union(k for k in st.session_state if k.startswith("overview_dates_"))


def begin_page():
    state = st.session_state
    state.setdefault("active_page", "Обзор")
    state.setdefault("page_navigation", uuid4().hex)
    # Streamlit discards the state of widgets that were missing on a rerun.
    for key in filter_keys():
        if key in state:
            state[key] = state[key]


def clear_drilldown():
    state = st.session_state
    for key in CONTEXT:
        if key.endswith(("_interval", "_selected_cell")) or key in {
            "passport_asset", "repair_order", "repair_origin", "repair_list_page",
            "quality_batch", "quality_phase", "quality_sample_label", "quality_task", "quality_indicator_label", "quality_norm_label",
            "forecast_asset", "forecast_prediction", "forecast_prediction_label", "forecast_event", "forecast_selected_hour",
            "materials_list_pages", "materials_asset", "materials_order", "materials_item", "materials_item_label"
        }:
            state.pop(key, None)


def open_route(page, level=None, *, returning=False):
    state = st.session_state
    if (page, level) == (state["active_page"], state.get("domains_level")):
        return
    state["page_navigation"] = uuid4().hex
    state["active_page"] = page
    state["domains_level"] = level
    state["restore_scroll"] = returning


def open_overview():
    open_route("Обзор", returning=True)


def dashboard_header(title, parents=()):
    with st.container(key="dashboard-header"):
        with st.container(key="dashboard-path"):
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                st.button("Обзор", type="tertiary", key="path-overview", on_click=open_overview)
                for label, level, callback in parents:
                    st.button(f"› {label}", type="tertiary", key=f"path-{level}",
                              on_click=callback, args=(level,))
                if st.session_state.active_page != "Обзор":
                    st.markdown(f"› **{title}**")
        st.title(title, anchor=False)


def _restore_visit():
    state = st.session_state
    token = state["route_history"]["visit"]
    snapshot = state.get("visits", {}).get(token)
    if not snapshot or token == state.page_navigation:
        return
    for key in CONTEXT | filter_keys():
        state.pop(key, None)
    state.update(snapshot)
    state.update(page_navigation=token, restore_scroll=True)
    state["overview_chart_revision"] = state.get("overview_chart_revision", 0) + 1


_history = st.components.v2.component(
    "passport_navigation", js=Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
)


def finish_page():
    state = st.session_state
    token = state.page_navigation
    visits = state.setdefault("visits", {})
    visits[token] = {k: state[k] for k in CONTEXT | filter_keys() if k in state}
    if len(visits) > HISTORY_LIMIT:
        visits.pop(next(iter(visits)))
    with st.container(key="page-scroll"):
        _history(key="route_history", data={
            "token": token, "route": state.get("domains_level") or state.active_page,
            "reveal": state.pop("reveal_selection", None), "restore": state.get("restore_scroll", False), "limit": HISTORY_LIMIT,
        }, on_visit_change=_restore_visit)
