import streamlit as st


def render():
    # Заголовок
    st.markdown(
        """
        <h1 style="
            margin-top: -90px;
        ">
            Качество даных
        </h1>
        """,
        unsafe_allow_html=True,
    )