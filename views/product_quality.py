"""Drill down from product quality to the laboratory record and its norm."""

import altair as alt
import pandas as pd
import streamlit as st

from views.domain_status import date_label, status_matrix
from views.materials_data import RANK
from views.navigation import open_route
from views.overview_data import STATUS_LABELS
from views.product_quality_data import (
    DECISIONS, LINE, MFI, PHASES, batch_acceptance, checkpoints, end_of,
    norm_for, quality_days, quality_sources, relevant_batches,
)


PHASE_LABELS = {"START": "Начало", "MIDDLE": "Середина", "FINAL": "Финал"}
VARIABLES = {
    MFI: "ПТР", "20408": "Влага", "20415": "Ацетальдегид", "20422": "Цветность b*",
    "20429": "Карбоксильные группы", "20436": "Характеристическая вязкость", "20443": "Диэтиленгликоль",
}


def open_quality(level, **state):
    st.session_state.update(state)
    open_route("Домены", level)


def quality_matrix(line, interval):
    st.markdown(f"**{line[1]} · {date_label(*interval)}**")
    if line != LINE:
        st.info("Журнал приёмки в текущей поставке связан только с EXT-02.")
        return
    daily = quality_days(line, interval)
    if daily.empty:
        st.info("Журнал приёмки пуст.")
        return
    st.caption("Статус партии определяется по финальному ПТР, действующему нормативу и решению лаборатории.")
    grades = dict.fromkeys(sorted(daily.domain.unique()))
    grades = {grade: grade for grade in grades}
    with st.container(border=True):
        cell = status_matrix(daily, interval, chart_key=f"quality:{line}:{interval}", labels=grades,
                             row_title="Марка", selection_key="quality_selected_cell", show_details=False,
                             status_labels={**STATUS_LABELS, "no_orders": "Нет партий"})
    if cell is None:
        return
    dates = cell.start.date(), cell.end.date()
    batches = quality_sources()[0]
    final = checkpoints().query("var_id == @MFI and sample_point == 'FINAL'")
    scoped = relevant_batches(batches[batches.product_grade.eq(cell.domain)], dates, final)
    summary = batch_acceptance(scoped, dates[1], final)
    with st.container(border=True, key="quality-batches"):
        st.subheader(f"Партии {cell.domain} · {date_label(*dates)}", anchor=False)
        if summary.empty:
            st.info("Нет партий или решений по этой марке за выбранные даты.")
            return
        summary["rank"] = summary.status.map(RANK)
        for row in summary.sort_values(["rank", "started_at"]).itertuples():
            st.button(f"Партия {row.batch_id} →", on_click=open_quality, args=("quality_batch",),
                      kwargs={"quality_batch": row.batch_id, "quality_batch_interval": dates})
            st.caption(f"{STATUS_LABELS[row.status]} · {row.reason}")


def batch_context(state):
    batches = quality_sources()[0]
    match = batches[batches.batch_id.eq(state.quality_batch)]
    cutoff = end_of(state.quality_batch_interval)
    if match.empty or match.iloc[0].started_at >= cutoff:
        st.info("Партия недоступна на дату среза.")
        return None, pd.DataFrame()
    batch = match.iloc[0]
    all_rows = checkpoints()
    rows = all_rows[all_rows.batch_id.eq(batch.batch_id) & all_rows.entered_at.lt(cutoff)]
    return batch, rows


def quality_batch(state):
    batch, rows = batch_context(state)
    if batch is None:
        return
    cutoff = end_of(state.quality_batch_interval)
    summary = batch_acceptance(batch.to_frame().T, state.quality_batch_interval[1]).iloc[0]
    st.markdown(f"**{batch.product_grade} · {STATUS_LABELS[summary.status]}**")
    st.caption(f"Срез на {state.quality_batch_interval[1]:%d.%m.%Y} · Старт {batch.started_at:%d.%m.%Y %H:%M}")
    if batch.ended_at < cutoff:
        st.caption(f"Конец выпуска {batch.ended_at:%d.%m.%Y %H:%M}")
    st.write(summary.reason)
    if pd.notna(summary.visible_decision):
        st.caption(f"Решение LIMS · {DECISIONS[summary.visible_decision]} · {summary.decided_at:%d.%m.%Y %H:%M}")
    st.subheader("Приёмочные пробы", anchor=False)
    for phase, fraction in PHASES.items():
        sampled_at = batch.started_at + (batch.ended_at - batch.started_at) * fraction
        phase_rows = rows[rows.sample_point.eq(phase)]
        if phase_rows.empty:
            label = PHASE_LABELS[phase]
            st.caption(f"{label} · К дате среза нет валидного результата.")
            continue
        st.button(f"{PHASE_LABELS[phase]} · {sampled_at:%d.%m.%Y %H:%M} →",
                  on_click=open_quality, args=("quality_sample",),
                  kwargs={"quality_phase": phase, "quality_sample_label": PHASE_LABELS[phase]})
        st.caption(f"Показателей — {len(phase_rows)}")


