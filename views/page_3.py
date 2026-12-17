import streamlit as st


def render():
    # Заголовок
    st.markdown(
        """
        <h1 style="
            margin-top: -90px;
        ">
            Страница 3
        </h1>
        """,
        unsafe_allow_html=True,
    )