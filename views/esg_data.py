"""Данные и расчёты ESG-слоя: норма — факт — отклонение (трек A, Томскнефтехим)."""
from pathlib import Path

import html
import re

import pandas as pd
import streamlit as st
from packaging.version import Version

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PLANT = "Томскнефтехим"  # единственная площадка с историей январь–сентябрь

# ── Константы перевода (значение · источник) ───────────────────────────────
THRESHOLD = 0.05            # порог правила: факт выше нормы > 5% за месяц (методика недели 13)
# Коэффициент эмиссии не задаётся вручную: считается по данным линии как
# Scope 2 (ECOLOGY) ÷ электроэнергия (CONS_NORM) — см. ef_t_per_kwh()
# Тариф не константа: берётся из индекса как fact_res_cons_amount / fact_res_cons (= 6,0 ₽/кВт·ч)

# Растягивание на всю ширину: новый API для свежих версий Streamlit, старый — для остальных
STRETCH = ({"width": "stretch"} if Version(st.__version__) >= Version("1.50")
           else {"use_container_width": True})

TILE_H = 112  # единая высота плиток
OBJ = "Линия EXT-02"  # объект трека: одна линия, поэтому выбора производства нет
OBJ_NOTE = "Томскнефтехим · цех ПЭТФ · продукты PET-01 и PET-02"
ALL = "Все производства"
BASES = {
    "Бизнес-план": "bp",
    "План на факт. выпуск": "vp",
    "Бенчмарк": "bm",
}
MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
MONTHS_FULL = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август",
               "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
RED, BLUE, GRAY, GREEN = "#e5484d", "#4c78a8", "#8b8f98", "#2f9e6b"

ECO_CODES = {  # метрика → (код, подпись)
    "co2": "P2P-1-10а",
    "water": "P2P-1-10б",
    "eff": "P2P-1-10в",
    "waste": "P2P-1-10г",
    "air": "P2P-1-10д",
}


def month_short(m: str) -> str:
    return MONTHS[int(m[5:7]) - 1]


def month_full(m: str) -> str:
    return f"{MONTHS_FULL[int(m[5:7]) - 1]} {m[:4]}"


def fmt(x, d=1, sign=False) -> str:
    if x is None or pd.isna(x):
        return "—"
    s = f"{x:+,.{d}f}" if sign else f"{x:,.{d}f}"
    return s.replace(",", "\u00a0").replace(".", ",")


# ── Загрузка и очистка ─────────────────────────────────────────────────────
def _last_load(df: pd.DataFrame, key: list) -> pd.DataFrame:
    """Убрать is_deleted и оставить последнюю загрузку по tech_load_ts."""
    if "is_deleted" in df:
        df = df[~df["is_deleted"].astype(str).str.lower().eq("true")]
    return df.sort_values("tech_load_ts").groupby(key, dropna=False).tail(1)


@st.cache_data(show_spinner=False)
def load():
    read = lambda n: pd.read_csv(DATA_DIR / n, sep="|", dtype={"plant_cd": str})
    idx_raw = read("DM_FEP.EN_EFF_ENERGY_CAPACITY_INDEX.csv").query("plant_name == @PLANT")
    nrm_raw = read("DM_FEP.EN_EFF_CONS_NORM.csv").query("plant_name == @PLANT")
    eco_raw = read("PRE_DM_P2P.ECOLOGY_METRICS.csv").query("plant_name == @PLANT")

    n_name_mismatch = int((eco_raw["production_name"] == "EXT-02").sum())
    # В экологии одна линия записана иначе, чем в индексе — иначе join теряет строки
    eco_raw = eco_raw.assign(
        production_name=eco_raw["production_name"].replace({"EXT-02": "Линия EXT-02"}))

    idx = _last_load(idx_raw, ["production_name", "energy_capacity_date"]).rename(
        columns={"energy_capacity_date": "month"})
    nrm = _last_load(nrm_raw, ["production_name", "product_cd", "resource_name", "cons_date"]).rename(
        columns={"cons_date": "month"})
    eco = _last_load(
        eco_raw, ["dash_level", "production_name", "metric_code", "metric_sub_name",
                  "source_co2", "report_date"]).rename(columns={"report_date": "month"})
    eco = eco[(eco["dash_level"] == "Производство") & (eco["metric_sub_name"] == "Месяц")]

    checks = {
        "Удалённые строки": int(idx_raw["is_deleted"].sum() + nrm_raw["is_deleted"].sum()),
        "Дубли загрузок": int(len(idx_raw) - idx_raw["is_deleted"].sum() - len(idx)),
        "Факт без выпуска": int((idx["fact_vol"] <= 0).sum()),
        "Бенчмарк без ист.": int(idx["benchmark_src"].isna().sum()),
        "Имена не сошлись": n_name_mismatch,
    }
    return idx, nrm, eco, checks


