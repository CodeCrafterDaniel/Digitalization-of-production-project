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

    st.dataframe(
        df,
        width="stretch",
        hide_index=True,
    )
