"""Domain summaries and status detail, shared by the report and the Domains page."""

from datetime import date
from html import escape

import streamlit as st

from views.overview_charts import detail_chart
from views.overview_data import (
    DOMAINS,
    MAX_DAILY_STATUS_DAYS,
    STATUS_INK,
    STATUS_LABELS,
    period_summary,
    status_periods,
)


def date_label(start: date, end: date) -> str:
    if start == end:
        return start.strftime("%d.%m.%Y")
    return f"{start:%d.%m.%Y} — {end:%d.%m.%Y}"


def status_legend(labels=STATUS_LABELS):
    legend = "".join(
        f'<span><span class="ov-dot" style="--status:{STATUS_INK[key]}" aria-hidden="true"></span>'
        f"{label}</span>" for key, label in labels.items()
    )
    st.markdown(f'<div class="ov-legend">{legend}</div>', unsafe_allow_html=True)


def show_statuses(statuses, period, demo, *, selected=False, grid=False):
    with st.container(border=True, key="domain-status-grid" if grid else "overview-statuses"):
        st.subheader("Светофор доменов")
        scope = "Выделенный период" if selected else "Общий период"
        demo_label = " · Демо-статусы в остальных доменах" if demo else ""
        st.caption(f"{date_label(*period)} · {scope}{demo_label}")
        cards = "".join(
            f'<div class="ov-domain" style="--status:{STATUS_INK[status]}">'
            f'<span class="ov-dot" aria-hidden="true"></span><div><strong>{escape(label)}</strong>'
            f'<small><span class="ov-status">{STATUS_LABELS[status]}</span> · {escape(reason)}</small>'
            "</div></div>"
            for label, status, reason in period_summary(statuses)
        )
        layout = "ov-domain-grid" if grid else "ov-domain-list"
        st.markdown(f'<div class="{layout}">{cards}</div>', unsafe_allow_html=True)


def status_matrix(details, interval, *, chart_key, labels=DOMAINS, row_title="Домен",
                  status_labels=STATUS_LABELS, selection_key=None, show_details=True):
    weekly = (interval[1] - interval[0]).days + 1 > MAX_DAILY_STATUS_DAYS
    st.subheader("Статусы по неделям" if weekly else "Статусы по дням")
    if weekly:
        st.caption(
            "Неделя начинается в понедельник. Цвет показывает самый серьёзный статус "
            "за дни недели, которые попали в выбранный период."
        )
    status_legend(status_labels)
    cells = status_periods(details, weekly)
    cells["period_key"] = cells["start"].dt.strftime("%Y-%m-%d")
    cells["period_label"] = [date_label(start, end) for start, end in zip(cells["start"], cells["end"])]
    saved = st.session_state.get(selection_key) if selection_key else None
    initial = None
    if selection_key:
        seed_key = f"{selection_key}_seed"
        revision = (st.session_state.get("page_navigation"), chart_key)
        seeded_revision, initial = st.session_state.get(seed_key, (None, None))
        if seeded_revision != revision:
            initial = saved
            st.session_state[seed_key] = revision, initial
    event = st.altair_chart(
        detail_chart(cells, labels, row_title, initial, status_labels), theme=None, use_container_width=True,
        on_select="rerun", key=chart_key,
    )
    selection = event.selection.get("status_cell", [])
    if not selection and not saved:
        st.caption("Выбери ячейку, чтобы увидеть основание статуса.")
        return
    chosen = ({k: selection[0].get(k) for k in ("period_key", "domain")} if selection else saved)
    matching = cells[(cells["period_key"] == chosen.get("period_key"))
                     & (cells["domain"] == chosen.get("domain"))]
    if matching.empty:
        return
    if selection_key:
        if chosen != saved and selection_key != "report_selected_cell":
            st.session_state["reveal_selection"] = selection_key
        st.session_state[selection_key] = chosen
    row = matching.iloc[0]
    if not show_details:
        return row
    with st.container(border=True, key="matrix-detail"):
        st.markdown(f"**{labels[row.domain]} · {row.period_label}**")
        st.write(f"{status_labels[row.status]}. {row.reason}")
        if weekly:
            days = details[(details["domain"] == row.domain) & details["day"].between(row.start, row.end)]
            for day in days.itertuples():
                st.caption(f"{day.day:%d.%m} · {status_labels[day.status]} · {day.reason}")
    return row
