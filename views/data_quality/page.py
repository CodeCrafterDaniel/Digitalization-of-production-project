
import pandas as pd
import streamlit as st

from views.data_quality.queries import get_quality_checks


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

    # Общая статистика
    col1, col2, col3, col4 = st.columns(4)

    col1.metric("Успешные проверки", successful_checks)
    col2.metric("Красные проверки", failed_checks)
    col3.metric("Всего проверок", total_checks)
    col4.metric("Успешность", f"{success_rate:.1f}%")

    st.divider()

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

    st.subheader("Таблицы")

    event = st.dataframe(
        tables,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="quality_tables",
    )

    # Детализация выбранной таблицы
    selected_rows = event.selection.rows

    if not selected_rows:
        st.caption("Выберите таблицу, чтобы посмотреть результаты её проверок.")
        return

    selected_table = tables.iloc[selected_rows[0]]["Таблица"]
    table_checks = df[df["table_name"] == selected_table]

    st.divider()
    st.subheader(f"Проверки: {selected_table}")

    for _, check in table_checks.iterrows():
        check_name = check["check_name"]
        description = check["description"]
        status = check["status"]
        failed_rows = check["failed_rows"]

        if status == "Failed":
            with st.container(border=True):
                st.error(f"**{check_name}**")
                if pd.notna(description) and description:
                    st.write(description)
                st.caption(f"Строк с нарушениями: {failed_rows}")

        else:
            with st.container(border=True):
                st.success(f"**{check_name}**")
                if pd.notna(description) and description:
                    st.write(description)
                st.caption("Проверка пройдена")