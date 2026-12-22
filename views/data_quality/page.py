
import pandas as pd
import streamlit as st
import html
import plotly.graph_objects as go

from views.data_quality.queries import get_quality_checks
from views.data_quality.metrics import calculate_quality_metrics


def render_card(title, value, subtitle="", status=None, alert=False):
    colors = {
        "Отлично": "#198754",
        "Удовлетворительно": "#e6a23c",
        "Критично": "#dc3545",
    }

    border_color = "#dc3545" if alert else "rgba(128, 128, 128, 0.35)"
    value_color = "#dc3545" if alert else "inherit"

    if status in colors:
        border_color = colors[status]
        value_color = colors[status]

    st.html(
        f"""
        <div style="
            box-sizing: border-box;
            min-height: 100px;
            padding: 10px 12px;
            border: 1px solid rgba(128, 128, 128, 0.25);
            border-left: 4px solid {border_color};
            border-radius: 9px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            overflow: hidden;
        ">
            <div style="font-size: 13px; opacity: 0.75;">
                {title}
            </div>

            <div style="
                font-size: 23px;
                font-weight: 650;
                color: {value_color};
                white-space: nowrap;
            ">
                {value}
            </div>

            <div style="font-size: 12px; opacity: 0.6;">
                {subtitle}
            </div>
        </div>
        """
    )


@st.dialog("Результаты проверок", width=900)
def show_table_details(table_name, table_checks):
    st.caption(f"Таблица: {table_name}")

    successful_checks = int(
        table_checks["status"].eq("Success").sum()
    )
    failed_checks = int(
        table_checks["status"].eq("Failed").sum()
    )
    total_checks = len(table_checks)

    success_rate = (
        successful_checks / total_checks * 100
        if total_checks
        else 0
    )

    metric_columns = st.columns(4, gap="small")

    with metric_columns[0]:
        render_card(
            "Успешные проверки",
            successful_checks,
            "Без нарушений",
        )

    with metric_columns[1]:
        render_card(
            "Красные проверки",
            failed_checks,
            "С нарушениями",
            alert=failed_checks > 0,
        )

    with metric_columns[2]:
        render_card(
            "Всего проверок",
            total_checks,
            "По выбранной таблице",
        )

    with metric_columns[3]:
        render_card(
            "Успешность",
            f"{success_rate:.1f}%",
            "Доля успешных проверок",
        )

    st.divider()

    columns = st.columns(4, gap="small")

    for index, (_, check) in enumerate(table_checks.iterrows()):
        check_name = html.escape(str(check["check_name"]))

        description = check["description"]
        description_text = (
            str(description)
            if pd.notna(description) and str(description).strip()
            else "Описание отсутствует."
        )

        tooltip = html.escape(description_text, quote=True)

        status = check["status"]
        failed_rows = check["failed_rows"]

        is_failed = status == "Failed"

        border_color = "#dc3545" if is_failed else "#198754"

        rows_text = (
            f"Строк с нарушениями: {failed_rows}"
            if is_failed
            else "Нарушений нет"
        )

        with columns[index % 4]:
            st.html(
                f"""
                <style>
                    .quality-card {{
                        position: relative;
                    }}

                    .quality-card:hover::after {{
                        content: attr(data-tooltip);
                        position: absolute;
                        bottom: calc(100% + 6px);
                        left: 0;
                        width: 280px;
                        padding: 10px 12px;
                        background: #333;
                        color: white;
                        border-radius: 7px;
                        font-size: 12px;
                        line-height: 1.4;
                        white-space: normal;
                        overflow-wrap: anywhere;
                        z-index: 9999;
                        box-shadow: 0 3px 12px rgba(0,0,0,0.2);
                    }}
                </style>

                <div
                    class="quality-card"
                    data-tooltip="{tooltip}"
                    style="
                        box-sizing: border-box;
                        min-height: 50px;
                        border: 1px solid rgba(128, 128, 128, 0.25);
                        border-left: 3px solid {border_color};
                        border-radius: 7px;
                        padding: 8px 10px;
                        margin-bottom: 8px;
                        cursor: help;
                    "
                >
                    <div style="
                        font-size: 13px;
                        font-weight: 650;
                        overflow-wrap: anywhere;
                        margin-bottom: 10px;
                    ">
                        {check_name}
                    </div>

                    <div style="font-size: 11px; opacity: 0.65;">
                        {rows_text}
                    </div>
                </div>
                """
            )


