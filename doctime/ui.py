"""Design system du dashboard : couleurs, typographie, thème des graphiques et composants HTML.

Tout ce qui touche à l'apparence est ici ; app.py ne contient que la logique d'écran.
"""
from html import escape

import altair as alt
import pandas as pd

# ---------------------------------------------------------------- palette
INK = "#17132B"
MUTED = "#6B6680"
SUBTLE = "#9A95AB"
LINE = "#E9E6F0"
BG = "#FBFAFD"
SURFACE = "#FFFFFF"
PRIMARY = "#6D28D9"
PRIMARY_SOFT = "#F3EDFF"
POSITIVE = "#0E9F6E"
NEGATIVE = "#D92D4B"
WARNING = "#C27803"
BEFORE = "#CFC9DE"

# Une couleur fixe par client, identique dans tous les graphiques.
CLIENT_COLORS = {
    "Bright Meridian": "#6D28D9",
    "Dune Ceramics": "#E08A2E",
    "Nimbus Bedding": "#1A9E9E",
    "Interne": "#A9A4BA",
    "Non attribué": "#D6D2E0",
}
FALLBACK = ["#3F6FD8", "#C2417A", "#5E9E3A", "#8B5CF6", "#B7791F"]


def client_scale(clients) -> alt.Scale:
    domain = sorted(set(clients), key=lambda c: (c in ("Interne", "Non attribué"), c))
    extra = iter(FALLBACK * 5)
    return alt.Scale(domain=domain, range=[CLIENT_COLORS.get(c) or next(extra) for c in domain])


def client_color(client: str) -> str:
    return CLIENT_COLORS.get(client, FALLBACK[hash(client) % len(FALLBACK)])


# ---------------------------------------------------------------- formats (français)
def num(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}".replace(",", "\u202f").replace(".", ",")


def eur(x: float) -> str:
    return f"{num(x, 0)}\u00a0€"


def signed_eur(x: float) -> str:
    return ("+" if x > 0 else "−" if x < 0 else "") + eur(abs(x))


def hours(x: float) -> str:
    return f"{num(x, 1)}\u00a0h"


def pct(x, signed: bool = False) -> str:
    if x is None or pd.isna(x):
        return "—"
    s = f"{abs(x) * 100:.0f}\u00a0%"
    if signed:
        return ("+" if x > 0 else "−" if x < 0 else "") + s
    return ("−" if x < 0 else "") + s


# ---------------------------------------------------------------- thème des graphiques
@alt.theme.register("dtt", enable=True)
def _theme():
    font = "Inter, system-ui, sans-serif"
    axis = {"labelColor": MUTED, "labelFont": font, "labelFontSize": 12, "titleColor": MUTED, "titleFont": font,
            "titleFontSize": 12, "titleFontWeight": 500, "domain": False, "ticks": False, "gridColor": LINE, "labelPadding": 8}
    return alt.theme.ThemeConfig(config={
        "background": "transparent",
        "font": font,
        "view": {"stroke": None},
        "axis": axis,
        "axisX": {"grid": False},
        "axisY": {"gridDash": [2, 3]},
        "axisBand": {"grid": False},
        "legend": {"labelColor": MUTED, "labelFont": font, "labelFontSize": 12, "titleColor": MUTED, "titleFontSize": 12,
                   "titleFontWeight": 500, "orient": "top", "symbolType": "circle", "symbolSize": 90, "columnPadding": 18},
        "bar": {"cornerRadiusEnd": 4},
        "arc": {"stroke": SURFACE, "strokeWidth": 2},
        "text": {"font": font, "color": INK},
        "range": {"category": list(CLIENT_COLORS.values()) + FALLBACK},
    })


# ---------------------------------------------------------------- feuille de style
CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:opsz,wght@14..32,400..700&display=swap');
:root {{ --ink:{INK}; --muted:{MUTED}; --subtle:{SUBTLE}; --line:{LINE}; --bg:{BG}; --surface:{SURFACE};
        --primary:{PRIMARY}; --primary-soft:{PRIMARY_SOFT}; --pos:{POSITIVE}; --neg:{NEGATIVE}; --warn:{WARNING}; }}
