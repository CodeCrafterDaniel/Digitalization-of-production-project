import altair as alt
import pandas as pd
import streamlit as st

from views import esg_data as D
from views import esg_table

OBJ = D.OBJ

ECO = {  # ключ → (подпись, что это, код метрики)
    "co2": ("CO₂, тыс. т", "Выбросы парниковых газов линии: Scope 1 (прямые, технология, факел) "
                           "и Scope 2 (от закупаемой электроэнергии).", "P2P-1-10а"),
    "water": ("Вода, тыс. м³", "Водопотребление линии за месяц.", "P2P-1-10б"),
    "eff": ("Стоки, т", "Загрязняющие вещества в сточных водах.", "P2P-1-10в"),
    "waste": ("Отходы, т", "Образование отходов за месяц.", "P2P-1-10г"),
    "air": ("Выбросы в атмосферу, т", "Выбросы загрязняющих веществ в атмосферу (это не парниковые газы).", "P2P-1-10д"),
}
BASE_CALC = {
    "vp": "норма = vol_plan_res_cons ÷ fact_vol (сколько ушло бы на фактический выпуск)",
    "bp": "норма = plan_res_cons ÷ plan_vol (цель периода)",
    "bm": "факт делится на benchmark_val (регламент линии) и сравнивается с планом на факт. выпуск",
}


@st.dialog("Витрина «норма — факт — отклонение»", width="large")
def _showcase(base_name):
    esg_table.body(base_name)


def _trend(df, fact, norm, red, title, unit):
    """Факт и норма по месяцам; красные точки — месяцы, нарушившие правило."""
    d = df.reset_index().rename(columns={"index": "month"})
    d["m"] = d["month"].map(D.month_short)
    d["fact_"], d["norm_"], d["red"] = d[fact], d[norm], d[red].fillna(False)
    d["dev_"] = (d["fact_"] / d["norm_"] - 1) * 100
    order = list(d["m"])
    x = alt.X("m:N", sort=order, title=None, axis=alt.Axis(labelAngle=0))
    y = alt.Y("fact_:Q", scale=alt.Scale(zero=False), title=None)
    tip = [alt.Tooltip("m:N", title="Месяц"),
           alt.Tooltip("fact_:Q", title=f"Факт, {unit}", format=",.1f"),
           alt.Tooltip("norm_:Q", title="Норма", format=",.1f"),
           alt.Tooltip("dev_:Q", title="Откл., %", format="+.1f")]
    base = alt.Chart(d).encode(x=x)
    norm_l = base.mark_line(strokeDash=[5, 4], color=D.GRAY).encode(y=alt.Y("norm_:Q", title=None))
    fact_l = base.mark_line(color=D.BLUE).encode(y=y)
    pts = base.mark_point(filled=True, size=80, opacity=1).encode(
        y=y, tooltip=tip, color=alt.condition("datum.red", alt.value(D.RED), alt.value(D.BLUE)))
    return (norm_l + fact_l + pts).properties(height=275, title=title)


def _resources(base, month):
    d = D.resources_month(base, OBJ, month)
    d["dev_pct"] = d["dev"] * 100
    d["red"] = d["dev"] > D.THRESHOLD
    order = list(d["resource_name"])
    bars = alt.Chart(d).mark_bar(cornerRadiusEnd=3, size=30).encode(
        y=alt.Y("resource_name:N", sort=order, title=None, axis=alt.Axis(labelLimit=140, labelFontSize=11)),
        x=alt.X("dev_pct:Q", title=None),
        color=alt.condition("datum.red", alt.value(D.RED), alt.value(D.BLUE)),
        tooltip=[alt.Tooltip("resource_name:N", title="Ресурс"),
                 alt.Tooltip("dev_pct:Q", title="Откл., %", format="+.1f"),
                 alt.Tooltip("kwh:Q", title="Перерасход, кВт·ч", format=",.0f")])
    text = alt.Chart(d).mark_text(align="left", dx=4, fontSize=11).encode(
        y=alt.Y("resource_name:N", sort=order), x="dev_pct:Q", text=alt.Text("dev_pct:Q", format="+.1f"))
    rule = alt.Chart(pd.DataFrame({"x": [D.THRESHOLD * 100]})).mark_rule(
        color=D.RED, strokeDash=[4, 3]).encode(x="x:Q")
    return (bars + text + rule).properties(height=275, title="Откл. по ресурсам, %")


def _kind(dev, bad):
    return "bad" if bad else ("good" if pd.notna(dev) and dev < 0 else "neutral")


