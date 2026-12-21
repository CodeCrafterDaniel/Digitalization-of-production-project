
import pandas as pd
import streamlit as st
import altair as alt

from views.esg.queries import get_esg_data


def format_number(value, decimals=2):
    if value is None or pd.isna(value):
        return "—"

    return f"{float(value):,.{decimals}f}".replace(",", " ")


def render_card(title, value, subtitle="", alert=False):
    color = "#dc3545" if alert else "inherit"

    st.html(
        f"""
        <div style="
            box-sizing: border-box;
            height: 100px;
            padding: 8px 12px;
            border: 1px solid rgba(128, 128, 128, 0.25);
            border-radius: 10px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            overflow: hidden;
        ">
            <div style="font-size: 13px; opacity: 0.75;">
                {title}
            </div>

            <div style="
                font-size: clamp(24px, 1.3vw, 21px);
                font-weight: 650;
                color: {color};
                white-space: nowrap;
            ">
                {value}
            </div>

            <div style="font-size: 14px; opacity: 0.6;">
                {subtitle}
            </div>
        </div>
        """
    )


def render():
    st.markdown(
        """
        <h1 
        style="margin-top: -90px;">
        ESG · Экологические показатели
        
        </h1>
        """,
        unsafe_allow_html=True,
    )

    context = st.session_state.get("equipment_context")

    if not context:
        st.warning("Сначала выберите оборудование в боковой панели.")
        return

    df = get_esg_data()

    equipment_df = df[
        (df["plant_code"] == context["plant_code"])
        & (df["asset_code"] == context["asset_code"])
    ].copy()

    if equipment_df.empty:
        st.info("Для выбранного оборудования пока нет данных ESG.")
        return

    # Графики
    chart_col1, chart_col2 = st.columns(2, gap="large")

    # График потребления энергии
    with chart_col1:
        st.subheader("Потребление энергии")

        chart_df = (
            equipment_df[
                [
                    "period_month",
                    "actual_energy_kwh",
                    "planned_at_actual_output_kwh",
                    "business_plan_energy_kwh",
                ]
            ]
            .sort_values("period_month")
            .rename(
                columns={
                    "period_month": "Месяц",
                    "actual_energy_kwh": "Факт",
                    "planned_at_actual_output_kwh": "План при факт. выпуске",
                    "business_plan_energy_kwh": "Бизнес-план",
                }
            )
        )

        numeric_columns = [
            "Факт",
            "План при факт. выпуске",
            "Бизнес-план",
        ]

        chart_df[numeric_columns] = (
            chart_df[numeric_columns]
            .apply(pd.to_numeric, errors="coerce")
            .astype(float)
        )

        chart_df = chart_df.melt(
            id_vars=["Месяц"],
            var_name="Показатель",
            value_name="Значение",
        )

        energy_chart = (
            alt.Chart(chart_df)
            .mark_line(point=True)
            .encode(
                x=alt.X("Месяц:T", title=None),
                y=alt.Y(
                    "Значение:Q",
                    title="Потребление, кВт·ч",
                    scale=alt.Scale(zero=False),
                ),
                color=alt.Color(
                    "Показатель:N",
                    title=None,
                    legend=alt.Legend(
                        orient="right",
                        direction="vertical",
                        labelFontSize=9,
                        symbolSize=55,
                        labelLimit=160,
                        offset=4,
                        padding=2,
                        rowPadding=2,
                    ),
                ),
                tooltip=[
                    alt.Tooltip("Месяц:T", title="Месяц"),
                    alt.Tooltip("Показатель:N", title="Показатель"),
                    alt.Tooltip(
                        "Значение:Q",
                        title="Потребление",
                        format=",.2f",
                    ),
                ],
            )
            .properties(height=220)
        )

        st.altair_chart(energy_chart, width="stretch")

    # Stacked bar chart парниковых газов
    with chart_col2:
        st.subheader("Парниковые газы")

        ghg_columns = {
            "Прямые · Scope 1": "ghg_direct_actual",
            "Косвенные · Scope 2": "ghg_indirect_actual",
            "Технология · Scope 1": "ghg_technology_actual",
            "Факела · Scope 1": "ghg_flares_actual",
        }

        ghg_chart_df = (
            equipment_df[
                ["period_month", *ghg_columns.values()]
            ]
            .sort_values("period_month")
            .copy()
        )

        ghg_chart_df["Месяц"] = pd.to_datetime(
            ghg_chart_df["period_month"]
        )

        ghg_chart_df = ghg_chart_df.rename(
            columns={
                column: category
                for category, column in ghg_columns.items()
            }
        )

        category_columns = list(ghg_columns.keys())

        ghg_chart_df[category_columns] = (
            ghg_chart_df[category_columns]
            .apply(pd.to_numeric, errors="coerce")
            .astype(float)
        )

        ghg_chart_df = ghg_chart_df[
            ["Месяц", *category_columns]
        ].melt(
            id_vars=["Месяц"],
            var_name="Категория",
            value_name="Значение",
        ).dropna(subset=["Значение"])

        ghg_chart = (
            alt.Chart(ghg_chart_df)
            .mark_bar(size=10)
            .encode(
                x=alt.X(
                    "Месяц:T",
                    title=None,
                    axis=alt.Axis(format="%b %Y"),
                ),
                y=alt.Y(
                    "Значение:Q",
                    title="Выбросы, тыс. т",
                    stack="zero",
                ),
                color=alt.Color(
                    "Категория:N",
                    title=None,
                    legend=alt.Legend(
                        orient="right",
                        direction="vertical",
                        labelFontSize=9,
                        symbolSize=55,
                        labelLimit=160,
                        offset=4,
                        padding=2,
                        rowPadding=2,
                    ),
                ),
                tooltip=[
                    alt.Tooltip("Месяц:T", title="Месяц"),
                    alt.Tooltip("Категория:N", title="Категория"),
                    alt.Tooltip(
                        "Значение:Q",
                        title="Фактические выбросы",
                        format=",.5f",
                    ),
                ],
            )
            .properties(height=220)
        )

        st.altair_chart(ghg_chart, width="stretch")

    # Настройки
    months = sorted(
        equipment_df["period_month"].dropna().unique().tolist(),
        reverse=True,
    )

    if not months:
        st.info("Для выбранного оборудования нет данных за доступные месяцы.")
        return

    col1, col2, col3 = st.columns([1, 1.5, 1])

    with col1:
        selected_month = st.selectbox(
            "Месяц",
            options=months,
            format_func=lambda value: value.strftime("%m.%Y"),
        )

    with col2:
        selected_plan = st.selectbox(
            "План для сравнения",
            options=[
                "План при факт. выпуске",
                "Бизнес-план",
            ],
        )

    with col3:
        energy_price = st.number_input(
            "Стоимость 1 кВт·ч, ₽",
            min_value=0.0,
            value=0.0,
            step=0.5,
        )

    # Данные выбранного месяца
    selected_df = equipment_df[
        equipment_df["period_month"] == selected_month
    ]

    if selected_df.empty:
        st.info("Нет данных за выбранный месяц.")
        return

    row = selected_df.iloc[0]

    if selected_plan == "План при факт. выпуске":
        planned_energy = row["planned_at_actual_output_kwh"]
        planned_intensity = row["plan_at_actual_kwh_per_t"]
        deviation = row["plan_at_actual_deviation_percent"]
        alert = row["plan_at_actual_alert"]
    else:
        planned_energy = row["business_plan_energy_kwh"]
        planned_intensity = row["business_plan_kwh_per_t"]
        deviation = row["business_plan_deviation_percent"]
        alert = row["business_plan_alert"]

    actual_production = row["actual_production_t"]
    planned_production = row["planned_production_t"]

    actual_energy = row["actual_energy_kwh"]
    actual_intensity = row["actual_kwh_per_t"]

    # Расчеты
    if (
        pd.notna(actual_production)
        and pd.notna(planned_production)
        and planned_production > 0
    ):
        production_completion = (
            float(actual_production) / float(planned_production) * 100
        )
    else:
        production_completion = None

    if pd.notna(actual_energy) and pd.notna(planned_energy):
        energy_overrun = max(
            0,
            float(actual_energy) - float(planned_energy),
        )
        deviation_cost = energy_overrun * energy_price
    else:
        deviation_cost = None

    # Карточки
    st.markdown("#### Показатели за выбранный месяц")

    # Справочная сумма четырех категорий парниковых газов
    ghg_actual_columns = [
        "ghg_direct_actual",
        "ghg_indirect_actual",
        "ghg_technology_actual",
        "ghg_flares_actual",
    ]

    ghg_plan_columns = [
        "ghg_direct_plan",
        "ghg_indirect_plan",
        "ghg_technology_plan",
        "ghg_flares_plan",
    ]

    ghg_actual = row[ghg_actual_columns].sum(min_count=1)
    ghg_plan = row[ghg_plan_columns].sum(min_count=1)

    air_actual = row["air_emissions_actual"]
    air_plan = row["air_emissions_plan"]
    air_completion = row["air_emissions_completion_percent"]

    waste_actual = row["waste_actual"]
    waste_plan = row["waste_plan"]
    waste_completion = row["waste_completion_percent"]

    alert_active = pd.notna(alert) and bool(alert)

    production_value = f"{format_number(actual_production)} т"

    
    def get_completion(actual, plan):
        if pd.notna(actual) and pd.notna(plan) and float(plan) != 0:
            return float(actual) / float(plan) * 100
        return None

    production_completion = get_completion(
        actual_production, planned_production
    )
    energy_completion = get_completion(actual_energy, planned_energy)
    intensity_completion = get_completion(
        actual_intensity, planned_intensity
    )
    ghg_completion = get_completion(ghg_actual, ghg_plan)

    def completion_subtitle(value):
        if value is None:
            return "Выполнение плана недоступно"
        return f"{format_number(value, 1)}% от плана"

    production_value = f"{format_number(actual_production)} т"
    energy_value = f"{format_number(actual_energy)} кВт·ч"
    intensity_value = f"{format_number(actual_intensity)} кВт·ч/т"
    ghg_value = f"{format_number(ghg_actual)} тыс. т"
    air_value = f"{format_number(air_actual)} т"
    waste_value = f"{format_number(waste_actual)} т"

    deviation_value = (
        f"{format_number(deviation)}%"
        if pd.notna(deviation)
        else "—"
    )

    cost_value = (
        f"{format_number(deviation_cost)} ₽"
        if deviation_cost is not None
        else "—"
    )

    # Первый ряд — энергетические показатели
    columns = st.columns([1, 1, 1, 1], gap="small")

    with columns[0]:
        render_card(
            "Фактический выпуск",
            production_value,
            completion_subtitle(production_completion),
        )

    with columns[1]:
        render_card(
            "Потребление энергии",
            energy_value,
            completion_subtitle(energy_completion),
        )

    with columns[2]:
        render_card(
            "Энергоёмкость",
            intensity_value,
            completion_subtitle(intensity_completion),
        )

    with columns[3]:
        render_card(
            "Отклонение от плана",
            deviation_value,
            selected_plan,
            alert=alert_active,
        )

    # Второй ряд — энергетика и экология
    columns = st.columns([1, 1, 1, 1], gap="small")

    with columns[1]:
        render_card(
            "Парниковые газы",
            ghg_value,
            completion_subtitle(ghg_completion),
        )

    with columns[2]:
        render_card(
            "Выбросы в атмосферу",
            air_value,
            completion_subtitle(air_completion),
        )

    with columns[0]:
        render_card(
            "Отходы",
            waste_value,
            completion_subtitle(waste_completion),
        )

    with columns[3]:
            render_card(
                "Стоимость отклонения",
                cost_value,
                "Потери от перерасхода",
            )