def objects() -> list:
    idx = load()[0]
    return sorted(idx["production_name"].unique())


def months() -> list:
    return sorted(load()[0]["month"].unique())


# ── Энергия: норма — факт — отклонение ─────────────────────────────────────
@st.cache_data(show_spinner=False)
def energy(base: str) -> pd.DataFrame:
    """Строка = производство за месяц. База нормы задаётся версией методики."""
    d = load()[0].copy()
    tariff = d["fact_res_cons_amount"] / d["fact_res_cons"]
    d["fact_adj"] = d["fact_res_cons"] / d["benchmark_val"] if base == "bm" else d["fact_res_cons"]
    if base == "bp":
        d["norm_cons"] = d["plan_res_cons"] / d["plan_vol"] * d["fact_vol"]
    else:
        d["norm_cons"] = d["vol_plan_res_cons"]
    d["dev_kwh"] = d["fact_adj"] - d["norm_cons"]
    d["dev_rub"] = d["dev_kwh"] * tariff
    # Строке нельзя верить, если нет выпуска, нет источника бенчмарка или «норма» равна факту до копейки
    d["why"] = ""
    if base == "vp":
        d.loc[d["dev_kwh"].abs() < 1e-6, "why"] = "норма не рассчитана"
    if base == "bm":
        d.loc[d["benchmark_src"].isna(), "why"] = "нет источника бенчмарка"
    d.loc[d["fact_vol"] <= 0, "why"] = "нет выпуска"
    d["trusted"] = d["why"] == ""
    return d


WHY_SHORT = {"норма не рассчитана": "нет нормы", "нет источника бенчмарка": "нет источника"}


def _pick(df: pd.DataFrame, obj: str) -> pd.DataFrame:
    return df if obj == ALL else df[df["production_name"] == obj]


def energy_month(base: str, obj: str) -> pd.DataFrame:
    d = _pick(energy(base), obj)
    g = d[d["trusted"]].groupby("month").agg(
        fact=("fact_adj", "sum"), norm=("norm_cons", "sum"), vol=("fact_vol", "sum"),
        plan_vol=("plan_vol", "sum"), kwh=("dev_kwh", "sum"), rub=("dev_rub", "sum"))
    g = g.reindex(months())
    g["u_fact"] = g["fact"] / g["vol"]
    g["u_norm"] = g["norm"] / g["vol"]
    g["dev"] = g["fact"] / g["norm"] - 1
    g["untrusted"] = d.groupby("month")["trusted"].apply(lambda s: int((~s).sum())).reindex(g.index).fillna(0)
    g["top"] = (d[d["trusted"]].sort_values("dev_kwh", ascending=False)
                .groupby("month").head(1).set_index("month")["production_name"].reindex(g.index))
    g["red1"] = g["dev"] > THRESHOLD
    g["why"] = d.groupby("month")["why"].first().reindex(g.index).fillna("")
    g["vol_all"] = d.groupby("month")["fact_vol"].sum().reindex(g.index)
    g["plan_all"] = d.groupby("month")["plan_vol"].sum().reindex(g.index)
    return g


def energy_by_object(base: str, month: str) -> pd.DataFrame:
    d = energy(base)
    d = d[(d["month"] == month) & d["trusted"]].copy()
    d["dev"] = d["fact_adj"] / d["norm_cons"] - 1
    return d[["production_name", "dev"]].sort_values("dev", ascending=False)


def electricity_month(obj: str) -> pd.DataFrame:
    """Электроэнергия, кВт·ч/т: факт и норма на фактический выпуск (CONS_NORM)."""
    n = load()[1]
    n = _pick(n[(n["resource_name"] == "Электроэнергия") & (n["fact_vol_product"] > 0)], obj)
    g = n.groupby("month").agg(cons=("fact_cons_unified", "sum"), norm=("vol_plan_cons_unified", "sum"),
                               vol=("fact_vol_product", "sum")).reindex(months())
    g["u_fact"] = g["cons"] / g["vol"]
    g["u_norm"] = g["norm"] / g["vol"]
    g["dev"] = g["cons"] / g["norm"] - 1
    return g