def render():
    st.markdown(
        D.CSS + f'<h1 style="margin-top: -76px; margin-bottom: 0">ESG · Экологические показатели</h1>'
                f'<div style="color:gray;font-size:14px;margin:-6px 0 14px">{D.OBJ_NOTE}</div>',
        unsafe_allow_html=True)

    ms = D.months()
    f = st.columns(3)
    with f[1]:
        base_name = D.pick("esg", "base", "База нормы", list(D.BASES), "Бизнес-план")
    base = D.BASES[base_name]
    with f[0]:
        month = D.pick("esg", "month", "Месяц", ms, D.last_ok_month(base, OBJ), D.month_full)
    with f[2]:
        if st.button("Витрина по месяцам", icon=":material/table_chart:", **D.STRETCH):
            _showcase(base_name)

    en = D.energy_month(base, OBJ)
    el = D.electricity_month(OBJ)
    co2 = D.eco_month("co2", OBJ)
    en["red2"] = co2["red2"]
    r, e, c = en.loc[month], el.loc[month], co2.loc[month]
    has = pd.notna(r["dev"])
    why = r["why"] or "нет данных"
    why_s = D.WHY_SHORT.get(why, why)
    pct = lambda x, tail: f"{D.fmt(x * 100, 1, True)}% {tail}"
    ef = D.ef_t_per_kwh(OBJ, month)
    ef_txt = f"{D.fmt(ef * 1000, 2)} т/МВт·ч"
    thr = f"{int(D.THRESHOLD * 100)}%"
    red_txt = lambda b: "красный" if b else "в норме"
    ok_e = pd.notna(e["dev"])

    # ── Энергия ───────────────────────────────────────────────────────────
    g = D.grid6()
    zero = not r["vol_all"] > 0
    vol_dev = r["vol_all"] / r["plan_all"] - 1 if r["plan_all"] else None
    with g[0]:
        D.tile(0, "Выпуск, т", D.fmt(r["vol_all"]),
               why_s if zero else pct(vol_dev, "к плану"), bad=zero, delta_kind="bad" if zero else "neutral",
               help=D.tip("Выпуск", "Сколько продукции линия выпустила за месяц (PET-01 + PET-02).",
                          "fact_vol — факт, plan_vol — план (индекс энергоёмкости)",
                          f"Факт {D.fmt(r['vol_all'])} т · план {D.fmt(r['plan_all'])} т"))
    with g[1]:
        D.tile(1, "Удельный расход, кВт·ч/т", D.fmt(r["u_fact"]) if has else "—",
               pct(r["dev"], "к норме") if has else why_s, bad=bool(r["red1"]),
               delta_kind="bad" if (r["red1"] or not has) else _kind(r["dev"], False),
               help=D.tip("Удельный расход",
                          "Энергия всех ресурсов (электроэнергия, пар, газ, сжатый воздух) на 1 т продукции, "
                          "в кВт·ч-эквиваленте. Не зависит от того, много или мало выпустили.",
                          f"факт = fact_res_cons ÷ fact_vol; {BASE_CALC[base]}",
                          (f"Факт {D.fmt(r['u_fact'])}, норма {D.fmt(r['u_norm'])} кВт·ч/т → "
                           f"{pct(r['dev'], '').strip()}. Красный при превышении более {thr}: {red_txt(r['red1'])}")
                          if has else f"Не считается: {why}"))
    with g[2]:
        D.tile(2, "Электроэнергия, кВт·ч/т", D.fmt(e["u_fact"]) if ok_e else "—",
               pct(e["dev"], "к норме") if ok_e else "нет выпуска",
               bad=bool(ok_e and e["dev"] > D.THRESHOLD),
               delta_kind="bad" if (not ok_e or e["dev"] > D.THRESHOLD) else _kind(e["dev"], False),
               help=D.tip("Электроэнергия на тонну",
                          "Только электричество, без пара, газа и воздуха. Самая крупная часть расхода линии.",
                          "факт = fact_cons_unified ÷ fact_vol_product; норма = vol_plan_cons_unified "
                          "÷ fact_vol_product (план на фактический выпуск, таблица CONS_NORM)",
                          (f"Факт {D.fmt(e['u_fact'])}, норма {D.fmt(e['u_norm'])} кВт·ч/т → {pct(e['dev'], '').strip()}. "
                           f"Красный при превышении более {thr}") if ok_e else "Нет выпуска"))
    with g[3]:
        D.tile(3, "Отклонение, ₽ млн", D.fmt(r["rub"] / 1e6, 2, True) if has else "—",
               None if has else why_s, bad=bool(r["red1"]), delta_kind="bad",
               help=D.tip("Отклонение в рублях",
                          "Во сколько рублей обошёлся перерасход энергии против нормы (плюс) или экономия (минус).",
                          "(факт − норма), кВт·ч × тариф; тариф = fact_res_cons_amount ÷ fact_res_cons "
                          "= 6,0 ₽/кВт·ч, уже внутри сумм индекса",
                          f"{D.fmt(r['kwh'], 1, True)} кВт·ч × 6,0 ₽ = {D.fmt(r['rub'], 1, True)} ₽"
                          if has else f"Не считается: {why}"))
    with g[4]:
        D.tile(4, "Перерасход в CO₂, т", D.fmt(max(r["kwh"], 0) * ef, 1) if has else "—",
               None if has else why_s, bad=bool(r["red1"]), delta_kind="bad",
               help=D.tip("Перерасход в тоннах CO₂",
                          "Сколько CO₂ добавил перерасход энергии. Экономия не засчитывается (0).",
                          f"перерасход, кВт·ч × коэффициент эмиссии. Коэффициент {ef_txt} = выбросы Scope 2 ÷ "
                          f"электроэнергия линии с января по {D.month_short(month)} (данные ECOLOGY и CONS_NORM)",
                          f"{D.fmt(max(r['kwh'], 0), 1)} кВт·ч × {ef_txt} = {D.fmt(max(r['kwh'], 0) * ef, 1)} т"
                          if has else f"Не считается: {why}"))
    with g[5]:
        who = D.addressee(bool(r["red1"]), bool(c["red2"]), 0, True, has)
        D.tile(5, "Адресат действия", who, None, bad=who != "—", size=1,
               help=D.tip("Адресат действия", "Кто должен отреагировать на красный месяц.",
                          f"удельный расход выше нормы более чем на {thr} → энергетик · CO₂ хуже плана → эколог · "
                          "оба → главный энергетик · нет выпуска или нормы → аналитик",
                          f"Удельный расход: {red_txt(r['red1']) if has else why} · CO₂: {red_txt(c['red2'])}"))

    # ── Экология ──────────────────────────────────────────────────────────
    cf, cp = D.co2_cum(OBJ, month)
    m1 = D.month_short(month)
    g = D.grid6()
    for i, key in enumerate(["co2", None, "water", "eff", "waste", "air"]):
        with g[i]:
            if key is None:
                D.tile(i, "CO₂ с начала года, тыс. т", D.fmt(cf, 2), pct(cf / cp - 1, "к плану"), bad=cf > cp,
                       delta_kind=_kind(cf / cp - 1, cf > cp),
                       help=D.tip("CO₂ с начала года", "Накопленные выбросы CO₂ против накопленного плана — "
                                  "так проверяется лимит года.",
                                  f"сумма факта за январь–{m1} ÷ сумма plan за те же месяцы (ECOLOGY, P2P-1-10а)",
                                  f"Факт {D.fmt(cf, 2)} тыс. т · план {D.fmt(cp, 2)} тыс. т"))
                continue
            label, what, code = ECO[key]
            m = D.eco_month(key, OBJ).loc[month]
            dec = 2 if key == "co2" else 0
            D.tile(i, label, D.fmt(m["fact"], 3 if key == "co2" else 1),
                   pct(m["dev"], "к плану"), bad=bool(m["red2"]),
                   delta_kind="bad" if m["red2"] else ("good" if m["dev"] < 0 else "neutral"),
                   help=D.tip(label.split(",")[0], what,
                              f"ECOLOGY, {code}: факт против plan. Красный — факт выше плана (меньше — лучше)",
                              f"Факт {D.fmt(m['fact'], 3 if key == 'co2' else 2)} · план {D.fmt(m['plan'], 3 if key == 'co2' else 2)} → {pct(m['dev'], '').strip()}"))

    # ── Графики ───────────────────────────────────────────────────────────
    gc = st.columns(3)
    with gc[0]:
        st.altair_chart(_trend(en, "u_fact", "u_norm", "red1", "Удельный расход, кВт·ч/т", "кВт·ч/т"),
                        **D.STRETCH)
    with gc[1]:
        st.altair_chart(_trend(co2, "fact", "plan", "red2", "CO₂, тыс. т", "тыс. т"), **D.STRETCH)
    with gc[2]:
        st.altair_chart(_resources(base, month), **D.STRETCH)
