import streamlit as st

from lakehouse.client import read_sql


@st.cache_data(ttl=300)
def get_esg_data():
    query = """
        SELECT
            plant_code,
            plant_name,
            factory_name,
            production_name,
            asset_code,
            period_month,

            actual_production_t,
            planned_production_t,
            actual_energy_kwh,
            planned_at_actual_output_kwh,
            business_plan_energy_kwh,
            benchmark_index,
            benchmark_source,

            actual_kwh_per_t,
            plan_at_actual_kwh_per_t,
            business_plan_kwh_per_t,
            business_plan_deviation_percent,
            business_plan_alert,
            plan_at_actual_deviation_percent,
            plan_at_actual_alert,

            ghg_direct_actual,
            ghg_direct_plan,
            ghg_direct_completion_percent,

            ghg_indirect_actual,
            ghg_indirect_plan,
            ghg_indirect_completion_percent,

            ghg_technology_actual,
            ghg_technology_plan,
            ghg_technology_completion_percent,

            ghg_flares_actual,
            ghg_flares_plan,
            ghg_flares_completion_percent,

            air_emissions_actual,
            air_emissions_plan,
            air_emissions_completion_percent,

            waste_actual,
            waste_plan,
            waste_completion_percent

        FROM iceberg.mart.esg_monthly
        WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
        ORDER BY period_month, production_name, asset_code
    """

    return read_sql(query)


def get_filter_options():
    df = get_esg_data()

    return {
        "plants": sorted(df["plant_name"].dropna().unique().tolist()),
        "productions": sorted(df["production_name"].dropna().unique().tolist()),
        "months": sorted(df["period_month"].dropna().unique().tolist()),
    }