def resources_month(base: str, obj: str, month: str) -> pd.DataFrame:
    """Отклонение по ресурсам (электроэнергия, пар, газ, сжатый воздух) за месяц."""
    n = load()[1]
    n = _pick(n[(n["month"] == month) & (n["fact_vol_product"] > 0)], obj)
    g = n.groupby("resource_name").agg(fact=("fact_cons_unified", "sum"), vol_norm=("vol_plan_cons_unified", "sum"),
                                       plan=("plan_cons_unified", "sum"), plan_vol=("plan_vol_product", "sum"),
                                       vol=("fact_vol_product", "sum"))
    g["norm"] = g["plan"] / g["plan_vol"] * g["vol"] if base == "bp" else g["vol_norm"]
    g["kwh"] = g["fact"] - g["norm"]
    g["dev"] = g["fact"] / g["norm"] - 1
    return g.reset_index().sort_values("dev", ascending=False)


def ef_t_per_kwh(obj: str, month: str) -> float:
    """т CO₂/кВт·ч: Scope 2 за период с начала года ÷ электроэнергия за тот же период."""
    n, e = load()[1], load()[2]
    n = _pick(n[(n["resource_name"] == "Электроэнергия") & (n["month"] <= month)], obj)
    e = _pick(e[(e["metric_code"] == ECO_CODES["co2"]) & e["source_co2"].str.contains("Scope 2")
                & (e["month"] <= month)], obj)
    kwh = n["fact_cons"].sum()
    return e["numerator"].sum() * 1000 / kwh if kwh else float("nan")


def last_ok_month(base: str, obj: str) -> str:
    g = energy_month(base, obj)
    ok = g.index[g["dev"].notna()]
    return ok[-1] if len(ok) else months()[-1]


# ── Экология ───────────────────────────────────────────────────────────────
ECO_TOLERANCE = 0.0  # допуск правила «хуже плана»; в презентации — строго хуже plan, без допуска
REGEN = "Регенерация ПЭТФ"  # у этого производства вода — «доля оборотной воды», где больше = лучше


def water_label(obj: str) -> str:
    return "Оборот. вода, тыс. м³" if obj == REGEN else "Вода, тыс. м³"


def eco_month(key: str, obj: str) -> pd.DataFrame:
    e = load()[2]
    e = e[e["metric_code"] == ECO_CODES[key]]
    if key == "water" and obj == ALL:  # строки target_dir = 2 — другая метрика, в сумму не берём
        e = e[e["target_dir"] == 1]
    e = _pick(e, obj)
    higher_better = key == "water" and obj == REGEN
    g = e.groupby("month").agg(fact=("numerator", "sum"), plan=("plan", "sum")).reindex(months())
    g["dev"] = g["fact"] / g["plan"] - 1
    g["red2"] = (g["dev"] < -ECO_TOLERANCE) if higher_better else (g["dev"] > ECO_TOLERANCE)
    g["red2"] = g["red2"].fillna(False)
    g["good_up"] = higher_better
    return g


def co2_cum(obj: str, month: str):
    """CO₂ с начала года по выбранный месяц против плана (лимит года)."""
    g = eco_month("co2", obj)
    g = g.loc[:month]
    return g["fact"].sum(), g["plan"].sum()


def co2_top_source(obj: str, month: str):
    e = load()[2]
    e = _pick(e[(e["metric_code"] == ECO_CODES["co2"]) & (e["month"] == month)], obj)
    g = e.groupby("source_co2").agg(f=("numerator", "sum"), p=("plan", "sum"))
    g = (g["f"] - g["p"]).sort_values(ascending=False)
    return g.index[0].split(" (")[0] if len(g) and g.iloc[0] > 0 else None


def addressee(red1: bool, red2: bool, untrusted: int = 0, single: bool = False, has_data: bool = True) -> str:
    if not has_data or (single and untrusted):
        return "Аналитик"
    if red1 and red2:
        return "Главный энергетик"
    if red1:
        return "Энергетик"
    if red2:
        return "Эколог"
    return "—"


