"""Rapport de rentabilité en une page : un fichier HTML autonome, prêt à imprimer en PDF depuis le navigateur."""
from datetime import datetime
from html import escape

import pandas as pd

from doctime import ui

_CSS = f"""
@page {{ size: A4; margin: 16mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: Inter, system-ui, -apple-system, 'Segoe UI', sans-serif; color: {ui.INK}; margin: 0; padding: 32px;
       max-width: 900px; margin: auto; font-size: 13px; line-height: 1.5; }}
.head {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 2px solid {ui.PRIMARY}; padding-bottom: 14px; }}
.brand {{ font-weight: 700; font-size: 13px; color: {ui.PRIMARY}; letter-spacing: .02em; }}
h1 {{ font-size: 24px; margin: 4px 0 0; letter-spacing: -0.02em; }}
.meta {{ color: {ui.MUTED}; font-size: 12px; text-align: right; }}
h2 {{ font-size: 15px; margin: 26px 0 10px; }}
.kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 18px; }}
.kpi {{ border: 1px solid {ui.LINE}; border-radius: 10px; padding: 12px 14px; }}
.kpi .l {{ color: {ui.MUTED}; font-size: 11.5px; }} .kpi .v {{ font-size: 20px; font-weight: 700; margin-top: 2px; }}
.kpi .f {{ color: {ui.MUTED}; font-size: 11px; }}
.kpi.accent {{ background: {ui.PRIMARY}; border-color: {ui.PRIMARY}; color: #fff; }} .kpi.accent .l, .kpi.accent .f {{ color: rgba(255,255,255,.8); }}
table {{ width: 100%; border-collapse: collapse; }}
th {{ text-align: left; font-size: 11px; color: {ui.MUTED}; font-weight: 600; text-transform: uppercase; letter-spacing: .05em;
      border-bottom: 1px solid {ui.LINE}; padding: 6px 8px; }}
td {{ padding: 8px; border-bottom: 1px solid {ui.LINE}; font-variant-numeric: tabular-nums; }}
td.n, th.n {{ text-align: right; }}
.pos {{ color: {ui.POSITIVE}; font-weight: 600; }} .neg {{ color: {ui.NEGATIVE}; font-weight: 600; }}
.dot {{ display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 7px; }}
.ins {{ border-left: 3px solid {ui.SUBTLE}; padding: 4px 0 4px 12px; margin-bottom: 10px; }}
.ins.neg {{ border-color: {ui.NEGATIVE}; color: inherit; font-weight: inherit; }}
.ins.pos {{ border-color: {ui.POSITIVE}; color: inherit; font-weight: inherit; }}
.ins.warn {{ border-color: {ui.WARNING}; }} .ins.pri {{ border-color: {ui.PRIMARY}; }}
.ins b {{ display: block; }} .ins span {{ color: {ui.MUTED}; }}
.comm {{ font-size: 13.5px; background: {ui.PRIMARY_SOFT}; border-radius: 10px; padding: 12px 14px; margin: 0; white-space: pre-line; }}
tr.tot td {{ font-weight: 700; }}
.foot {{ margin-top: 28px; color: {ui.MUTED}; font-size: 11px; border-top: 1px solid {ui.LINE}; padding-top: 10px; }}
.print {{ position: fixed; bottom: 16px; right: 16px; background: {ui.PRIMARY}; color: #fff; border: 0; border-radius: 8px;
          padding: 8px 14px; font: inherit; font-weight: 600; cursor: pointer; }}
@media print {{ .print {{ display: none; }} body {{ padding: 0; }} }}
"""


def _sign_class(x: float) -> str:
    return "neg" if x < 0 else "pos"


