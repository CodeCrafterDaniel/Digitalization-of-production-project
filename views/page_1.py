import streamlit as st


def render():
    # Заголовок
    st.markdown(
        """
        <h1 style="
            margin-top: -90px;
        ">
            Страница 1
        </h1>
        """,
        unsafe_allow_html=True,
    )

    
    # Панель управления
    with st.container(border=True):
        col1, col2, col3, col4 = st.columns([1, 1.5, 1, 0.6])

        with col1:
            period = st.selectbox(
                "Период",
                ["Последние 7 дней", "Последние 30 дней", "Последние 90 дней"],
                index=1,
            )

        with col2:
            equipment = st.multiselect(
                "Оборудование",
                ["Объект 1", "Объект 2", "Объект 3"],
                placeholder="Все объекты",
            )

        with col3:
            metric = st.selectbox(
                "Показатель",
                ["Все показатели", "Наработка", "Простои", "Производительность"],
            )

        with col4:
            st.write("")
            if st.button("Сбросить", use_container_width=True):
                st.rerun()

    # Здесь далее располагаются метрики и графики