# ── Общие фильтры (выбор сохраняется при смене страницы) ───────────────────
def pick(page: str, key: str, label: str, options: list, default, fmt_func=str):
    store = f"esg_{key}"
    if st.session_state.get(store) not in options:
        st.session_state[store] = default
    wkey = f"w_{key}_{page}"

    def _save():
        st.session_state[store] = st.session_state[wkey]

    return st.selectbox(label, options, index=options.index(st.session_state[store]), key=wkey,
                        on_change=_save, format_func=fmt_func, label_visibility="collapsed",
                        help=label)


CSS = """
<style>
[data-testid="stMainBlockContainer"] { padding-bottom: 1rem; }
[data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"] { gap: .55rem; }
[data-testid="stCaptionContainer"] { margin-top: -.4rem; }

/* плитка метрики */
.tl { position: relative; box-sizing: border-box; height: %(h)spx; margin-bottom: 1rem; padding: 10px 14px;
      border: 1px solid rgba(128,128,128,.35); border-radius: 8px; line-height: 1.2;
      display: flex; flex-direction: column; justify-content: space-between; }
.tl:hover { z-index: 1000; border-color: rgba(128,128,128,.75); }
.tl-h { font-size: 12px; color: gray; min-height: 29px; overflow: hidden;
        display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.tl-v { font-size: 25px; line-height: 1.1; }
.tl-v.sm { font-size: 17px; }
.tl-d { display: inline-block; align-self: flex-start; padding: 1px 8px; border-radius: 10px; font-size: 11.5px; }
.tl-d.empty { visibility: hidden; }

/* всплывающая подсказка: внутри карточки, не обрезается контейнерами, открывается вниз */
.tl .tp { display: none; position: absolute; top: calc(100%% + 6px); width: 290px; box-sizing: border-box;
          padding: 10px 12px; border-radius: 8px; background: #1f2230; color: #e8e9ee; font-size: 12px;
          line-height: 1.4; font-weight: 400; text-align: left; box-shadow: 0 8px 24px rgba(0,0,0,.35);
          pointer-events: none; }
.tl:hover .tp { display: block; }
.tl .tp.l { left: 0; } .tl .tp.r { right: 0; }
.tp b { display: block; font-size: 13px; margin-bottom: 3px; color: #fff; }
.tp .tc { margin-top: 6px; padding-left: 8px; border-left: 2px solid #5b8def; color: #b9c6ee; font-size: 11.5px; }
.tp .tn { margin-top: 6px; padding-top: 6px; border-top: 1px solid rgba(255,255,255,.15); color: #ffd98a; }
</style>
""" % {"h": TILE_H}


def grid6():
    """6 равных колонок = 3 колонки по 2: края совпадают с фильтрами и графиками (3 равные части)."""
    out = []
    for c in st.columns(3):
        out += list(c.columns(2))
    return out


def tip(title: str, what: str, calc: str = "", now: str = "") -> str:
    """Текст подсказки: что за метрика · как считается · текущие значения."""
    e = html.escape
    return (f"<b>{e(title)}</b>{e(what)}"
            + (f"<div class='tc'>{e(calc)}</div>" if calc else "")
            + (f"<div class='tn'>{e(now)}</div>" if now else ""))


def tile(col, label, value, delta=None, bad=False, delta_kind="neutral", help="", size=None):
    """Плитка метрики. col — индекс 0..5 в сетке (решает, куда раскрывать подсказку);
    bad — число красное; delta_kind: bad | good | neutral; help — HTML из tip()."""
    for tail in (", тыс. т", ", тыс. м³", ", ₽ млн", ", т"):  # единицы не отрываем от подписи
        if label.endswith(tail):
            label = label[: -len(tail)] + tail.replace(" ", "\u00a0")
    vc = RED if bad else "inherit"
    dc = {"bad": (RED, "rgba(229,72,77,.14)"), "good": (GREEN, "rgba(47,158,107,.14)"),
          "neutral": ("gray", "rgba(128,128,128,.16)")}[delta_kind]
    d = (f"<div class='tl-d' style='color:{dc[0]};background:{dc[1]}'>{delta}</div>" if delta
         else "<div class='tl-d empty'>.</div>")
    tp = f"<div class='tp {'l' if col < 3 else 'r'}'>{help}</div>" if help else ""
    st.markdown(
        f"<div class='tl'><div class='tl-h'>{label}</div>"
        f"<div class='tl-v{' sm' if size else ''}' style='color:{vc};font-weight:{600 if bad else 400}'>{value}</div>"
        f"{d}{tp}</div>", unsafe_allow_html=True)
