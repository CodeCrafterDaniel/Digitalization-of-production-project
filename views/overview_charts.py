"""Altair charts for the production overview and its domain drill-down."""

from datetime import timedelta

import altair as alt
import pandas as pd

from views.overview_data import DOMAINS, STATUS_BACKGROUND, STATUS_LABELS, worst_status


CHART_HEIGHT = 330
PLAN_COLOR = "#64748b"
ACTUAL_COLOR = "#2355bd"


def days_axis(first, last):
    return alt.X(
        "plot_time:T",
        scale=alt.Scale(type="utc", nice=False, domain=[str(first), str(last + timedelta(days=1))]),
        axis=alt.Axis(format="%d.%m", tickCount=7, grid=False, title=None),
    )


def status_fill():
    return alt.Fill(
        "status:N",
        scale=alt.Scale(domain=list(STATUS_BACKGROUND), range=list(STATUS_BACKGROUND.values())),
        legend=None,
    )


def percent_label(value):
    return "—" if pd.isna(value) else f"{value:.1f}".replace(".", ",") + " %"


def number_label(value, signed=False):
    if pd.isna(value):
        return "—"
    digits = f"{value:+,.1f}" if signed else f"{value:,.1f}"
    return digits.replace(",", " ").replace(".", ",").replace("-", "−")


def background_layers(statuses, selected_domains, separated, first, last):
    eligible = statuses[statuses["domain"].isin(selected_domains)].copy()
    if eligible.empty:
        return []
    if separated or len(selected_domains) == 1:
        bands = [eligible[eligible["domain"] == domain] for domain in selected_domains]
    else:
        grouped = eligible.groupby("day", sort=True)
        band = grouped["status"].agg(worst_status).reset_index()
        band["domain"] = "Сводный статус"
        # Raise only one fill mark per date, regardless of how many domains were selected.
        statuses_by_day = {
            day: " · ".join(f"{DOMAINS[r.domain]}: {STATUS_LABELS[r.status]}" for r in rows.itertuples())
            for day, rows in grouped
        }
        band["reason"] = band["day"].map(statuses_by_day)
        bands = [band]
    layers = []
    for index, band in enumerate(bands):
        band = band.assign(
            plot_time=band["day"],
            end=band["day"] + pd.Timedelta(days=1),
            domain_label=band["domain"].map(DOMAINS).fillna(band["domain"]),
            status_label=band["status"].map(STATUS_LABELS),
        )
        layers.append(alt.Chart(band).mark_rect().encode(
            x=days_axis(first, last),
            x2="end:T",
            y=alt.value(alt.ExprRef(expr=f"height * {index / len(bands)}")),
            y2=alt.value(alt.ExprRef(expr=f"height * {(index + 1) / len(bands)}")),
            fill=status_fill(),
            tooltip=[
                alt.Tooltip("plot_time:T", title="Дата", format="%d.%m.%Y"),
                alt.Tooltip("domain_label:N", title="Домен"),
                alt.Tooltip("status_label:N", title="Статус"),
                alt.Tooltip("reason:N", title="Основание"),
            ],
        ))
    return layers


def production_chart(frame, statuses, first, last, domains, separated, active_interval):
    series = frame.assign(
        plot_time=frame["day"] + pd.Timedelta(hours=12),
        plan_label=frame["plan_t"].map(number_label),
        actual_label=frame["actual_t"].map(number_label),
        deviation_label=(frame["actual_t"] - frame["plan_t"]).map(lambda value: number_label(value, signed=True)),
    )
    x = days_axis(first, last)
    y = alt.Y("value:Q", title="Выпуск, т", scale=alt.Scale(zero=True), axis=alt.Axis(tickCount=5))
    colors = alt.Scale(domain=["План", "Факт"], range=[PLAN_COLOR, ACTUAL_COLOR])
    lines = alt.Chart(series).transform_fold(["plan_t", "actual_t"], as_=["series", "value"]).transform_calculate(
        label="datum.series == 'plan_t' ? 'План' : 'Факт'"
    ).mark_line(strokeWidth=2.5, invalid="break-paths-filter-domains", clip=True).encode(
        x=x, y=y,
        color=alt.Color("label:N", scale=colors, legend=None),
        strokeDash=alt.StrokeDash("label:N", scale=alt.Scale(domain=["План", "Факт"], range=[[6, 4], [1, 0]]), legend=None),
        detail="series:N",
    )
    tooltip = alt.Chart(series).mark_point(size=120, opacity=0.01).encode(
        x=x, y=alt.Y("actual_t:Q", title="Выпуск, т"),
        tooltip=[
            alt.Tooltip("plot_time:T", title="Дата", format="%d.%m.%Y"),
            alt.Tooltip("plan_label:N", title="План, т"),
            alt.Tooltip("actual_label:N", title="Факт, т"),
            alt.Tooltip("deviation_label:N", title="Отклонение, т"),
        ],
    )
    brush = alt.selection_interval(
        name="overview_range", encodings=["x"], clear="dblclick", translate=False, zoom=False,
        mark=alt.BrushConfig(fill="#2355bd", fillOpacity=0.08, stroke="#2355bd", strokeOpacity=0.65),
    )
    layers = background_layers(statuses, domains, separated, first, last)
    if active_interval:
        # Draw the saved interval independently of Vega's transient selection.
        highlight = pd.DataFrame({"plot_time": [active_interval[0]], "end": [active_interval[1] + timedelta(days=1)]})
        layers.append(alt.Chart(highlight).mark_rect(fillOpacity=0.04, stroke="#2355bd", strokeOpacity=0.34).encode(
            x=x, x2="end:T", y=alt.value(0), y2=alt.value(alt.ExprRef(expr="height")),
        ))
    return alt.layer(*layers, lines.add_params(brush), tooltip).properties(
        height=CHART_HEIGHT,
        description="Суточный план и факт выпуска. Выделите даты мышью для отчёта.",
    ).configure_view(stroke=None).configure_axis(
        gridColor="#d8e1eb", gridOpacity=0.6, domain=False, tickColor="#bac7d5",
        labelColor="#52617a", titleColor="#52617a", labelFontSize=11, titleFontSize=11,
    )


def detail_chart(frame, labels=DOMAINS, row_title="Домен", initial_selection=None, status_labels=STATUS_LABELS):
    cells = frame.assign(
        domain_label=frame["domain"].map(labels),
        status_label=frame["status"].map(status_labels),
    )
    focus = alt.selection_point(name="status_cell", fields=["period_key", "domain"], toggle=False,
                                value=[initial_selection] if initial_selection else alt.Undefined)
    return alt.Chart(cells).mark_rect(cornerRadius=3, stroke="#ffffff", strokeWidth=1.5).encode(
        x=alt.X("period_key:O", sort="ascending", axis=alt.Axis(
            title=None, labelAngle=0, labelOverlap="greedy", labelSeparation=5,
            labelExpr="substring(datum.label, 8, 10) + '.' + substring(datum.label, 5, 7)",
        )),
        y=alt.Y("domain_label:N", sort=list(labels.values()), axis=alt.Axis(title=None, labelLimit=220)),
        fill=status_fill(),
        stroke=alt.condition(focus, alt.value("#2355bd"), alt.value("#ffffff"), empty=False),
        tooltip=[
            alt.Tooltip("period_label:N", title="Период"),
            alt.Tooltip("domain_label:N", title=row_title),
            alt.Tooltip("status_label:N", title="Статус"),
            alt.Tooltip("reason:N", title="Основание"),
        ],
    ).add_params(focus).properties(height=max(240, len(labels) * 26)).configure_view(stroke=None).configure_axis(ticks=False, domain=False)
