"""Equipment, work order, reservation item and procurement screens."""

import pandas as pd
import streamlit as st

from views.domain_status import date_label, status_matrix
from views.materials_data import ITEM_KEY, RANK, assess, supply_days, supply_snapshots, supply_sources
from views.navigation import open_route
from views.overview_data import STATUS_LABELS, worst_status
from views.repair_data import repair_assets, repair_sources
from views.supply_timeline import format_date as date_text, supply_timeline


def open_material_level(level, **context):
    st.session_state.update(context)
    open_route("Домены", level)


def material_matrix(line, interval):
    assets = repair_assets(repair_sources()[0], line)
    if assets.empty:
        st.info("У выбранной линии нет точной привязки к агрегатам в ТОиР.")
        return
    names = dict(zip(assets.asset_code, assets.asset_name))
    st.markdown(f"**{line[1]} · {date_label(*interval)}**")
    st.caption("Выберите ячейку агрегата, чтобы увидеть наряды и связанные потребности SAP.")
    daily = supply_days(line, interval)
    names = dict(sorted(names.items(), key=lambda item: (RANK[worst_status(
        daily.loc[daily.domain.eq(item[0]), "status"])], item[1])))

    with st.container(border=True):
        cell = status_matrix(daily, interval, chart_key=f"materials:{line}:{interval}", labels=names,
                             row_title="Агрегат", selection_key="materials_selected_cell", show_details=False)
    if cell is None:
        return
    start, end = cell.start, cell.end
    rows = supply_snapshots(line, (start.date(), end.date()))
    match = rows[rows.asset_code.eq(cell.domain)]
    with st.container(border=True, key="materials-orders"):
        st.subheader(f"Наряды · {names[cell.domain]}")
        st.caption(f"{date_label(start, end)} · {STATUS_LABELS[cell.status]} · {cell.reason}")
        if match.empty:
            st.info("За этот период связанные наряды не найдены.")
            return
        orders = repair_sources()[1].set_index("repair_id")
        statuses = match.groupby("repair_id").status.agg(worst_status)
        order_ids = sorted(statuses.index, key=lambda key: (RANK[statuses[key]], key))
        per_page = 10
        saved_pages = st.session_state.setdefault("materials_list_pages", {})
        context = (line, start.date(), end.date(), cell.domain)
        pages = (len(order_ids) + per_page - 1) // per_page
        page = 1
        if pages > 1:
            page = st.selectbox("Страница списка нарядов", list(range(1, pages + 1)),
                                index=min(saved_pages.get(context, 1), pages) - 1, key=f"supply-page:{context}")
            st.session_state["materials_list_pages"] = {**saved_pages, context: page}
        for order_id in order_ids[(page-1)*per_page:page*per_page]:
            item = orders.loc[order_id]
            st.button(f"№ {order_id} · {item.repair_name}", key=f"supply-order:{order_id}",
                      on_click=open_material_level, args=("materials_order",),
                      kwargs={"materials_order": order_id, "materials_asset": cell.domain,
                              "materials_order_interval": (start.date(), end.date())})
            st.caption(f"{STATUS_LABELS[statuses[order_id]]} за период · SAP {item.sap_order}")


def order_items(line, order_id, asset, interval):
    assets, orders, history = repair_sources()
    match = orders[orders.repair_id.eq(order_id) & orders.asset_code.eq(asset)]
    if match.empty or asset not in set(repair_assets(assets, line).asset_code):
        return None, pd.DataFrame()
    order = match.iloc[0]
    day = pd.Timestamp(interval[1])
    cutoff = day + pd.Timedelta(days=1)
    if pd.isna(order.created_at) or order.created_at >= cutoff:
        return None, pd.DataFrame()
    changes = history[history.repair_id.eq(order_id) & history.changed_at.lt(cutoff)]
    latest = changes.sort_values(["changed_at", "change_id"]).tail(1)
    items = supply_sources()
    visible = items[items.sap_order.eq(order.sap_order) & items.plant_code.eq(line[0])
                    & items.order_created.le(day) & items.request_created.le(day)].copy()
    visible = assess(visible.assign(
        day=day, waiting=latest.state.eq("WAITING_MATERIALS").any(),
        shared_order=orders.sap_order.eq(order.sap_order).sum() > 1,
        priority=order.priority, planned_start=order.planned_start,
        covered=history.changed_at.min().normalize() <= day < history.loaded_at.max().normalize(),
    ))
    return order, visible


def value(value, default="—"):
    return default if pd.isna(value) or value == "" else str(value)


def open_item(key, material_code):
    open_material_level("materials_item", materials_item=key, materials_item_label=material_code)