def quality_sample(state):
    batch, rows = batch_context(state)
    if batch is None:
        return
    rows = rows[rows.sample_point.eq(state.quality_phase)]
    if rows.empty:
        st.info("В срезе нет опубликованных результатов этой пробы.")
        return
    st.markdown(f"**{batch.product_grade} · Отбор {rows.sampled_at.iloc[0]:%d.%m.%Y %H:%M}**")
    st.subheader("Показатели пробы", anchor=False)
    for row in rows.sort_values("var_id").itertuples(index=False):
        label = VARIABLES.get(row.var_id, row.var_id)
        st.button(f"{label} →", key=f"quality-task:{row.task_id}",
                  on_click=open_quality, args=("quality_indicator",),
                  kwargs={"quality_task": row.task_id, "quality_indicator_label": label})
        st.caption(f"{row.result:g} {row.uom}")


def indicator_context(state):
    batch, rows = batch_context(state)
    if batch is None or rows.empty:
        return None
    target = rows[rows.task_id.eq(state.quality_task) & rows.sample_point.eq(state.quality_phase)]
    if target.empty:
        st.info("Показатель недоступен на дату среза.")
        return None
    return target.iloc[0]


def quality_indicator(state):
    row = indicator_context(state)
    if row is None:
        return
    source, norm = norm_for(row)
    st.metric("Результат", f"{row.result:g} {row.uom}")
    st.caption(f"Запись LIMS № {row.task_id} · Отбор {row.sampled_at:%d.%m.%Y %H:%M} · "
               f"Ввод {row.entered_at:%d.%m.%Y %H:%M}")
    st.write(f"Метод {row.method_code} · Прибор {row.instrument_id} · Поверка до {row.valid_until:%d.%m.%Y}")
    if norm is None:
        st.info("Для этой марки, показателя и даты подтверждённый норматив отсутствует.")
        return
    st.write(f"{'Внутренний коридор LIMS' if source == 'LIMS' else 'Рабочий диапазон MES'} · "
             f"{norm.control_low:g}–{norm.control_high:g} {row.uom}")
    if source == "LIMS":
        st.caption(f"Зона по результату · {DECISIONS[row.computed]}. Решение по партии принимается по финальному ПТР.")
    st.button("Открыть норматив →", on_click=open_quality, args=("quality_norm",),
              kwargs={"quality_norm_label": norm.spec_version if source == "LIMS" else f"MES № {norm.vs_id}"})


def norm_chart(row, norm, source):
    bands = [(norm.control_low, norm.control_high, "Рабочий диапазон", "#dcece4")]
    if source == "LIMS":
        bands = [
            (norm.contract_low, norm.control_low, "Зона удержания", "#fff0d6"),
            (norm.control_low, norm.control_high, "Внутренний коридор", "#dcece4"),
            (norm.control_high, norm.contract_high, "Зона удержания", "#fff0d6"),
        ]
    left = min(row.result, bands[0][0])
    right = max(row.result, bands[-1][1])
    pad = max((right - left) * .12, .005)
    x = alt.X("low:Q", title=row.uom, scale=alt.Scale(domain=[left-pad, right+pad], zero=False))
    spans = alt.Chart(pd.DataFrame(bands, columns=["low", "high", "label", "fill"])).mark_rect().encode(
        x=x, x2="high:Q", color=alt.Color("fill:N", scale=None, legend=None),
        tooltip=[alt.Tooltip("label:N", title="Зона"), alt.Tooltip("low:Q", title="От"), alt.Tooltip("high:Q", title="До")],
    )
    marker = alt.Chart(pd.DataFrame({"low": [row.result]})).mark_rule(
        color="#2355a5", size=3
    ).encode(x=x, tooltip=alt.Tooltip("low:Q", title="Результат"))
    return (spans + marker).properties(height=55).configure_view(stroke=None)


def quality_norm(state):
    row = indicator_context(state)
    if row is None:
        return
    source, norm = norm_for(row)
    if norm is None:
        st.info("Норматив для записи не найден.")
        return
    st.markdown(f"**{VARIABLES.get(row.var_id, row.var_id)} · {row.product_grade} · {source}**")
    st.write(f"Результат **{row.result:g} {row.uom}** · коридор **{norm.control_low:g}–{norm.control_high:g} {row.uom}**")
    if source == "LIMS":
        st.write(f"Контрактные границы **{norm.contract_low:g}–{norm.contract_high:g} {row.uom}**")
        st.caption(f"Действует с {norm.effective_from:%d.%m.%Y} · утверждена {norm.approved_on:%d.%m.%Y} ({norm.approved_by})")
        st.caption(f"Метод {norm.method_code} · класс прибора {norm.instrument_class} · погрешность ±{norm.tolerance} {row.uom}")
        if pd.notna(norm.gate_closed_on) and norm.gate_closed_on < end_of(state.quality_batch_interval):
            st.caption(f"Проект {norm.project_name} · {norm.gate_name} · {norm.gate_id}, {norm.gate_closed_on:%d.%m.%Y}")
    else:
        st.caption("Рабочий диапазон технологического контроля MES. Решение о выпуске партии определяется по ПТР.")
    st.altair_chart(norm_chart(row, norm, source), width="stretch")
    st.caption("Синяя отметка — результат пробы.")