def render():
    st.markdown(
        """
        <h1 style="margin-top: -90px;">
            Качество данных
        </h1>
        """,
        unsafe_allow_html=True,
    )

    df = get_quality_checks()

    if df.empty:
        st.info("Для текущей загрузки проверки качества данных не найдены.")
        return

    quality_metrics = calculate_quality_metrics(df)

    # Подготовка данных
    df = df.copy()
    df["failed_rows"] = (
        pd.to_numeric(df["failed_rows"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    successful_checks = int(df["status"].eq("Success").sum())
    failed_checks = int(df["status"].eq("Failed").sum())
    total_checks = len(df)

    success_rate = (
        successful_checks / total_checks * 100
        if total_checks
        else 0
    )

    # Показатели качества по категориям
    st.subheader("Состояние качества данных")

    category_columns = st.columns(4, gap="small")

    for column, category in zip(
        category_columns,
        ["Свежесть", "Полнота", "Валидность", "Согласованность"],
    ):
        metric = quality_metrics[category]

        subtitle = (
            f"{metric['age_days']} дн. с обновления"
            if category == "Свежесть"
            else f"{metric['successful']} из {metric['total']} проверок"
        )

        with column:
            render_card(
                category,
                f"{metric['score']}%",
                subtitle,
                status=metric["status"],
            )

    
    # Агрегация по таблицам
    tables = (
        df.groupby("table_name", as_index=False)
        .agg(
            failed_checks=("status", lambda x: x.eq("Failed").sum()),
            failed_rows=("failed_rows", "sum"),
        )
        .sort_values(
            ["failed_checks", "failed_rows", "table_name"],
            ascending=[False, False, True],
        )
        .reset_index(drop=True)
    )

    tables = tables.rename(
        columns={
            "table_name": "Таблица",
            "failed_checks": "Красных проверок",
            "failed_rows": "Строк с нарушениями",
        }
    )

    
    # Агрегация по таблицам
    tables = (
        df.groupby("table_name", as_index=False)
        .agg(
            failed_checks=("status", lambda x: x.eq("Failed").sum()),
            failed_rows=("failed_rows", "sum"),
        )
        .sort_values(
            ["failed_checks", "failed_rows", "table_name"],
            ascending=[False, False, True],
        )
        .reset_index(drop=True)
    )

    tables = tables.rename(
        columns={
            "table_name": "Таблица",
            "failed_checks": "Кр. проверок",
            "failed_rows": "Нарушений",
        }
    )

    problem_tables = int(
        tables["Кр. проверок"].gt(0).sum()
    )

    total_failed_rows = int(
        df.loc[df["status"].eq("Failed"), "failed_rows"].sum()
    )

    # Три колонки нижней части
    table_column, metrics_column, chart_column = st.columns(
        [1.2, 1, 1.2],
        gap="medium",
    )

    # 1. Таблица
    with table_column:
        st.subheader("Таблицы")

        event = st.dataframe(
            tables,
            width=500,
            height=330,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="quality_tables",
        )

        selected_rows = event.selection.rows

        if selected_rows:
            selected_table = tables.iloc[selected_rows[0]]["Таблица"]
            table_checks = df[df["table_name"] == selected_table]

            show_table_details(selected_table, table_checks)
        else:
            st.caption("Выберите таблицу для детализации.")

    # 2. Основные показатели
        # 2. Основные показатели
    with metrics_column:
        st.subheader("Метрики")

        render_card(
            "Таблиц с нарушениями",
            problem_tables,
            f"Из {len(tables)} таблиц",
            alert=problem_tables > 0,
        )

        render_card(
            "Всего проверок",
            total_checks,
            "Все выполненные проверки",
        )

        render_card(
            "Строк с нарушениями",
            f"{total_failed_rows:,}".replace(",", " "),
            "Суммарно по всем таблицам",
            alert=total_failed_rows > 0,
        )

    # 3. Кольцевая диаграмма
    with chart_column:
        st.subheader("Распределение проверок")

        donut = go.Figure(
            data=[
                go.Pie(
                    labels=["Успешные", "С нарушениями"],
                    values=[successful_checks, failed_checks],
                    hole=0.7,
                    marker=dict(
                        colors=["#198754", "#dc3545"],
                    ),
                    textinfo="none",
                    hovertemplate="%{label}: %{value}<extra></extra>",
                )
            ]
        )

        donut.add_annotation(
            text=(
                f"<b>{success_rate:.1f}%</b>"
                "<br><span style='font-size:11px'>успешность</span>"
            ),
            x=0.5,
            y=0.5,
            showarrow=False,
            font=dict(size=19, color="white"),
        )

        donut.update_layout(
            height=350,
            margin=dict(l=5, r=5, t=15, b=15),
            showlegend=True,
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=-0.08,
                xanchor="center",
                x=0.5,
                font=dict(size=11),
            ),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )

        st.plotly_chart(
            donut,
            width="stretch",
            config={"displayModeBar": False},
        )
