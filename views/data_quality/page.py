import streamlit as st

from views.data_quality.queries import get_quality_checks


def render():
    df = get_quality_checks()

    if df.empty:
        st.info("Для текущей загрузки проверки качества данных не найдены.")
        return

    passed = df.status.eq("Success").sum()
    st.caption(f"Последний результат каждой проверки активной загрузки · Пройдено {passed} из {len(df)}")
    st.dataframe(
        df.assign(status=df.status.replace({"Success": "Пройдена", "Failed": "Ошибка"})),
        column_order=["status", "failed_rows", "table_name", "check_name", "description", "checked_at_ms", "load_id"],
        column_config={"status": "Статус", "failed_rows": "Строк с ошибкой", "table_name": "Таблица",
                       "check_name": "Проверка", "description": "Описание", "checked_at_ms": "Время, мс", "load_id": "Загрузка"},
        width="stretch",
        hide_index=True,
    )
