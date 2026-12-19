import pandas as pd
import streamlit as st

from views import esg_data as D

RED_BG = "background-color: rgba(229,72,77,.18); color: #e5484d; font-weight: 600"
OBJ = D.OBJ


def _reason(m, r, base):
    parts = []
    if pd.isna(r["dev"]):
        parts.append(r["why"] or "нет данных")
    if pd.notna(r["vol_all"]) and r["plan_all"] and r["vol_all"] / r["plan_all"] < 0.85:
        parts.append(f"недовыпуск {D.fmt((1 - r['vol_all'] / r['plan_all']) * 100)}%")
    if r["red1"]:
        res = D.resources_month(base, OBJ, m)
        if len(res):
            top = res.sort_values("kwh", ascending=False).iloc[0]
            parts.append(f"▲ {top['resource_name']} {D.fmt(top['dev'] * 100, 1, True)}%")
    return parts


def body(base_name):
    """Витрина по месяцам (открывается из диалога на странице ESG)."""
    base = D.BASES[base_name]
    en = D.energy_month(base, OBJ)
    co2 = D.eco_month("co2", OBJ)
    en["red2"] = co2["red2"]
    bases = {n: D.energy_month(b, OBJ)["dev"] * 100 for n, b in D.BASES.items()}

    rows = []
    for m, r in en.iterrows():
        has = pd.notna(r["dev"])
        parts = _reason(m, r, base)
        if co2.loc[m, "red2"]:
            src = D.co2_top_source(OBJ, m)
            if src:
                parts.append(f"CO₂ ▲ {src}")
        row = {"Месяц · выпуск": f"{D.month_short(m)} · {D.fmt(r['vol_all'])} т",
               "Факт / норма": f"{D.fmt(r['u_fact'])} / {D.fmt(r['u_norm'])}" if has else "—"}
        for n, dev in bases.items():
            row[n] = float(dev[m])
        row.update({
            "₽ млн": r["rub"] / 1e6 if has else float("nan"),
            "CO₂ факт / план": f"{D.fmt(co2.loc[m, 'fact'], 3)} / {D.fmt(co2.loc[m, 'plan'], 3)}",
            "Адресат": D.addressee(bool(r["red1"]), bool(co2.loc[m, "red2"]), 0, True, has),
            "Причина-кандидат": "; ".join(parts) or "—",
            "_r1": bool(r["red1"]), "_r2": bool(co2.loc[m, "red2"])})
        rows.append(row)
    t = pd.DataFrame(rows)
    r1, r2 = t.pop("_r1"), t.pop("_r2")
    base_cols = list(D.BASES)
    red_base = {c: t[c] > D.THRESHOLD * 100 for c in base_cols}  # маски до перевода чисел в текст
    for c in base_cols:  # NaN в числовой колонке Streamlit рисует как None, поэтому колонки — текстом
        t[c] = [("—" if pd.isna(v) else f"{v:+.1f}") for v in t[c]]
    t["₽ млн"] = [("—" if pd.isna(v) else f"{v:+.2f}") for v in t["₽ млн"]]

    def style(df):
        s = pd.DataFrame("", index=df.index, columns=df.columns)
        for c in base_cols:
            s.loc[red_base[c], c] = RED_BG
        s.loc[r2, "CO₂ факт / план"] = RED_BG
        s.loc[r1, ["Факт / норма", "₽ млн"]] = "color: #e5484d; font-weight: 600"
        s.loc[df["Адресат"] != "—", "Адресат"] = "font-weight: 600"
        return s

    short = {"План на факт. выпуск": "% план-факт", "Бизнес-план": "% бизнес-пл.", "Бенчмарк": "% бенчмарк"}
    cfg = {c: st.column_config.Column(short[c], width=92) for c in base_cols}
    cfg.update({"Месяц · выпуск": st.column_config.Column(width=118),
                "Факт / норма": st.column_config.Column(width=92),
                "₽ млн": st.column_config.Column("₽ млн", width=62),
                "CO₂ факт / план": st.column_config.Column(width=128),
                "Адресат": st.column_config.Column(width=135),
                "Причина-кандидат": st.column_config.Column(width="large")})
    st.dataframe(
        t.style.apply(style, axis=None),
        hide_index=True, column_config=cfg, height=500, **D.STRETCH)

    # chk = D.load()[3]
    # cols = st.columns(6)
    # items = [("Строк в витрине", int((D.load()[0]["production_name"] == OBJ).sum()), False)]
    # items += [(k, v, False) for k, v in chk.items()]
    # names = {"Строк в витрине": "Строк по линии", "Удалённые строки": "Удалённые (площадка)",
    #          "Дубли загрузок": "Дубли (площадка)", "Факт без выпуска": "Без выпуска (площадка)",
    #          "Бенчмарк без ист.": "Без источника (площадка)", "Имена не сошлись": "Имя линии (экология)"}
    # for col, (k, v, _) in zip(cols, items):
    #     with col:
    #         st.markdown(
    #             f"<div style='border:1px solid rgba(128,128,128,.35);border-radius:8px;padding:8px 12px;height:78px;margin-bottom:14px;"
    #             f"box-sizing:border-box;line-height:1.2'><div style='font-size:12px;color:gray;min-height:29px'>"
    #             f"{names[k]}</div><div style='font-size:22px'>{v}</div></div>", unsafe_allow_html=True)

    st.caption(f"Красный — выше нормы >{int(D.THRESHOLD * 100)}%")