def quantity(amount, unit):
    return "—" if pd.isna(amount) else f"{amount:g} {('шт.' if unit == 'ST' else unit)}"


def material_order(line, state):
    interval = state["materials_order_interval"]
    order, items = order_items(line, state.materials_order, state.materials_asset, interval)
    if order is None:
        st.info("Наряд недоступен в выбранном срезе.")
        return
    st.markdown(f"**{order.asset_code} · {order.repair_name}**")
    st.caption(f"Заказ SAP {order.sap_order} · Срез на {date_text(pd.Timestamp(interval[1]))}")
    if items.empty:
        st.info("К этой дате нет позиций с подтверждённой связью заказа SAP и заявки.")
        return
    if items.shared_order.any():
        st.info("Заказ SAP связан с несколькими нарядами. Показаны общие позиции заказа.")
    items["rank"] = items.status.map(RANK)
    items = items.sort_values(["rank", *ITEM_KEY])
    supply_timeline(items, f"supply_timeline:{order.repair_id}:{interval[1]}", open_item)
    st.subheader("Материалы по наряду")
    for row in items.itertuples():
        st.button(f"{row.material_name} · поз. {row.position} →",
                  key=f"reservation:{row.client}:{row.reservation}:{row.position}",
                  on_click=open_item, args=((row.client, row.reservation, row.position), row.material_code))
        st.caption(f"{STATUS_LABELS[row.status]} · {quantity(row.required_qty, row.unit)} "
                   f"к {date_text(row.required_on)}")


def material_item(line, state, *, delivery=False):
    interval = state["materials_order_interval"]
    order, items = order_items(line, state.materials_order, state.materials_asset, interval)
    if order is None or items.empty:
        st.info("Нет подтверждённой связи позиции с нарядом в выбранном срезе.")
        return
    key = state["materials_item"]
    match = items.set_index(ITEM_KEY)
    if key not in match.index:
        st.info("Позиция резервирования отсутствует в выбранном срезе.")
        return
    item = match.loc[key]
    st.markdown(f"**{item.material_name}**")
    st.caption(f"Агрегат {order.asset_code} · Наряд № {order.repair_id} · Срез на {date_text(item.day)}")
    if item.shared_order:
        st.caption(f"Общая потребность заказа SAP {order.sap_order} для нескольких нарядов.")
    if delivery and item.ordered:
        st.subheader(f"Заказ поставщику {item.purchase_order} / {item.purchase_position}")
        st.caption(f"Код поставщика {value(item.supplier)} · Заказано {quantity(item.ordered_qty, item.unit)}")
        receipt_basis = "—"
        if item.receipt_seen and pd.notna(item.receipt_qty):
            receipt_basis = f"Документ {item.receipt_doc} · {quantity(item.receipt_qty, item.unit)}"
        st.dataframe(pd.DataFrame([
            ("Создание заявки", date_text(item.request_created), f"{item.request_id} / {item.request_position}"),
            ("Оформление заказа", date_text(item.purchased_on), value(item.purchase_order)),
            ("План поставки", date_text(item.planned_on), "График SAP"),
            ("Подтверждённая дата", date_text(item.confirmed_on) if item.confirmed else "—",
             f"Подтверждение {item.confirmation_id} от {date_text(item.confirmed_at)}" if item.confirmed else "—"),
            ("Приход SAP", date_text(item.posted_on) if receipt_basis != "—" else "—", receipt_basis),
        ], columns=["Событие", "Дата", "Основание"]), hide_index=True, width="stretch")
        if item.posting_count > 1 or (item.receipt_seen and pd.isna(item.receipt_qty)):
            st.info("Для расчёта прихода нужна детализация проводок SAP.")
        elif not item.receipt_seen:
            st.info("К концу среза подтверждённого прихода нет.")
        return
    st.write(f"**{STATUS_LABELS[item.status]}** · {item.reason}.")
    st.write(f"Резервирование {key[1]} / {key[2]} · {quantity(item.required_qty, item.unit)} "
             f"к {date_text(item.required_on)}")
    st.write(f"Склад {value(item.warehouse)}")
    if pd.notna(item.stock_qty) and value(item.stock_month, "") < item.day.strftime("%Y-%m"):
        st.caption(f"Справочный свободный остаток за {item.stock_month} · {quantity(item.stock_qty, item.unit)}")
    if item.ordered:
        st.button(f"Поставка {item.purchase_order} / {item.purchase_position} →",
                  on_click=open_material_level, args=("materials_delivery",))
    else:
        st.info("К концу среза заказ поставщику ещё не подтверждён документами SAP.")
