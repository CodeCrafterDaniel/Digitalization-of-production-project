"""Acceptance results and effective specifications, with historical visibility."""

import pandas as pd
import streamlit as st

from lakehouse.client import read_sql
from views.overview_data import worst_status
from views.repair_data import ACTIVE


LINE = ("9011", "EXT-02")
PHASES = {"START": 0.15, "MIDDLE": 0.50, "FINAL": 0.85}
MFI = "20401"
DECISIONS = {"released": "Выпущена", "hold": "Удержана", "regrade": "Пересортировка"}
DECISION_STATUS = {"released": "normal", "hold": "watch", "regrade": "critical"}


def end_of(interval):
    return pd.Timestamp(interval[1]).normalize() + pd.Timedelta(days=1)


@st.cache_data(ttl=120, show_spinner=False)
def quality_sources():
    batches = read_sql(f"""
        SELECT batch_id, product_code, product_grade, production_unit_id, started_at, ended_at
        FROM iceberg.core.batches WHERE {ACTIVE} AND production_unit_id = '204'
    """)
    results = read_sql(f"""
        SELECT task_id, batch_id, prod_id AS product_code, pu_id AS production_unit_id,
               var_id, sample_point, try_cast(sampled_at AS timestamp(6)) AS sampled_at,
               try_cast(entered_at AS timestamp(6)) AS entered_at, try_cast(result AS double) AS result,
               uom, instrument_id, try_cast(instrument_valid_until AS timestamp(6)) AS valid_until,
               method_code, analyst_id, nullif(spec_version, '') AS spec_version,
               nullif(decision, '') AS decision, decided_by,
               try_cast(decided_at AS timestamp(6)) AS decided_at, try_cast(source_row AS bigint) AS source_row
        FROM iceberg.raw.w11_quality_task
        WHERE {ACTIVE} AND pu_id = '204' AND tech_is_deleted = 'false' AND is_cancelled = '0'
          AND sample_point IN ('START', 'MIDDLE', 'FINAL') AND nullif(batch_id, '') IS NOT NULL
    """)
    lims = read_sql(f"""
        SELECT s.spec_version, s.prod_id AS product_code, s.var_id, s.var_name,
               try_cast(s.l_control AS double) AS control_low, try_cast(s.u_control AS double) AS control_high,
               try_cast(s.l_contract AS double) AS contract_low, try_cast(s.u_contract AS double) AS contract_high,
               s.method_code, s.instrument_class, s.tolerance,
               try_cast(s.approved_on AS date) AS approved_on, s.approved_by, s.gate_id,
               try_cast(s.effective_from AS date) AS effective_from, try_cast(s.effective_to AS date) AS effective_to,
               g.gate_name, try_cast(g.fact_date AS date) AS gate_closed_on, p.project_name
        FROM iceberg.raw.w11_spec_versions_20261001_20261231 s
        LEFT JOIN iceberg.raw.w11_project_gate g ON s.load_id = g.load_id AND s.gate_id = g.gate_id
            AND g.tech_is_deleted = 'false'
        LEFT JOIN iceberg.raw.w11_project p ON g.load_id = p.load_id AND g.project_id = p.project_id
            AND p.tech_is_deleted = 'false'
        WHERE s.{ACTIVE}
    """)
    mes = read_sql(f"""
        SELECT vs_id, prod_id AS product_code, var_id, try_cast(l_control AS double) AS control_low,
               try_cast(u_control AS double) AS control_high, try_cast(target AS double) AS target,
               try_cast(effective_date AS timestamp(6)) AS effective_from,
               try_cast(expiration_date AS timestamp(6)) AS effective_to
        FROM iceberg.raw.w07_var_specs WHERE {ACTIVE} AND tech_is_deleted = 'false' AND is_defined = '1'
    """)
    for frame, fields in [
        (batches, ("started_at", "ended_at")),
        (results, ("sampled_at", "entered_at", "valid_until", "decided_at")),
        (lims, ("approved_on", "effective_from", "effective_to", "gate_closed_on")),
        (mes, ("effective_from", "effective_to")),
    ]:
        for field in fields:
            frame[field] = pd.to_datetime(frame[field])
    keys = [(batches, ["batch_id"]), (results, ["task_id"]),
            (lims, ["spec_version", "var_id"]), (mes, ["vs_id"])]
    if any(frame.duplicated(key).any() for frame, key in keys):
        raise ValueError("Повтор ключа в источниках качества")
    return batches, results, lims, mes


@st.cache_data(ttl=120, show_spinner=False)
def checkpoints():
    batches, results, lims, _ = quality_sources()
    joined = results.merge(batches, on=["batch_id", "production_unit_id", "product_code"],
                           validate="many_to_one")
    expected = joined.started_at + (joined.ended_at - joined.started_at) * joined.sample_point.map(PHASES)
    eligible = joined.sampled_at.eq(expected) & joined.sampled_at.lt(joined.ended_at)
    valid = (joined.result.notna() & joined.sampled_at.le(joined.valid_until)
             & joined.entered_at.ge(joined.sampled_at))
    rows = (joined[eligible & valid].sort_values("source_row")
            .drop_duplicates(["batch_id", "sample_point", "var_id", "sampled_at"]))
    rows = rows.merge(
        lims[["spec_version", "var_id", "product_code", "method_code", "approved_on",
              "effective_from", "effective_to", "control_low", "control_high", "contract_low", "contract_high"]],
        on=["spec_version", "var_id", "product_code", "method_code"], how="left", validate="many_to_one",
    )
    day = rows.sampled_at.dt.normalize()
    limits_ordered = (rows.contract_low.le(rows.control_low) & rows.control_low.le(rows.control_high)
                      & rows.control_high.le(rows.contract_high))
    rows["norm_valid"] = (day.ge(rows.effective_from) & day.ge(rows.approved_on)
                          & (rows.effective_to.isna() | day.le(rows.effective_to))
                          & limits_ordered & rows.uom.eq("г/10 мин") & rows.var_id.eq(MFI))
    rows["computed"] = None
    rows.loc[rows.norm_valid, "computed"] = "regrade"
    within_contract = rows.result.between(rows.contract_low, rows.contract_high) & rows.norm_valid
    rows.loc[within_contract, "computed"] = "hold"
    rows.loc[within_contract & rows.result.between(rows.control_low, rows.control_high), "computed"] = "released"
    return rows


