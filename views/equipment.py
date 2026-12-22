"""Equipment status matrix and the first equipment passport on EXT-02."""

import altair as alt
import pandas as pd
import streamlit as st
from trino.exceptions import TrinoConnectionError, TrinoQueryError

from views.domain_status import status_matrix
from views.equipment_data import FAILURE, OVERHEAT, daily_equipment, equipment_events, te204_readings
from views.overview_data import STATUS_LABELS, worst_status
from views.navigation import open_route
from views.repair_data import repair_sources


PASSPORT_ASSET = "E-204"


def render_matrix(equipment, interval, line, open_passport):
    if equipment is None:
        st.error("Справочник оборудования и журнал событий сейчас недоступны.")
        return
    if equipment.empty:
        st.info("Для выбранной линии в справочнике нет привязанных агрегатов.")
        return

    assets = equipment.drop_duplicates("asset_code")
    daily = daily_equipment(equipment, interval)
    status_by_asset = daily.groupby("domain")["status"].agg(worst_status)
    severity = {"critical": 0, "watch": 1, "unknown": 2, "normal": 3}
    ordered = assets.assign(priority=assets["asset_code"].map(status_by_asset).map(severity))
    ordered = ordered.sort_values(["priority", "criticality", "asset_name"], na_position="last")
    names = dict(zip(ordered["asset_code"], ordered["asset_name"]))

    st.subheader("Агрегаты линии")
    st.caption(
        f"Агрегатов в справочнике — {len(assets)} · "
        f"С подтверждённым отказом — {status_by_asset.eq('critical').sum()} · "
        f"Требуют внимания — {status_by_asset.eq('watch').sum()}"
    )
    st.caption("Цвет рассчитан по подтверждённым отказам и размеченным перегревам. Серые ячейки ещё не оценены.")
    if PASSPORT_ASSET in names:
        st.button("Паспорт E‑204 за весь период →", on_click=open_passport, args=(PASSPORT_ASSET, interval,))
    with st.container(border=True):
        chosen = status_matrix(
            daily, interval, chart_key=f"equipment_cells_{line}_{interval}", labels=names, row_title="Агрегат",
            selection_key="equipment_selected_cell",
        )
        if chosen is not None:
            dates = chosen.start.date(), chosen.end.date()
            asset = equipment[equipment.asset_code.eq(chosen.domain)]
            for event in equipment_events(asset, dates).itertuples():
                st.caption(f"{event.started_at:%d.%m %H:%M} · {event.event_kind} · {event.summary}")
            st.button(f"Паспорт {chosen.domain} за эти даты →", type="primary",
                      on_click=open_passport, args=(chosen.domain, dates))


def temperature_chart(readings, events, interval):
    first = pd.Timestamp(interval[0])
    end = pd.Timestamp(interval[1]) + pd.Timedelta(days=1)
    days = (end - first).days
    # Encode the source's wall-clock timestamps consistently, regardless of the browser's timezone.
    chart_timestamp = "%Y-%m-%dT%H:%M:%SZ"
    domain = [first.strftime(chart_timestamp), end.strftime(chart_timestamp)]
    x = alt.X("plot_time:T", title=None, scale=alt.Scale(type="utc", domain=domain),
              axis=alt.Axis(format="%d.%m %H:%M" if days <= 2 else "%d.%m", tickCount=7))
    y = alt.Y("reading:Q", title="Температура, °C", scale=alt.Scale(zero=False))
    layers = []

    overheats = events[events["event_kind"].eq(OVERHEAT) & events["ended_at"].notna()].assign(
        plot_time=lambda frame: frame["started_at"].clip(lower=first).dt.strftime(chart_timestamp),
        end_at=lambda frame: frame["ended_at"].clip(upper=end).dt.strftime(chart_timestamp),
        event_label=lambda frame: frame["started_at"].dt.strftime("%d.%m.%Y %H:%M"),
    )
    if not overheats.empty:
        layers.append(alt.Chart(overheats).mark_rect(color="#f5a421", opacity=0.16).encode(
            x=x, x2="end_at:T", tooltip=alt.Tooltip("event_label:N", title="Начало перегрева"),
        ))

    if days > 7:
        step = "6h" if days > 31 else "1h"
        series = readings.set_index("sampled_at")["reading"].resample(step).agg(["mean", "min", "max"])
        series = series.rename(columns={"mean": "reading", "min": "low", "max": "high"}).reset_index()
    else:
        series = readings.set_index("sampled_at")["reading"].asfreq("10min").reset_index()
    series["plot_time"] = series["sampled_at"].dt.strftime(chart_timestamp)
    series["time_label"] = series["sampled_at"].dt.strftime("%d.%m.%Y %H:%M")
    if days > 7:
        layers.append(alt.Chart(series).mark_area(color="#2355bd", opacity=0.17).encode(
            x=x, y=alt.Y("low:Q", title="Температура, °C", scale=alt.Scale(zero=False)), y2="high:Q",
        ))
    layers.append(alt.Chart(series).mark_line(
        color="#2355bd", strokeWidth=2.3, invalid="break-paths-filter-domains", point=days <= 2,
    ).encode(x=x, y=y, tooltip=[
        alt.Tooltip("time_label:N", title="Время источника"),
        alt.Tooltip("reading:Q", title="Средняя температура, °C" if days > 7 else "Температура, °C", format=".1f"),
    ]))

    limits = readings.dropna(subset=["critical_high"])
    if not limits.empty:
        changes = limits["critical_high"].ne(limits["critical_high"].shift())
        limits = limits[changes | (limits.index == limits.index[-1])].assign(
            plot_time=lambda frame: frame["sampled_at"].dt.strftime(chart_timestamp),
        )
        layers.append(alt.Chart(limits).mark_line(color="#92520b", strokeDash=[6, 4], interpolate="step-after").encode(
            x=x, y=alt.Y("critical_high:Q", title="Температура, °C", scale=alt.Scale(zero=False)),
            tooltip=alt.Tooltip("critical_high:Q", title="Порог из IIoT, °C", format=".1f"),
        ))

    failures = events[events["event_kind"].eq(FAILURE)].assign(
        plot_time=lambda frame: frame["started_at"].dt.strftime(chart_timestamp),
        event_label=lambda frame: frame["started_at"].dt.strftime("%d.%m.%Y %H:%M"),
    )
    if not failures.empty:
        layers.append(alt.Chart(failures).mark_rule(color="#ad304c", strokeWidth=2).encode(x=x, tooltip=[
            alt.Tooltip("event_label:N", title="Подтверждённый отказ"), alt.Tooltip("summary:N", title="Связь"),
        ]))

    return alt.layer(*layers).properties(height=320).configure_view(stroke=None)


