"""Supply dates for individual reservation items as of the selected day."""

import json

import altair as alt
import pandas as pd
import streamlit as st

from views.materials_data import ITEM_KEY
from views.overview_data import STATUS_INK, STATUS_LABELS


ROW_HEIGHT = 37


def format_date(value):
    return "—" if pd.isna(value) else value.strftime("%d.%m.%Y")


def timeline_rows(items):
    rows = items.copy()
    rows["item_id"] = list(map("/".join, rows[ITEM_KEY].itertuples(index=False, name=None)))
    short_names = rows.material_name.str.split().str[:3].str.join(" ").str.slice(0, 29).str.rstrip()
    rows["label"] = rows.position + " · " + short_names
    repeated_label = rows.label.duplicated(keep=False)
    rows.loc[repeated_label, "label"] = rows.loc[repeated_label, "reservation"] + "/" + rows.loc[repeated_label, "label"]
    units = rows.unit.replace({"ST": "шт."})
    rows["quantity_label"] = [
        "—" if pd.isna(amount) else f"{amount:g} {unit}"
        for amount, unit in zip(rows.required_qty, units)
    ]
    rows["confirmation"] = rows.confirmed_on.where(rows.confirmed)
    rows["arrival"] = rows.posted_on.where(rows.receipt_seen & rows.receipt_qty.notna())
    fulfilled = rows.arrival.notna() & rows.receipt_qty.ge(rows.required_qty)
    rows["delay_end"] = rows.arrival.where(fulfilled, rows.day)
    rows["delay_days"] = (rows.delay_end - rows.required_on).dt.days.clip(lower=0).astype("Int64")
    rows["status_label"] = rows.status.map(STATUS_LABELS)
    rows["arrival_note"] = "Приход не подтверждён"
    rows.loc[rows.arrival.notna(), "arrival_note"] = rows.arrival.map(format_date)
    rows.loc[rows.arrival.notna() & ~fulfilled, "arrival_note"] += " · неполный объём"
    rows.loc[rows.posting_count.gt(1) | (rows.receipt_seen & rows.receipt_qty.isna()),
             "arrival_note"] = "Требуется детализация проводок"
    for field in ("required_on", "confirmation", "day"):
        rows[f"{field}_text"] = rows[field].map(format_date)
    rows["delay_label"] = rows.delay_days.astype("string").fillna("—")
    return rows


def timeline_chart(rows):
    dates = pd.concat([rows[key] for key in ("required_on", "confirmation", "arrival", "day")])
    left = (dates.min() - pd.Timedelta(days=1)).date().isoformat()
    right = (dates.max() + pd.Timedelta(days=1)).date().isoformat()
    frame = rows[["item_id", "label", "material_name", "status", "status_label",
                  "required_on", "confirmation", "arrival", "delay_end", "delay_label",
                  "required_on_text", "confirmation_text", "day_text", "arrival_note", "quantity_label"]].copy()
    for col in ("required_on", "confirmation", "arrival", "delay_end"):
        frame[col] = frame[col].dt.strftime("%Y-%m-%d")

    labels = frame.set_index("item_id").label.to_dict()
    # Use the reservation key as the encoded row identity. Descriptions and
    # position numbers may repeat across reservations of the same SAP order.
    labels_expr = f"{json.dumps(labels, ensure_ascii=False)}[datum.label]"
    y = alt.Y("item_id:N", sort=frame.item_id.tolist(), title=None,
              axis=alt.Axis(labelExpr=labels_expr, labelLimit=215, labelPadding=9, ticks=False))
    scale = alt.Scale(type="utc", domain=[left, right], nice=False)
    axis = alt.Axis(format="%d.%m", labelOverlap="greedy", labelSeparation=6, tickCount=8, grid=True)
    base = alt.Chart(frame).encode(y=y)

    def x(field):
        return alt.X(f"{field}:T", title=None, scale=scale, axis=axis)

    cutoff = alt.Chart(pd.DataFrame({"cutoff": [rows.day.iloc[0].date().isoformat()]})).mark_rule(
        color="#7b8496", strokeDash=[4, 3], aria=False
    ).encode(x=x("cutoff"))
    delay = base.transform_filter("datum.required_on && datum.delay_end > datum.required_on").mark_rule(
        strokeWidth=3, opacity=0.66, aria=False
    ).encode(
        x=x("required_on"), x2="delay_end:T",
        color=alt.Color("status:N", legend=None, scale=alt.Scale(
            domain=list(STATUS_INK), range=[STATUS_INK[key] for key in STATUS_INK]
        )),
    )
    need = base.mark_tick(color="#182c46", size=22, thickness=2, aria=False).encode(x=x("required_on"))
    # Point offsets are measured from the top of the ordinal band, while
    # Vega centers rules and ticks automatically.
    confirmation = base.mark_point(
        shape="diamond", filled=False, stroke="#2355a5", size=83, strokeWidth=2, opacity=1, aria=False
    ).encode(x=x("confirmation"), yOffset=alt.value(ROW_HEIGHT / 2 - 7))
    arrival = base.mark_point(shape="circle", filled=True, color="#2355a5", size=70, opacity=1, aria=False).encode(
        x=x("arrival"), yOffset=alt.value(ROW_HEIGHT / 2 + 7)
    )

    hit = frame.assign(window_start=left, window_end=right)
    select = alt.selection_point(name="supply_item", fields=["item_id"], toggle=False)
    targets = alt.Chart(hit).mark_rect(cursor="pointer").encode(
        x=x("window_start"), x2="window_end:T", y=y,
        color=alt.value("#2355a5"),
        opacity=alt.condition(select, alt.value(0.12), alt.value(0.001), empty=False),
        tooltip=[
            alt.Tooltip("material_name:N", title="Материал"),
            alt.Tooltip("status_label:N", title="Статус"),
            alt.Tooltip("quantity_label:N", title="Количество"),
            alt.Tooltip("required_on_text:N", title="Дата потребности"),
            alt.Tooltip("confirmation_text:N", title="Подтверждённая дата"),
            alt.Tooltip("arrival_note:N", title="Фактический приход"),
            alt.Tooltip("delay_label:N", title="Просрочка, дн."),
            alt.Tooltip("day_text:N", title="Срез на"),
        ],
    ).add_params(select)
    return alt.layer(cutoff, delay, need, confirmation, arrival, targets).properties(
        height=alt.Step(ROW_HEIGHT),
        description="Сроки материалов по позициям резервирования. Выберите строку для перехода к материалу.",
    ).configure_view(stroke=None).configure_axis(domain=False, gridColor="#edf0f4")


def supply_timeline(items, key, open_item):
    rows = timeline_rows(items)
    choices = {
        row.item_id: ((row.client, row.reservation, row.position), row.material_code)
        for row in rows.itertuples(index=False)
    }

    def select_item():
        points = st.session_state[key].selection.get("supply_item", [])
        if points and points[0].get("item_id") in choices:
            open_item(*choices[points[0]["item_id"]])

    st.subheader("Сроки поставки", anchor=False)
    st.caption("│ Дата потребности · ◇ Подтверждённая дата · ● Фактический приход · ┆ Дата среза")
    st.altair_chart(timeline_chart(rows), key=key, width="stretch", on_select=select_item,
                    selection_mode="supply_item")
