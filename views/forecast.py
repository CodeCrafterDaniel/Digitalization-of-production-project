"""Drill down from an equipment risk signal to a forecast and observed outcome."""

import altair as alt
import pandas as pd
import streamlit as st

from views.domain_status import date_label, status_matrix
from views.forecast_data import (
    MODEL, RUL, THRESHOLD, asset_forecasts, end_of, forecast_days,
    forecast_monitors, forecast_sources, known_outcomes, matching_failures,
)
from views.materials_data import RANK
from views.navigation import open_route
from views.overview_data import STATUS_LABELS, worst_status
from views.repair_data import repair_assets, repair_sources


def open_forecast(level, **context):
    st.session_state.update(context)
    open_route("Домены", level)


def forecast_matrix(line, interval):
    assets = repair_assets(repair_sources()[0], line)
    st.markdown(f"**{line[1]} · {date_label(*interval)}**")
    if assets.empty:
        st.info("У выбранной линии нет точной привязки к агрегатам.")
        return
    st.caption("Порог модели — 0,103. Оранжевый означает предупреждение. Красный означает подтверждённый отказ.")
    daily = forecast_days(line, interval)
    severity = daily.groupby("domain").status.agg(worst_status).map(RANK)
    names = dict(sorted(zip(assets.asset_code, assets.asset_name), key=lambda row: (severity[row[0]], row[1])))
    with st.container(border=True):
        cell = status_matrix(daily, interval, chart_key=f"forecast:{line}:{interval}", labels=names,
                             row_title="Агрегат", selection_key="forecast_selected_cell", show_details=False)
    if cell is not None:
        dates = cell.start.date(), cell.end.date()
        with st.container(border=True, key="forecast-selection"):
            st.write(f"**{names[cell.domain]} · {date_label(*dates)}**")
            st.caption(f"{STATUS_LABELS[cell.status]} · {cell.reason}")
            st.button("Прогнозы агрегата →", on_click=open_forecast, args=("forecast_asset",),
                      kwargs={"forecast_asset": cell.domain, "forecast_asset_interval": dates, "forecast_selected_hour": None})


