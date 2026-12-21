import importlib

import streamlit as st
from views.context import render_equipment_context


st.set_page_config(
    page_title="Паспорт оборудования",
    layout="wide",
)

st.markdown(
    """
    <style>
    [data-testid="stSidebar"] [data-testid="stButton"] {
        margin-bottom: -12px;
    }

    [data-testid="stSidebar"] [data-testid="stButton"] button {
        padding-top: 5px;
        padding-bottom: 5px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

PAGES = {
    "Обзор": "overview",
    "Качество данных": "data_quality",
    "Страница 1": "page_1",
    "Страница 2": "page_2",
    "ESG": "esg",
}

NAVIGATION = {
    "Обзор": "dashboard",
    "Качество данных": "database",
    "Страница 1": "thumb_up",
    "Страница 2": "thumb_up",
    "ESG": "eco",
}

COLORS = {
    "Отлично": "green",
    "Удовлетворительно": "orange",
    "Критично": "red"
}

if "active_page" not in st.session_state:
    st.session_state.active_page = "Обзор"

# Боковое меню
with st.sidebar:
    st.markdown(
            """
            <h1 
            style="margin-top: -90px;">
            Паспорт оборудования
            
            </h1>
            """,
            unsafe_allow_html=True,
        )

    render_equipment_context()

    st.markdown(
            """
            <div style="
                font-size:11px;
                font-weight:600;
                color:gray;
                margin-bottom:5px;
            ">
                КАЧЕСТВО ДАННЫХ
            </div>
            """,
            unsafe_allow_html=True,
        )

    statuses = {"Свежесть": "Отлично", "Полнота": "Отлично", "Валидность": "Удовлетворительно", "Сверка": "Критично"}

    dots_html = "".join(
        f"""
        <div title="{criterion}: {status}" style="
            display:flex;
            flex-direction:column;
            align-items:center;
            gap:5px;
            flex:1;
        ">
            <div style="
                width:12px;
                height:12px;
                border-radius:30%;
                background:{COLORS[status]};
                box-shadow:0 0 0 3px {COLORS[status]}22;
            "></div>
        </div>
        """
        for criterion, status in statuses.items()
    )

    st.markdown(
        f"""
        <div style="
            display:flex;
            align-items:center;
            justify-content:space-between;
            gap:6px;
            padding:12px 8px;
            margin:8px 0 14px;
            background:rgba(128,128,128,0.07);
            border:1px solid rgba(128,128,128,0.15);
            border-radius:10px;
        ">
            {dots_html}
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
        <div style="
            font-size:11px;
            font-weight:600;
            color:gray;
            margin-bottom:10px;
        ">
            НАВИГАЦИЯ
        </div>
        """,
        unsafe_allow_html=True,
    )

    for name, icon in NAVIGATION.items():
        st.button(
            name,
            key=f"nav_{name}",
            icon=f":material/{icon}:",
            use_container_width=True,
            type=(
                "primary"
                if st.session_state.active_page == name
                else "secondary"
            ),
            on_click=lambda page=name: setattr(
                st.session_state,
                "active_page",
                page,
            ),
        )


# Отображение выбранной страницы
module_name = PAGES[st.session_state.active_page]
page = importlib.import_module(f"views.{module_name}")

page.render()
