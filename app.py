import importlib

import streamlit as st
from trino.exceptions import TrinoConnectionError, TrinoQueryError

from views.context import render_equipment_context
from views.navigation import begin_page, dashboard_header, finish_page, open_route
from views.overview import STYLES


st.set_page_config(page_title="Паспорт оборудования", layout="wide")
begin_page()
st.markdown(STYLES, unsafe_allow_html=True)

PAGES = {
    "Обзор": ("overview", "dashboard"),
    "Домены участка": ("domains", "grid_view"),
    "ESG": ("esg", "eco"),
    "Качество данных": ("data_quality", "database"),
}


def open_page(page):
    if page == "Домены участка":
        open_route("Домены", "domains", returning=True)
    else:
        open_route(page, returning=True)


with st.sidebar:
    st.header("Паспорт оборудования", anchor=False)
    for name, (_, icon) in PAGES.items():
        page = "Домены" if name == "Домены участка" else name
        st.button(
            name, key=f"nav_{page}", icon=f":material/{icon}:", use_container_width=True,
            type="primary" if st.session_state.active_page == page else "secondary",
            on_click=open_page, args=(name,),
        )

active = st.session_state.active_page
label = "Домены участка" if active == "Домены" else active
module_name, _ = PAGES[label]
try:
    if active == "ESG":
        dashboard_header("ESG · Экологические показатели")
        st.sidebar.divider()
        if render_equipment_context():
            importlib.import_module("views.esg").render()
    else:
        if active == "Качество данных":
            dashboard_header(active)
        importlib.import_module(f"views.{module_name}").render()
except (TrinoConnectionError, TrinoQueryError, OSError):
    st.error("Данные страницы недоступны. Проверьте подключение к Trino и активную загрузку.")
finish_page()