html, body, .stMarkdown, .stMarkdown p, button p, input, textarea, label p {{ font-family: Inter, system-ui, sans-serif; }}
.stApp {{ background: var(--bg); color: var(--ink); }}
header[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stToolbar"], [data-testid="stDecoration"], .stDeployButton {{ display: none; }}
.block-container {{ padding-top: 1.6rem; padding-bottom: 4rem; max-width: 1320px; }}
h1, h2, h3 {{ letter-spacing: -0.02em; color: var(--ink); }}

/* Barre latérale */
section[data-testid="stSidebar"] {{ background: var(--surface); border-right: 1px solid var(--line); }}
section[data-testid="stSidebar"] .block-container, section[data-testid="stSidebar"] > div {{ padding-top: 1rem; }}
.side-label {{ font-size: 11px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--subtle);
              margin: 18px 0 6px; }}
.side-foot {{ font-size: 12px; color: var(--muted); line-height: 1.55; border-top: 1px solid var(--line); padding-top: 14px; margin-top: 8px; }}
.side-foot b {{ color: var(--ink); font-weight: 600; }}

/* En-tête */
.topbar {{ display:flex; align-items:center; justify-content:space-between; gap:16px; margin-bottom: 26px; flex-wrap: wrap; }}
.brand {{ display:flex; align-items:center; gap:12px; }}
.brand-mark {{ width:34px; height:34px; border-radius:9px; background: var(--primary); position:relative; flex:none;
              box-shadow: 0 1px 2px rgba(109,40,217,.25), inset 0 -2px 0 rgba(0,0,0,.12); }}
