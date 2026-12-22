"""Repair matrix, selected work orders and order details."""

import altair as alt
import pandas as pd
import streamlit as st
from trino.exceptions import TrinoConnectionError, TrinoQueryError

from views.domain_status import date_label, status_matrix
from views.repair_data import (
    ASSESSMENT_RANK, SLA_HOURS, order_details, repair_assets, repair_days, repair_snapshots, repair_sources,
)


DATA_ERRORS = (TrinoConnectionError, TrinoQueryError, OSError)
REPAIR_LABELS = {
    "critical": "Нужно вмешаться", "watch": "Нужно проверить", "normal": "Идёт по плану",
    "unknown": "Нет оценки", "no_orders": "Нет нарядов",
}


def orders_for_cell(snapshots, asset, interval):
    rows = snapshots[
        snapshots.asset_code.eq(asset) & snapshots.day.between(*(pd.Timestamp(d) for d in interval))
    ].copy()
    rows["rank"] = rows.status.map(ASSESSMENT_RANK)
    latest = rows.sort_values("day").drop_duplicates("repair_id", keep="last").set_index("repair_id").state_name
    strongest = rows.sort_values(["rank", "day"], ascending=[True, False]).drop_duplicates("repair_id")
    strongest["last_state"] = strongest.repair_id.map(latest).fillna("Нет оценки")
    strongest["assessment"] = strongest.status.map(REPAIR_LABELS)
    strongest.loc[strongest.status.eq("critical") & strongest.overdue, "assessment"] = "Срочный ремонт вышел за план"
    strongest.loc[strongest.status.eq("critical") & ~strongest.overdue, "assessment"] = "Срочный ремонт ждёт материалы"
    strongest.loc[strongest.status.eq("watch") & strongest.waiting, "assessment"] = "Ожидает материалы"
    strongest.loc[strongest.status.eq("watch") & ~strongest.waiting, "assessment"] = "Работа вышла за план"
    strongest.loc[strongest.status.eq("normal") & strongest.state.isin(("DONE", "CLOSED")), "assessment"] = "Работы завершены"
    strongest.loc[strongest.status.eq("normal") & strongest.state.eq("CANCELLED"), "assessment"] = "Наряд отменён"
    return strongest.sort_values(["rank", "priority", "planned_finish", "repair_id"])


def render_order_list(rows, name, interval, list_key, open_order):
    with st.container(border=True, key="repair-orders"):
        st.subheader(f"Наряды · {name}")
        st.caption(date_label(*interval))
        if rows.empty:
            st.info("За выбранные даты нет связанных нарядов.")
            return
        critical = rows.status.eq("critical").sum()
        watch = rows.status.eq("watch").sum()
        st.caption(f"Нужно вмешаться — {critical} · Проверить — {watch} · Всего — {len(rows)}")
        page = 0
        if len(rows) > 10:
            pages = (len(rows) + 9) // 10
            previous_key, previous_page = st.session_state.get("repair_list_page", (None, 0))
            index = min(previous_page, pages - 1) if previous_key == list_key else 0
            page = st.selectbox("Страница списка", range(pages), index=index,
                                format_func=lambda i: f"{i * 10 + 1}–{min((i + 1) * 10, len(rows))} из {len(rows)}",
                                key=list_key)
            st.session_state["repair_list_page"] = list_key, page
        for row in rows.iloc[page * 10:(page + 1) * 10].itertuples():
            order_col, details_col = st.columns([1.25, 1], gap="medium")
            order_col.button(f"№ {row.repair_id} · {row.repair_name}", key=f"{list_key}_{row.repair_id}",
                             on_click=open_order, args=(row.repair_id, interval), use_container_width=True)
            details_col.markdown(f"**{row.assessment}**")
            deadline = f"{row.planned_finish:%d.%m %H:%M}" if pd.notna(row.planned_finish) else "нет даты"
            details_col.caption(f"{row.last_state} · {row.priority_name or 'Приоритет не указан'} · План до {deadline}")


def render_matrix(line, interval, open_order):
    assets, _, _ = repair_sources()
    assets = repair_assets(assets, line)
    if assets.empty:
        st.info("У выбранной линии нет точной привязки к справочнику. Можно открыть все агрегаты площадки.")
        return
    daily = repair_days(line, interval)
    names = dict(zip(assets.asset_code, assets.asset_name))
    last = daily[daily.day.eq(pd.Timestamp(interval[1]))]
    st.caption(f"Агрегатов — {len(assets)} · Состояние на конец периода {interval[1]:%d.%m.%Y}")
    if last.covered.any():
        cols = st.columns(3)
        for col, field, label in zip(cols, ("critical", "waiting", "other_alert"),
                                     ("Срочные требуют вмешательства", "Ждут материалы", "Прочие отклонения")):
            col.metric(label, int(last[field].sum()))
    st.caption("Цвет зависит от планового окна работ и ожидания материалов. Для недели берём самый серьёзный день.")
    scope = f"{line}_{interval}"
    cell = status_matrix(
        daily, interval, chart_key=f"repair_matrix_{scope}", labels=names, row_title="Агрегат",
        status_labels=REPAIR_LABELS, selection_key="repair_selected_cell", show_details=False,
    )
    if cell is not None:
        dates = cell.start.date(), cell.end.date()
        if cell.status == "unknown":
            st.info("Оценка неполная. Для части работ нет истории, приоритета или плановых дат.")
        orders = orders_for_cell(repair_snapshots(line, interval), cell.domain, dates)
        render_order_list(orders, names[cell.domain], dates, f"repair_orders_{scope}_{cell.domain}_{dates}", open_order)
    elif st.session_state.get("repair_selected_cell"):
        st.caption("Выбери ячейку в текущем периоде, чтобы открыть список нарядов.")