def batch_window(batches, interval):
    return batches[batches.started_at.lt(end_of(interval)) & batches.ended_at.gt(pd.Timestamp(interval[0]))]


def batch_acceptance(batches, day, final=None):
    if final is None:
        final = checkpoints().query("var_id == @MFI and sample_point == 'FINAL'")
    cutoff = pd.Timestamp(day).normalize() + pd.Timedelta(days=1)
    final = final[final.entered_at.lt(cutoff)]
    summary = batches.merge(final[["batch_id", "task_id", "result", "computed", "decision", "decided_at", "entered_at"]],
                            on="batch_id", how="left", validate="one_to_one")
    signed = (summary.decided_at.lt(cutoff) & summary.decided_at.ge(summary.entered_at)
              & summary.decision.isin(DECISIONS))
    summary["status"] = "unknown"
    summary["reason"] = "К дате среза нет валидного финального ПТР."
    measured = summary.task_id.notna()
    summary.loc[measured & summary.computed.isna(), "reason"] = "Не подтверждён норматив финальной пробы."
    pending = measured & summary.computed.notna() & ~signed
    summary.loc[pending, ["status", "reason"]] = "watch", "Финальный ПТР есть. Решение ещё не зарегистрировано."
    agreed = signed & summary.decision.eq(summary.computed)
    summary.loc[signed & ~agreed, "reason"] = "Решение не согласуется с проверкой по действующей версии."
    summary.loc[agreed, "status"] = summary.loc[agreed, "decision"].map(DECISION_STATUS)
    summary.loc[agreed, "reason"] = summary.loc[agreed, "decision"].map({
        "released": "Финальный ПТР во внутреннем коридоре. Партия выпущена.",
        "hold": "Финальный ПТР за внутренним коридором, в пределах контракта. Партия удержана.",
        "regrade": "Финальный ПТР вне контракта. Партия направлена на пересортировку.",
    })
    summary["visible_decision"] = summary.decision.where(signed)
    return summary


def relevant_batches(batches, interval, final):
    # A decision entered after production still belongs to the day of its registration.
    lower = pd.Timestamp(interval[0])
    cutoff = end_of(interval)
    after = pd.concat([final.loc[final[field].ge(lower) & final[field].lt(cutoff), "batch_id"]
                       for field in ("entered_at", "decided_at")])
    ids = set(batch_window(batches, interval).batch_id) | set(after)
    return batches[batches.batch_id.isin(ids) & batches.started_at.lt(cutoff)]


@st.cache_data(ttl=120, max_entries=12, show_spinner=False)
def quality_days(line, interval):
    if line != LINE:
        return pd.DataFrame(columns=["day", "domain", "status", "reason"])
    batches, *_ = quality_sources()
    final = checkpoints().query("var_id == @MFI and sample_point == 'FINAL'")
    grades = sorted(batches.product_grade.dropna().unique())
    first = batches.started_at.min().normalize()
    last = max(batches.ended_at.max(), final.decided_at.max()).normalize()
    rows = []
    for day in pd.date_range(*interval):
        scoped = relevant_batches(batches, (day, day), final)
        summary = batch_acceptance(scoped, day, final)
        for grade in grades:
            subset = summary[summary.product_grade.eq(grade)]
            if subset.empty:
                status = "no_orders" if first <= day <= last else "unknown"
                reason = "За день нет партий и решений." if status == "no_orders" else "День вне покрытия журнала."
            else:
                status = worst_status(subset.status)
                example = subset[subset.status.eq(status)].iloc[0]
                reason = f"{example.batch_id} · {example.reason}"
            rows.append((day, grade, status, reason))
    return pd.DataFrame(rows, columns=["day", "domain", "status", "reason"])


def quality_domain_statuses(line, interval):
    return {
        day: (status, rows.loc[rows.status.eq(status), "reason"].iloc[0])
        for day, rows in quality_days(line, interval).groupby("day")
        for status in [worst_status(rows.status)]
    }


def norm_for(row):
    _, _, lims, mes = quality_sources()
    if row.var_id == MFI:
        if not row.norm_valid:
            return None, None
        match = lims[lims.spec_version.eq(row.spec_version) & lims.var_id.eq(MFI)]
        return ("LIMS", match.iloc[0]) if len(match) == 1 else (None, None)
    match = mes[mes.product_code.eq(row.product_code) & mes.var_id.eq(row.var_id)
                & mes.effective_from.le(row.sampled_at) & mes.effective_to.ge(row.sampled_at)]
    return ("MES", match.iloc[0]) if len(match) == 1 else (None, None)