def render(workspace: str, period: str, kpis: list[tuple[str, str, str]], pnl: pd.DataFrame, fc: pd.DataFrame | None,
           insights: list[dict], target: float, commentary: str | None = None, pnl_steps: list[dict] | None = None) -> str:
    """kpis : (libellé, valeur, précision) ; le 3e indicateur est mis en avant."""
    k = "".join(f'<div class="kpi{" accent" if i == 2 else ""}"><div class="l">{escape(a)}</div><div class="v">{escape(b)}</div>'
                f'<div class="f">{escape(c)}</div></div>' for i, (a, b, c) in enumerate(kpis))
    rows = "".join(
        f'<tr><td><span class="dot" style="background:{ui.client_color(r.client)}"></span>{escape(r.client)}</td>'
        f'<td class="n">{ui.hours(r.heures)}</td><td class="n">{ui.eur(r.cout)}</td><td class="n">{ui.eur(r.honoraires_periode)}</td>'
        f'<td class="n {_sign_class(r.marge)}">{ui.signed_eur(r.marge)}</td><td class="n">{ui.pct(r.marge_pct)}</td></tr>'
        for r in pnl.itertuples())
    fc_html = ""
    if fc is not None and not fc.empty:
        frows = "".join(
            f'<tr><td><span class="dot" style="background:{ui.client_color(r.client)}"></span>{escape(r.client)}</td>'
            f'<td class="n">{ui.eur(r.cout)}</td><td class="n">{ui.eur(r.cout_projete)}</td><td class="n">{ui.eur(r.honoraires)}</td>'
            f'<td class="n {_sign_class(r.marge_projetee)}">{ui.signed_eur(r.marge_projetee)}</td>'
            f'<td class="n">{"—" if r.date_depassement is None else f"{r.date_depassement:%d/%m}"}</td></tr>'
            for r in fc.itertuples())
        a = fc.attrs
        fc_html = (f'<h2>Prévision à fin de mois</h2><table><tr><th>Client</th><th class="n">Coût à date</th><th class="n">Coût projeté</th>'
                   f'<th class="n">Honoraires</th><th class="n">Marge projetée</th><th class="n">Dépassement</th></tr>{frows}</table>'
                   f'<p style="color:{ui.MUTED};font-size:11px">Au rythme des {a["elapsed"]} jours ouvrés observés depuis le {a["first"]:%d/%m}, '
                   f'{a["remaining"]} jours ouvrés restants. Honoraires ramenés à la période suivie.</p>')
    comm = (f'<h2>Commentaire du mois</h2><p class="comm">{escape(commentary)}</p>'
            f'<p style="color:{ui.MUTED};font-size:11px">Rédigé par l\'assistant IA à partir des chiffres de ce rapport, relu avant envoi.</p>'
            if commentary else "")
    steps = ""
    if pnl_steps:
        srows = "".join(f'<tr class="{"tot" if x["type"] == "total" else ""}"><td>{escape(x["etape"])}</td>'
                        f'<td class="n {_sign_class(x["montant"]) if x["type"] == "total" else ""}">{ui.signed_eur(x["montant"])}</td></tr>'
                        for x in pnl_steps)
        steps = f'<h2>Compte de résultat de la période</h2><table>{srows}</table>'
    ins = "".join(f'<div class="ins {i["kind"]}"><b>{escape(i["title"])}</b><span>{escape(i["text"])}</span></div>' for i in insights)
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Rapport de rentabilité · {escape(period)}</title>
<style>{_CSS}</style></head><body>
<button class="print" onclick="window.print()">Imprimer ou enregistrer en PDF</button>
<div class="head"><div><div class="brand">DOC TIME TRACKER</div><h1>Rapport de rentabilité</h1></div>
<div class="meta">{escape(workspace)}<br>{escape(period)}<br>Objectif de marge : {ui.pct(target)}</div></div>
<div class="kpis">{k}</div>
{comm}
<h2>Ce qu'il faut retenir</h2>{ins}
{steps}
<h2>Rentabilité par client</h2>
<table><tr><th>Client</th><th class="n">Temps</th><th class="n">Coût équipe</th><th class="n">Honoraires</th><th class="n">Marge</th>
<th class="n">Marge %</th></tr>{rows}</table>
{fc_html}
<div class="foot">Temps reconstitué automatiquement à partir de l'activité Google Drive (journal d'audit et Drive Activity), sans feuille de temps.
Coût = heures × coût complet horaire. Honoraires proratisés sur la période. Généré le {datetime.now():%d/%m/%Y à %H:%M}.</div>
</body></html>"""