def operation_hours(operations):
    plan = pd.to_numeric(operations.planned_duration, errors="coerce")
    operations["plan_hours"] = plan.where(
        plan.ge(0) & operations.planned_duration_unit_of_measure.str.strip().str.lower().eq("ч")
    )
    for field in ("started_at", "accounted_until", "open_since"):
        operations[field] = pd.to_datetime(operations[field])
    operations["actual_hours"] = pd.to_numeric(operations.actual_hours, errors="coerce")
    completed = operations.state.isin(("DONE", "CLOSED"))
    operations["delta_hours"] = (operations.actual_hours - operations.plan_hours).where(completed)
    operations["state_name"] = operations.state_name.fillna("Нет отметок")
    return operations


def render_operations(operations):
    st.subheader("Плановые часы и время по журналу")
    if operations.empty:
        st.info("Для этого наряда нет записей об операциях.")
        return
    operations = operation_hours(operations)
    st.caption(
        "Факт по журналу — сумма интервалов «В работе» до следующей смены статуса. "
        "Для открытого интервала в таблице указано, с какого времени он идёт. "
        "Разница с планом рассчитывается для завершённых операций."
    )
    series = operations.melt(
        id_vars=["operation_id", "name"], value_vars=["plan_hours", "actual_hours"],
        var_name="measure", value_name="hours",
    ).dropna(subset=["hours"])
    labels = {"plan_hours": "План", "actual_hours": "Факт по журналу"}
    series["label"] = series.measure.map(labels)
    if not series.empty:
        chart = alt.Chart(series).mark_bar(cornerRadiusEnd=3).encode(
            x=alt.X("hours:Q", title="Часы"),
            y=alt.Y("operation_id:N", title="Операция", sort=operations.operation_id.tolist()),
            yOffset=alt.YOffset("label:N", sort=list(labels.values())),
            color=alt.Color("label:N", title=None, scale=alt.Scale(domain=list(labels.values()), range=["#97aac6", "#2355bd"])),
            tooltip=[
                alt.Tooltip("operation_id:N", title="Операция"), alt.Tooltip("name:N", title="Работа"),
                alt.Tooltip("label:N", title="Показатель"), alt.Tooltip("hours:Q", title="Часы", format=".2f"),
            ],
        ).properties(height=max(145, 33 * len(operations)))
        st.altair_chart(chart, theme=None, use_container_width=True)
    table = operations[[
        "operation_id", "name", "state_name", "plan_hours", "actual_hours", "delta_hours",
        "started_at", "accounted_until", "open_since",
    ]].rename(columns={
        "operation_id": "Операция", "name": "Работа", "plan_hours": "План, ч", "actual_hours": "Факт, ч",
        "delta_hours": "Разница, ч", "state_name": "Последний статус операции",
        "started_at": "Первое начало", "accounted_until": "Последняя учтённая смена статуса",
        "open_since": "Открытый интервал с",
    })
    st.dataframe(table, hide_index=True, use_container_width=True, column_config={
        field: st.column_config.NumberColumn(format="%.2f") for field in ("План, ч", "Факт, ч", "Разница, ч")
    })


def render_order(order_id, interval):
    _, orders, history = repair_sources()
    match = orders[orders.repair_id.eq(order_id)]
    if match.empty:
        st.info("Наряд отсутствует в текущей поставке.")
        return
    row = match.iloc[0]
    cutoff = pd.Timestamp(interval[1]) + pd.Timedelta(days=1)
    if pd.isna(row.created_at) or row.created_at >= cutoff:
        st.info("На выбранную дату создание наряда не подтверждено.")
        return
    st.caption(f"Агрегат · {row.asset_code}")
    changes = history[history.repair_id.eq(order_id)].sort_values(["changed_at", "change_id"])
    past = changes[changes.changed_at.lt(cutoff)]
    status = past.iloc[-1].state_name if not past.empty else "Нет записи о статусе"
    st.subheader(row.repair_name)
    st.write(f"Статус на {interval[1]:%d.%m.%Y} — **{status}** · Приоритет — **{row.priority_name or 'не указан'}**")
    st.write(f"Создан — {row.created_at} · Плановое окно — {row.planned_start} — {row.planned_finish}")
    if pd.notna(row.created_at) and row.priority in SLA_HOURS:
        deadline = row.created_at + pd.Timedelta(hours=SLA_HOURS[row.priority])
        st.caption(f"Срок закрытия документа по нормативу — {deadline:%d.%m.%Y %H:%M} · Заказ SAP: {row.sap_order or '—'}")
    st.subheader("История статусов")
    st.dataframe(past[["changed_at", "state_name", "comment", "recorded_cause"]].fillna("—").rename(columns={
        "changed_at": "Время", "state_name": "Статус", "comment": "Комментарий", "recorded_cause": "Причина из журнала",
    }), hide_index=True, use_container_width=True)
    operations, defects, materials = order_details(order_id, row.asset_code, row.sap_order, cutoff)
    render_operations(operations)
    with st.expander("Дефекты и материалы"):
        st.caption("Связи по агрегату и заказу SAP. Один заказ SAP может относиться к нескольким нарядам.")
        st.write("Дефекты, зарегистрированные к концу периода")
        st.dataframe(defects[pd.to_datetime(defects.detected_at).lt(cutoff)], hide_index=True)
        st.write("Потребность и поставки по заказу SAP")
        st.dataframe(materials, hide_index=True)