def risk_chart(rows, events, interval):
    rows = rows.assign(plot_value=rows.value.where(rows.usable))
    # Scores are issued hourly. Keep the gaps visible, and aggregate only for a long chart.
    long_period = (interval[1] - interval[0]).days >= 31
    if long_period:
        rows = (rows.set_index("available_at").plot_value.resample("1D").max()
                .rename("plot_value").reset_index())
    rows["stamp"] = rows.available_at.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    time_format = "%d.%m.%Y" if long_period else "%d.%m.%Y %H:%M"
    rows["time_label"] = rows.available_at.dt.strftime(time_format)
    scale = alt.Scale(type="utc", domain=[
        pd.Timestamp(interval[0]).strftime("%Y-%m-%dT%H:%M:%SZ"),
        end_of(interval).strftime("%Y-%m-%dT%H:%M:%SZ"),
    ])
    single_day = interval[0] == interval[1]
    ticks = {"interval": "hour", "step": 3} if single_day else {
        "interval": "day", "step": max(1, (interval[1] - interval[0]).days // 7)
    }
    x = alt.X("stamp:T", scale=scale, title=None, axis=alt.Axis(
        format="%H:%M" if single_day else "%d.%m", tickCount=ticks, labelOverlap="greedy",
    ))
    score = alt.Chart(rows).mark_line(color="#2355a5", strokeWidth=2, invalid="break-paths-filter-domains").encode(
        x=x, y=alt.Y("plot_value:Q", title="Скор модели", scale=alt.Scale(zero=True)),
        tooltip=[alt.Tooltip("time_label:N", title="День расчёта" if long_period else "Время расчёта"),
                 alt.Tooltip("plot_value:Q", title="Максимальный скор" if long_period else "Валидный скор", format=".3f")],
    )
    threshold = alt.Chart(pd.DataFrame({"threshold": [THRESHOLD]})).mark_rule(
        color="#9b641b", strokeDash=[5, 4]
    ).encode(y="threshold:Q", tooltip=alt.Tooltip("threshold:Q", title="Порог", format=".3f"))
    failure = alt.Chart(events.assign(
        stamp=events.occurred_at.dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        time_label=events.occurred_at.dt.strftime("%d.%m.%Y %H:%M"),
    )).mark_rule(color="#a32544", strokeWidth=2).encode(
        x=x, tooltip=[alt.Tooltip("time_label:N", title="Подтверждённый отказ"),
                      alt.Tooltip("repair_id:N", title="Наряд")],
    )
    return alt.layer(score, threshold, failure).properties(height=240).configure_view(stroke=None)


def render_asset(state):
    asset = state.forecast_asset
    interval = state.forecast_asset_interval
    rows = asset_forecasts(asset, interval)
    all_scores, outcomes = forecast_sources()
    events = known_outcomes(outcomes, asset, interval)
    st.markdown(f"**{asset} · {date_label(*interval)}**")
    if rows.empty and events.empty:
        st.info("В этом срезе нет прогнозов или зарегистрированных отказов агрегата.")
        return
    st.caption("Скор по времени расчёта · пунктир — порог 0,103 · красная отметка — подтверждённый отказ")
    st.altair_chart(risk_chart(rows, events, interval), width="stretch")
    valid = rows[rows.usable]
    if not valid.empty:
        latest = valid.iloc[-1]
        st.caption(f"Валидных прогнозов — {len(valid)} из {len(rows)}. Максимум — {valid.value.max():.3f}.")
        latest_rul = all_scores[all_scores.kind.eq(RUL) & all_scores.asset_code.eq(asset)
                                & all_scores.valid.eq(True) & all_scores.available_at.lt(end_of(interval))
                                & all_scores.measured_at.lt(end_of(interval))
                                & all_scores.value.ge(0)].sort_values("available_at").tail(1)
        if not latest_rul.empty:
            resource = latest_rul.iloc[0]
            st.caption(f"Остаточный ресурс — {resource.value:g} сут. по оценке от {resource.measured_at:%d.%m %H:%M}.")
        with st.expander("Мониторинг модели"):
            monitors = forecast_monitors(latest.version, latest.deploy_id, end_of(interval))
            if monitors.empty:
                st.caption("На дату среза нет метрик для этой версии и развёртывания.")
            else:
                st.dataframe(monitors.drop_duplicates("monitor_name").rename(columns={
                    "monitor_name": "Метрика", "current_state": "Статус", "value": "Значение", "checked_at": "Расчёт",
                }), hide_index=True, width="stretch")
    else:
        st.warning("Валидных оценок риска в срезе нет.")
    if not rows.empty:
        st.subheader("Почасовой прогноз", anchor=False)
        default_rows = valid
        if not events.empty:
            first = events.iloc[0].occurred_at
            predecessors = valid[valid.available_at.lt(first) & valid.horizon_end.ge(first)]
            if not predecessors.empty:
                default_rows = predecessors
        peak = int(default_rows.value.idxmax()) if not default_rows.empty else 0
        key = f"forecast_choice:{asset}:{interval}"
        saved = state.get("forecast_selected_hour")
        selected = st.selectbox("Время данных и скор", rows.index.tolist(),
                                index=saved if saved in rows.index else peak, key=key,
                                format_func=lambda i: forecast_label(rows.loc[i]))
        row = rows.loc[selected]
        st.button("Открыть прогноз →", on_click=open_forecast, args=("forecast_detail",),
                  kwargs={"forecast_prediction": (row.execution_id, row.measured_at),
                          "forecast_prediction_label": row.measured_at.strftime("%d.%m %H:%M"),
                          "forecast_selected_hour": selected})
    for event in events.itertuples():
        st.error(f"Подтверждённый отказ {event.occurred_at:%d.%m.%Y в %H:%M} · наряд № {event.repair_id}")


def forecast_label(row):
    score = f"{row.value:.3f}" if row.usable else "без валидной оценки"
    return f"{row.measured_at:%d.%m.%Y %H:%M} · {score}"


def selected_prediction(state):
    rows = asset_forecasts(state.forecast_asset, state.forecast_asset_interval)
    execution, measured_at = state.forecast_prediction
    match = rows[rows.execution_id.eq(execution) & rows.measured_at.eq(measured_at)]
    return None if match.empty else match.iloc[0]


def render_prediction(state):
    row = selected_prediction(state)
    if row is None:
        st.info("Прогноз недоступен в этом срезе.")
        return
    _, outcomes = forecast_sources()
    cutoff = end_of(state.forecast_asset_interval)
    st.markdown(f"**{row.asset_code} · данные {row.measured_at:%d.%m.%Y %H:%M}**")
    st.caption(f"{MODEL} · версия {row.version} · расчёт {row.available_at:%d.%m.%Y %H:%M}")
    if not row.usable:
        st.warning("Оценка невалидна. Она исключена из сигналов и сопоставления с отказами.")
        return
    st.write(f"Скор **{row.value:.3f}** · порог **{THRESHOLD:.3f}**")
    st.write(f"Горизонт до **{row.horizon_end:%d.%m.%Y %H:%M}**")
    st.subheader("Подтверждённый отказ", anchor=False)
    matches = matching_failures(row, outcomes, cutoff)
    if matches.empty:
        previous = outcomes[outcomes.asset_code.eq(row.asset_code)
                            & outcomes.occurred_at.ge(row.horizon_start)
                            & outcomes.occurred_at.le(row.available_at)
                            & outcomes.occurred_at.lt(cutoff)]
        if previous.empty:
            st.info("В доступной истории к дате среза подтверждённого отказа в горизонте нет.")
        else:
            st.info("Зарегистрированный отказ в этом окне произошёл до расчёта прогноза.")
        return
    for event in matches.itertuples():
        st.button(f"{event.occurred_at:%d.%m.%Y %H:%M} · Наряд № {event.repair_id} →",
                  key=f"failure:{event.asset_code}:{event.occurred_at}", on_click=open_forecast,
                  args=("forecast_failure",), kwargs={"forecast_event": event.occurred_at})


def render_failure(state, open_repair_order):
    row = selected_prediction(state)
    if row is None:
        st.info("Прогноз недоступен в этом срезе.")
        return
    _, outcomes = forecast_sources()
    events = matching_failures(row, outcomes, end_of(state.forecast_asset_interval))
    event = events[events.occurred_at.eq(state.forecast_event)]
    if event.empty:
        st.info("Подтверждённый отказ не найден для этого прогноза.")
        return
    event = event.iloc[0]
    st.markdown(f"**{event.asset_code} · {event.occurred_at:%d.%m.%Y в %H:%M}**")
    lead = event.occurred_at - row.available_at
    hours, seconds = divmod(int(lead.total_seconds()), 3600)
    st.write(f"Прогноз рассчитан за {hours} ч {seconds // 60} мин до отказа.")
    st.caption(f"Идентификатор подтверждения · {event.confirmed_by} · SAP {event.sap_order}")
    if pd.notna(event.downtime_hours):
        st.write(f"Простой по журналу отказов — **{event.downtime_hours:g} ч**.")
    _, orders, _ = repair_sources()
    linked = orders.repair_id.eq(event.repair_id) & orders.asset_code.eq(event.asset_code) & orders.sap_order.eq(event.sap_order)
    if linked.any():
        st.button(f"Открыть наряд № {event.repair_id} →", on_click=open_repair_order,
                  args=(event.repair_id, (event.occurred_at.date(), event.occurred_at.date()), "forecast_failure"))
