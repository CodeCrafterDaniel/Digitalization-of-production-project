
import streamlit as st

from lakehouse.client import read_sql


@st.cache_data(ttl=300)
def get_equipment_catalog():
    query = """
        SELECT DISTINCT
            plant_code,
            split_part(technical_place, ' / ', 1) AS site_name,
            split_part(technical_place, ' / ', 2) AS factory_name,
            unit_name AS production_name,
            asset_code,
            asset_name,
            technical_place
        FROM iceberg.core.equipment
        WHERE load_id = (SELECT load_id FROM iceberg.audit.active_load)
        ORDER BY
            site_name,
            factory_name,
            production_name,
            asset_name
    """
    return read_sql(query)


def _reset_factory():
    st.session_state.pop("context_factory", None)
    st.session_state.pop("context_production", None)
    st.session_state.pop("context_asset", None)


def _reset_production():
    st.session_state.pop("context_production", None)
    st.session_state.pop("context_asset", None)


def _reset_asset():
    st.session_state.pop("context_asset", None)



def render_equipment_context():
    df = get_equipment_catalog()

    if df.empty:
        st.warning("Справочник оборудования пуст")
        return

    sidebar = st.sidebar

    # Площадка
    sites = sorted(df["site_name"].dropna().unique().tolist())

    site = sidebar.selectbox(
        "Площадка",
        sites,
        key="context_site",
        on_change=_reset_factory,
    )

    # Завод
    factories = sorted(
        df.loc[df["site_name"] == site, "factory_name"]
        .dropna()
        .unique()
        .tolist()
    )

    factory = sidebar.selectbox(
        "Завод",
        factories,
        key="context_factory",
        on_change=_reset_production,
    )

    # Производство
    productions = sorted(
        df.loc[
            (df["site_name"] == site)
            & (df["factory_name"] == factory),
            "production_name",
        ]
        .dropna()
        .unique()
        .tolist()
    )

    production = sidebar.selectbox(
        "Производство",
        productions,
        key="context_production",
        on_change=_reset_asset,
    )

    # Оборудование
    equipment = (
        df.loc[
            (df["site_name"] == site)
            & (df["factory_name"] == factory)
            & (df["production_name"] == production)
        ]
        .sort_values("asset_name")
    )

    asset_options = {
        row["asset_name"]: row["asset_code"]
        for _, row in equipment.iterrows()
    }

    selected_asset_name = sidebar.selectbox(
        "Оборудование",
        list(asset_options.keys()),
        key="context_asset",
    )

    if selected_asset_name not in asset_options:
        sidebar.info("В этой группе нет оборудования.")
        return
    selected_asset_code = asset_options[selected_asset_name]

    st.session_state["equipment_context"] = {
        "plant_code": equipment.iloc[0]["plant_code"],
        "site_name": site,
        "factory_name": factory,
        "production_name": production,
        "asset_code": selected_asset_code,
        "asset_name": selected_asset_name,
    }

    return st.session_state["equipment_context"]