def render_passport(equipment, interval, code, open_order):
    if equipment is None:
        st.error("Паспорт оборудования сейчас недоступен.")
        return
    asset = equipment[equipment["asset_code"].eq(code)]
    if asset.empty:
        st.info("Агрегат отсутствует в справочнике выбранной линии.")
        return

    record = asset.iloc[0]
    daily = daily_equipment(asset, interval)
    group = int(record.criticality) if pd.notna(record.criticality) else "не указана"
    st.markdown(f"**{STATUS_LABELS[worst_status(daily['status'])]}** · Группа критичности {group}")
    st.caption(record.technical_place)
    events = equipment_events(asset, interval)
    st.caption(f"Марка · {record.brand_name or '—'}  |  Серийный номер · {record.serial_number or '—'}")
    if code == PASSPORT_ASSET:
        st.button("Показания TE-204 →", on_click=open_route, args=("Домены", "readings"))
    st.subheader("Подтверждённые события")
    if events.empty:
        st.caption("За выбранные даты в журнале нет подтверждённых отказов или размеченных перегревов.")
    for event in events.itertuples():
        if event.event_kind == OVERHEAT and pd.notna(event.ended_at):
            stamp = f"{event.started_at:%d.%m.%Y %H:%M} — {event.ended_at:%H:%M}"
        else:
            stamp = f"{event.started_at:%d.%m.%Y %H:%M}"
        st.markdown(f"**{stamp} · {event.event_kind}** · {event.summary}")

        if event.event_kind == FAILURE:
            try:
                orders = repair_sources()[1]
            except (TrinoConnectionError, TrinoQueryError, OSError):
                st.caption("Связанный наряд сейчас недоступен.")
                continue
            match = orders[orders.repair_id.eq(event.source_id) & orders.asset_code.eq(code)]
            if len(match) == 1 and match.iloc[0].created_at < pd.Timestamp(interval[1]) + pd.Timedelta(days=1):
                st.button(f"Наряд № {event.source_id} →", on_click=open_order,
                          args=(event.source_id, interval, "passport"))


def render_readings(equipment, interval):
    if equipment is None or not equipment.asset_code.eq(PASSPORT_ASSET).any():
        st.info("Нет привязки TE-204 к выбранной линии.")
        return
    events = equipment_events(equipment[equipment.asset_code.eq(PASSPORT_ASSET)], interval)
    with st.container(border=True):
        st.subheader("TE‑204 · Температура зоны экструдера")
        try:
            readings = te204_readings(*interval)
        except (TrinoConnectionError, TrinoQueryError, OSError):
            st.error("Замеры TE‑204 сейчас недоступны.")
        else:
            if readings.empty:
                st.info("За выбранные даты замеров TE‑204 нет.")
            else:
                st.caption("Синяя линия — IIoT · Штриховая — порог источника · Янтарная полоса — размеченный перегрев · Красная линия — отказ")
                st.altair_chart(temperature_chart(readings, events, interval), theme=None, use_container_width=True)
                st.dataframe(readings.rename(columns={
                    "sampled_at": "Время источника", "reading": "Температура, °C",
                    "critical_high": "Верхний порог, °C",
                }), hide_index=True, width="stretch")
                st.caption("Время источника. Порог IIoT показан для сравнения. Цвет агрегата определяется по событиям.")