.brand-mark::before {{ content:""; position:absolute; inset:8px; border-radius:50%; border:2px solid #fff; }}
.brand-mark::after {{ content:""; position:absolute; left:16px; top:11px; width:2px; height:7px; background:#fff; border-radius:2px;
                     box-shadow: 3px 5px 0 -0px transparent; }}
.brand-name {{ font-weight: 650; font-size: 16px; line-height: 1.1; }}
.brand-sub {{ font-size: 12.5px; color: var(--muted); }}
.pills {{ display:flex; gap:8px; flex-wrap: wrap; }}
.pill {{ display:inline-flex; align-items:center; gap:7px; font-size:12.5px; font-weight:500; color: var(--muted);
        background: var(--surface); border:1px solid var(--line); border-radius: 999px; padding: 5px 11px; white-space: nowrap; }}
.pill .dot {{ width:7px; height:7px; border-radius:50%; background: var(--pos); }}
.pill.warn {{ color: var(--warn); border-color: #F3DDB0; background: #FFF9EC; }}
.pill.warn .dot {{ background: var(--warn); }}
.hero h1 {{ font-size: 30px; font-weight: 700; margin: 0 0 6px; padding: 0; line-height: 1.15; }}
.hero p {{ font-size: 15px; color: var(--muted); margin: 0 0 22px; max-width: 760px; }}

/* Cartes indicateurs */
.kpis {{ display:grid; grid-template-columns: repeat(var(--n, 5), minmax(0, 1fr)); gap: 12px; margin: 4px 0 8px; }}
.kpi {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px 15px;
       box-shadow: 0 1px 2px rgba(23,19,43,.04); min-width: 0; }}
.kpi .label {{ font-size: 12.5px; color: var(--muted); font-weight: 500; display:flex; align-items:center; gap:6px; }}
.kpi .value {{ font-size: 26px; font-weight: 680; letter-spacing: -0.02em; margin-top: 6px; font-variant-numeric: tabular-nums;
              white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.kpi .foot {{ font-size: 12.5px; color: var(--muted); margin-top: 3px; }}
.kpi.pos .value {{ color: var(--pos); }} .kpi.neg .value {{ color: var(--neg); }}
.kpi.accent {{ background: var(--primary); border-color: var(--primary); }}
.kpi.accent .label, .kpi.accent .foot {{ color: rgba(255,255,255,.78); }} .kpi.accent .value {{ color: #fff; }}
.tag {{ display:inline-block; white-space: nowrap; flex: none; font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 999px; }}
.tag.pos {{ color: var(--pos); background: #E7F6F0; }} .tag.neg {{ color: var(--neg); background: #FCEAED; }}
.tag.neu {{ color: var(--muted); background: #F1EFF5; }}
.tag.warn {{ color: var(--warn); background: #FDF3DF; }} .tag.pri {{ color: var(--primary); background: var(--primary-soft); }}

/* Titres de section */
.section {{ margin: 8px 0 14px; }}
.section h2 {{ font-size: 19px; font-weight: 650; margin: 0 0 4px; padding: 0; }}
.section p {{ font-size: 14px; color: var(--muted); margin: 0; max-width: 820px; }}
.card-title {{ font-size: 14px; font-weight: 600; color: var(--ink); margin: 2px 0 2px; }}
.card-sub {{ font-size: 12.5px; color: var(--muted); margin: 0 0 6px; }}

/* Constats */
.insight {{ display:flex; gap: 14px; background: var(--surface); border:1px solid var(--line); border-radius: 14px;
           padding: 14px 16px; margin-bottom: 10px; }}
.insight .bar {{ width: 4px; border-radius: 4px; flex: none; background: var(--subtle); }}
.insight.neg .bar {{ background: var(--neg); }} .insight.pos .bar {{ background: var(--pos); }}
.insight.warn .bar {{ background: var(--warn); }} .insight.pri .bar {{ background: var(--primary); }}
.insight .kicker {{ font-size: 11px; font-weight: 650; letter-spacing: .07em; text-transform: uppercase; color: var(--subtle); }}
.insight.neg .kicker {{ color: var(--neg); }} .insight.pos .kicker {{ color: var(--pos); }} .insight.warn .kicker {{ color: var(--warn); }}
.insight.pri .kicker {{ color: var(--primary); }}
.insight .title {{ font-size: 15px; font-weight: 640; margin: 3px 0 2px; }}
.insight .text {{ font-size: 13.5px; color: var(--muted); line-height: 1.5; }}

/* Cartes clients et personnes */
.grid {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 12px; margin-bottom: 18px; }}
.entity {{ background: var(--surface); border:1px solid var(--line); border-radius: 14px; padding: 16px 18px; }}
.entity .head {{ display:flex; align-items:center; justify-content: space-between; gap: 8px; }}
.entity .name {{ display:flex; align-items:center; gap: 8px; font-weight: 620; font-size: 14.5px; min-width: 0; }}
.entity .name span:last-child {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.swatch {{ width: 10px; height: 10px; border-radius: 3px; flex: none; }}
.entity .big {{ font-size: 24px; font-weight: 680; letter-spacing: -0.02em; margin: 10px 0 0; font-variant-numeric: tabular-nums; }}
.entity .big.pos {{ color: var(--pos); }} .entity .big.neg {{ color: var(--neg); }}
.entity .cap {{ font-size: 12.5px; color: var(--muted); }}
.meter {{ height: 6px; background: #F1EFF5; border-radius: 6px; overflow: hidden; margin: 14px 0 8px; }}
.meter > div {{ height: 100%; border-radius: 6px; }}
.meter.stack {{ display:flex; }}
.meter.stack > div {{ border-radius: 0; }}
.meter .proj {{ background: repeating-linear-gradient(135deg, var(--c) 0 4px, transparent 4px 8px); opacity: .45; }}
.legend {{ display:flex; gap: 16px; font-size: 12.5px; color: var(--muted); margin: -4px 0 14px; flex-wrap: wrap; }}
.legend i {{ display:inline-block; width: 18px; height: 8px; border-radius: 3px; margin-right: 6px; vertical-align: middle; }}
.rows {{ display:grid; grid-template-columns: 1fr auto; row-gap: 4px; font-size: 12.5px; color: var(--muted); }}
.rows b {{ color: var(--ink); font-weight: 600; font-variant-numeric: tabular-nums; text-align: right; }}

/* Résultat de scénario */
.flow {{ display:grid; grid-template-columns: 1fr auto 1fr; align-items:center; gap: 12px; }}
.flow .arrow {{ color: var(--subtle); font-size: 20px; }}
.callout {{ background: var(--primary-soft); border: 1px solid #E2D6FB; border-radius: 14px; padding: 16px 18px; margin-top: 12px; }}
.callout .big {{ font-size: 28px; font-weight: 700; color: var(--primary); letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }}
.callout .cap {{ font-size: 13px; color: var(--muted); }}
.note {{ font-size: 12.5px; color: var(--muted); margin-top: 6px; }}
.note.warn {{ color: var(--warn); }}

/* Étiquettes de sélection multiple, plus discrètes */
[data-baseweb="tag"] {{ background: var(--primary-soft) !important; color: var(--primary) !important; border-radius: 8px !important; }}
[data-baseweb="tag"] span {{ color: var(--primary) !important; }}
[data-baseweb="tag"] svg {{ fill: var(--primary) !important; }}

/* Onglets */
.stTabs [data-baseweb="tab-list"] {{ gap: 2px; border-bottom: 1px solid var(--line); margin-bottom: 18px; }}
.stTabs [data-baseweb="tab"] {{ height: 42px; padding: 0 14px; font-weight: 550; color: var(--muted); background: transparent; }}
.stTabs [data-baseweb="tab"] p {{ font-size: 14px; }}
.stTabs [aria-selected="true"] {{ color: var(--primary); }}
.stTabs [data-baseweb="tab-highlight"] {{ background: var(--primary); height: 2px; }}
.stTabs [data-baseweb="tab-border"] {{ display: none; }}

/* Conteneurs à bordure, tableaux, expanders */
[data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 14px; }}
div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{ background: var(--surface); }}
[data-testid="stDataFrame"] {{ border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }}
[data-testid="stExpander"] details {{ border: 1px solid var(--line); border-radius: 12px; background: var(--surface); }}
.stDownloadButton button, .stButton button {{ border-radius: 10px; font-weight: 550; }}
@media (max-width: 1100px) {{ .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
</style>
"""


# ---------------------------------------------------------------- composants
def topbar(workspace: str, pills: list[tuple[str, str]]) -> str:
    p = "".join(f'<span class="pill {escape(kind)}"><span class="dot"></span>{escape(text)}</span>' for kind, text in pills)
    return (f'<div class="topbar"><div class="brand"><div class="brand-mark"></div><div>'
            f'<div class="brand-name">Doc Time Tracker</div><div class="brand-sub">{escape(workspace)}</div></div></div>'
            f'<div class="pills">{p}</div></div>')


def hero(title: str, lead: str) -> str:
    return f'<div class="hero"><h1>{escape(title)}</h1><p>{escape(lead)}</p></div>'


def section(title: str, lead: str = "") -> str:
    return f'<div class="section"><h2>{escape(title)}</h2>' + (f"<p>{escape(lead)}</p>" if lead else "") + "</div>"


def card_title(title: str, sub: str = "") -> str:
    return f'<div class="card-title">{escape(title)}</div>' + (f'<div class="card-sub">{escape(sub)}</div>' if sub else "")


def kpi(label: str, value: str, foot: str = "", tone: str = "", tag: tuple[str, str] | None = None) -> str:
    t = f' <span class="tag {tag[0]}">{escape(tag[1])}</span>' if tag else ""
    return (f'<div class="kpi {tone}"><div class="label">{escape(label)}</div><div class="value">{escape(value)}</div>'
            f'<div class="foot">{escape(foot)}{t}</div></div>')


def kpis(items: list[str]) -> str:
    return f'<div class="kpis" style="--n:{len(items)}">{"".join(items)}</div>'


def insight(kind: str, kicker: str, title: str, text: str) -> str:
    return (f'<div class="insight {kind}"><div class="bar"></div><div><div class="kicker">{escape(kicker)}</div>'
            f'<div class="title">{escape(title)}</div><div class="text">{escape(text)}</div></div></div>')


def client_card(client: str, margin: float, margin_pct, hours_: float, cost: float, fee: float, target: float = 0.2) -> str:
    tone = "neg" if margin < 0 else "pos"
    used = 0 if not fee else min(cost / fee, 1)
    bar = NEGATIVE if margin < 0 else client_color(client)
    status = ("neg", "En perte") if margin < 0 else ("pos", "Rentable") if (margin_pct or 0) >= target else ("warn", "Sous l'objectif")
    return (f'<div class="entity"><div class="head"><div class="name"><span class="swatch" style="background:{client_color(client)}"></span>'
            f'<span>{escape(client)}</span></div><span class="tag {status[0]}">{status[1]}</span></div>'
            f'<div class="big {tone}">{escape(signed_eur(margin))}</div><div class="cap">marge sur la période · {escape(pct(margin_pct))}</div>'
            f'<div class="meter"><div style="width:{used * 100:.0f}%;background:{bar}"></div></div>'
            f'<div class="rows"><span>Coût équipe</span><b>{escape(eur(cost))}</b><span>Honoraires</span><b>{escape(eur(fee))}</b>'
            f'<span>Temps passé</span><b>{escape(hours(hours_))}</b></div></div>')


def person_card(person: str, role: str, hours_: float, billable: float, cost: float, top_client: str, occupancy=None) -> str:
    occ = f"<span>Occupation</span><b>{escape(pct(occupancy))}</b>" if occupancy is not None else ""
    return (f'<div class="entity"><div class="head"><div class="name"><span>{escape(person)}</span></div>'
            f'<span class="tag pri">{escape(pct(billable))} facturable</span></div><div class="cap">{escape(role)}</div>'
            f'<div class="big">{escape(hours(hours_))}</div>'
            f'<div class="meter"><div style="width:{billable * 100:.0f}%;background:{PRIMARY}"></div></div>'
            f'<div class="rows">{occ}<span>Coût</span><b>{escape(eur(cost))}</b><span>Client principal</span><b>{escape(top_client)}</b></div></div>')


def callout(big: str, cap: str) -> str:
    return f'<div class="callout"><div class="big">{escape(big)}</div><div class="cap">{escape(cap)}</div></div>'


def note(text: str, warn: bool = False) -> str:
    return f'<div class="note{" warn" if warn else ""}">{escape(text)}</div>'


def side_label(text: str) -> str:
    return f'<div class="side-label">{escape(text)}</div>'


def forecast_card(client: str, margin_proj: float, margin_pct, cost: float, projected: float, fee: float, exhaust, target: float = 0.2) -> str:
    now = 0 if not fee else min(cost / fee, 1)
    later = 0 if not fee else min(projected / fee, 1)
    color = client_color(client)
    if exhaust is not None:
        status = ("neg", f"Dépassement le {exhaust:%d/%m}")
    elif (margin_pct or 0) < target:
        status = ("warn", "Sous l'objectif")
    else:
        status = ("pos", "Dans le budget")
    tone = "neg" if margin_proj < 0 else "pos"
    return (f'<div class="entity"><div class="head"><div class="name"><span class="swatch" style="background:{color}"></span>'
            f'<span>{escape(client)}</span></div><span class="tag {status[0]}">{escape(status[1])}</span></div>'
            f'<div class="big {tone}">{escape(signed_eur(margin_proj))}</div><div class="cap">marge projetée à fin de mois · {escape(pct(margin_pct))}</div>'
            f'<div class="meter stack"><div style="width:{now * 100:.0f}%;background:{color}"></div>'
            f'<div class="proj" style="width:{max(later - now, 0) * 100:.0f}%;--c:{color}"></div></div>'
            f'<div class="rows"><span>Coût à date</span><b>{escape(eur(cost))}</b><span>Coût projeté</span><b>{escape(eur(projected))}</b>'
            f'<span>Honoraires</span><b>{escape(eur(fee))}</b></div></div>')
