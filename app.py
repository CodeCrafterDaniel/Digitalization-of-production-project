import importlib

import streamlit as st
from views.context import render_equipment_context
from views.data_quality.queries import get_quality_checks
from views.data_quality.metrics import calculate_quality_metrics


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

    quality_df = get_quality_checks()
    quality_metrics = calculate_quality_metrics(quality_df)

    latest_check = quality_df["checked_at_ms"].dropna().max()

    update_date = quality_metrics["Свежесть"]["updated_at"] or "Нет данных"

    statuses = {
        category: quality_metrics[category]["status"]
        for category in (
            "Свежесть",
            "Полнота",
            "Валидность",
            "Согласованность",
        )
    }

    
    STATUS_PRIORITY = {
        "Отлично": 0,
        "Удовлетворительно": 1,
        "Критично": 2,
    }

    aggregate_status = max(
        statuses.values(),
        key=lambda status: STATUS_PRIORITY[status],
    )

    aggregate_color = COLORS[aggregate_status]

    indicator_order = (
        "Свежесть",
        "Полнота",
        "Валидность",
        "Согласованность",
    )

    indicators_html = "".join(
        f"""
        <div title="{category}: {metric['status']} — {metric['score']}%" style="
            display: flex;
            align-items: center;
            gap: 9px;
            min-width: 0;
        ">
            <div style="
                width: 9px;
                height: 9px;
                flex-shrink: 0;
                border-radius: 50%;
                background: {COLORS[metric['status']]};
                box-shadow: 0 0 0 3px {COLORS[metric['status']]}22;
            "></div>

            <span style="
                font-size: 11px;
                font-weight: 550;
            ">{category}</span>
        </div>
        """
        for category in indicator_order
        for metric in [quality_metrics[category]]
    )

    st.html(
        f"""
        <style>
            .quality-widget {{
                transition: border-color 0.2s ease;
            }}

            .quality-widget:hover {{
                border-color: rgba(128,128,128,0.4) !important;
            }}

            .quality-details {{
                display: flex;
                flex-direction: column;
                gap: 11px;
                max-height: 0;
                opacity: 0;
                overflow: hidden;
                margin-top: 0;
                padding-top: 0;
                border-top: 1px solid transparent;
                transition:
                    max-height 0.25s ease,
                    opacity 0.2s ease,
                    margin-top 0.25s ease,
                    padding-top 0.25s ease;
            }}

            .quality-widget:hover .quality-details {{
                max-height: 120px;
                opacity: 1;
                margin-top: 12px;
                padding-top: 12px;
                border-top-color: rgba(128,128,128,0.18);
            }}
        </style>

        <div class="quality-widget" style="
            box-sizing: border-box;
            width: 100%;
            padding: 12px;
            margin: 6px 0 14px;
            border: 1px solid rgba(128,128,128,0.2);
            border-radius: 11px;
            background: rgba(128,128,128,0.045);
            cursor: default;
        ">
            <div style="
                display: flex;
                align-items: center;
                gap: 12px;
            ">
                <div
                    title="Общий статус: {aggregate_status}"
                    style="
                        width: 28px;
                        height: 28px;
                        flex-shrink: 0;
                        border-radius: 50%;
                        background: {aggregate_color}20;
                        display: flex;
                        align-items: center;
                        justify-content: center;
                    "
                >
                    <div style="
                        width: 16px;
                        height: 16px;
                        border-radius: 50%;
                        background: {aggregate_color};
                        box-shadow: 0 0 0 3px {aggregate_color}25;
                    "></div>
                </div>

                <div style="min-width: 0;">
                    <div style="
                        font-size: 10px;
                        opacity: 0.6;
                        letter-spacing: 0.4px;
                    ">ОБНОВЛЕНО</div>

                    <div style="
                        font-size: 14px;
                        font-weight: 650;
                        margin-top: 3px;
                    ">{update_date}</div>
                </div>

                <div style="
                    margin-left: auto;
                    font-size: 11px;
                    opacity: 0.4;
                ">⌄</div>
            </div>

            <div class="quality-details">
                {indicators_html}
            </div>
        </div>
        """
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
