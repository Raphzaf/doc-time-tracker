"""Calculs métier, sans interface : sessions, rentabilité, scénarios, précision, constats.

Tout est en fonctions pures sur des DataFrames, donc testable et réutilisable (dashboard, API, rapport).
"""
from datetime import date

import pandas as pd

from doctime.sessionize import Event, build_sessions

SESSION_COLS = ["dataset", "actor_email", "file_id", "started_at", "ended_at", "minutes", "event_count", "edit_count", "confidence"]
NON_BILLABLE = {"Interne", "Non attribué"}


def dedupe_events(events: pd.DataFrame, window_s: float = 10) -> pd.DataFrame:
    """Fusionne la même action vue par deux sources (journal d'audit et Drive Activity).

    Même personne, même document, même type d'action, à moins de window_s secondes : on n'en garde qu'une.
    """
    if events.empty:
        return events
    key = ["dataset", "actor_email", "file_id", "event_type"]
    e = events.sort_values(key + ["occurred_at"])
    prev = e.groupby(key)["occurred_at"].shift()
    keep = prev.isna() | ((e["occurred_at"] - prev).dt.total_seconds() > window_s)
    return e[keep]


def compute_sessions(events: pd.DataFrame, gap: float, tail: float) -> pd.DataFrame:
    """events : dataset, actor_email, file_id, event_type, occurred_at (tz-aware)."""
    rows = []
    events = events[events["event_type"] != "other"]  # événements techniques (accès, partages) : pas un signal de travail
    events = dedupe_events(events)
    for dataset, g in events.groupby("dataset"):
        evs = [Event(r.actor_email, r.file_id, r.event_type, r.occurred_at.to_pydatetime()) for r in g.itertuples()]
        for s in build_sessions(evs, gap, tail):
            rows.append((dataset, s.actor, s.file_id, s.start, s.end, s.minutes, s.event_count, s.edit_count, s.confidence))
    out = pd.DataFrame(rows, columns=SESSION_COLS)
    for c in ("started_at", "ended_at"):
        out[c] = pd.to_datetime(out[c], utc=True)
    return out


def enrich(sessions: pd.DataFrame, docs: pd.DataFrame, people: pd.DataFrame) -> pd.DataFrame:
    """Ajoute document, client, honoraires, personne et coût horaire."""
    s = sessions.merge(docs, on="file_id", how="left").merge(people, on="actor_email", how="left")
    s["client"] = s["client"].fillna("Non attribué")
    s["document"] = s["document"].fillna("(document inconnu)")
    s["person"] = s["person"].fillna(s["actor_email"])
    s["hourly_cost"] = s["hourly_cost"].astype(float).fillna(0)
    s["hours"] = s["minutes"].astype(float) / 60
    s["cost"] = s["hours"] * s["hourly_cost"]
    return s


def client_pnl(s: pd.DataFrame, days: int) -> pd.DataFrame:
    g = s.groupby("client").agg(heures=("hours", "sum"), cout=("cost", "sum"), honoraires_mensuels=("monthly_fee", "max")).reset_index()
    g["honoraires_mensuels"] = g["honoraires_mensuels"].astype(float)
    g["honoraires_periode"] = g["honoraires_mensuels"] * days / 30
    g["marge"] = g["honoraires_periode"] - g["cout"]
    g["marge_pct"] = g["marge"] / g["honoraires_periode"]
    return g.sort_values("marge")


def scenario(s: pd.DataFrame, client: str, days: int, costs: dict[str, float], fee_change: float = 0.0,
             time_cut: float = 0.0, transfer_from: str | None = None, transfer_to: str | None = None,
             transfer_share: float = 0.0) -> dict:
    """Simule l'effet d'une décision sur la marge d'un client, sur la période et sur 12 mois."""
    sub = s[s["client"] == client]
    hours = sub.groupby("person")["hours"].sum().to_dict()
    fee_month = float(sub["monthly_fee"].max() or 0)
    before_cost = sum(h * costs.get(p, 0) for p, h in hours.items())
    after = {p: h * (1 - time_cut) for p, h in hours.items()}
    if transfer_from and transfer_to and transfer_from != transfer_to and transfer_from in after:
        moved = after[transfer_from] * transfer_share
        after[transfer_from] -= moved
        after[transfer_to] = after.get(transfer_to, 0) + moved
    after_cost = sum(h * costs.get(p, 0) for p, h in after.items())
    before_fee = fee_month * days / 30
    after_fee = before_fee * (1 + fee_change)
    res = {
        "before_fee": before_fee, "before_cost": before_cost, "before_margin": before_fee - before_cost,
        "after_fee": after_fee, "after_cost": after_cost, "after_margin": after_fee - after_cost,
        "hours_before": hours, "hours_after": after,
    }
    res["delta_period"] = res["after_margin"] - res["before_margin"]
    res["delta_month"] = res["delta_period"] * 30 / max(days, 1)
    res["delta_year"] = res["delta_month"] * 12
    return res


def truth_frame(truth: pd.DataFrame, docs: pd.DataFrame, people: pd.DataFrame) -> pd.DataFrame:
    t = truth.merge(docs[["file_id", "client"]], on="file_id", how="left").merge(people[["actor_email", "person"]], on="actor_email", how="left")
    t["client"] = t["client"].fillna("Non attribué")
    t["hours"] = (t["ended_at"] - t["started_at"]).dt.total_seconds() / 3600
    return t


def accuracy(est: pd.DataFrame, truth: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Compare heures estimées et heures réelles par personne et par client."""
    e = est.groupby(["person", "client"])["hours"].sum().rename("estime")
    t = truth.groupby(["person", "client"])["hours"].sum().rename("reel")
    df = pd.concat([e, t], axis=1).fillna(0).reset_index()
    df["ecart"] = df["estime"] - df["reel"]
    df["ecart_pct"] = df["ecart"] / df["reel"].where(df["reel"] > 0)
    total_real = df["reel"].sum()
    summary = {
        "reel": total_real,
        "estime": df["estime"].sum(),
        "biais_pct": (df["estime"].sum() - total_real) / total_real if total_real else None,
        "erreur_pct": df["ecart"].abs().sum() / total_real if total_real else None,  # WAPE
    }
    return df, summary


def calibration(events: pd.DataFrame, truth: pd.DataFrame, docs: pd.DataFrame, people: pd.DataFrame,
                gaps: list[float], tail: float) -> pd.DataFrame:
    """Erreur selon le seuil de pause : permet de choisir le réglage le plus juste."""
    rows = []
    for gap in gaps:
        est = enrich(compute_sessions(events, gap, tail), docs, people)
        _, sm = accuracy(est, truth)
        rows.append({"seuil_min": gap, "erreur_pct": sm["erreur_pct"], "biais_pct": sm["biais_pct"]})
    return pd.DataFrame(rows)


def _eur(x: float) -> str:
    return f"{x:,.0f}\u00a0€".replace(",", "\u202f")


def _h(x: float) -> str:
    return f"{x:.1f}\u00a0h".replace(".", ",")


def _p(x: float) -> str:
    return f"{x * 100:.0f}\u00a0%"


def calibration_grid(events: pd.DataFrame, truth: pd.DataFrame, docs: pd.DataFrame, people: pd.DataFrame,
                     gaps: list[float], tails: list[float]) -> pd.DataFrame:
    """Erreur pour chaque couple (seuil de pause, temps de fin) : carte de calibration."""
    rows = []
    for tail in tails:
        for gap in gaps:
            _, sm = accuracy(enrich(compute_sessions(events, gap, tail), docs, people), truth)
            rows.append({"seuil_min": gap, "fin_min": tail, "erreur_pct": sm["erreur_pct"]})
    return pd.DataFrame(rows)


def insights(s: pd.DataFrame, pnl: pd.DataFrame, fc: pd.DataFrame | None = None) -> list[dict]:
    """Constats en langage simple, comme un analyste le résumerait au directeur financier.

    Chaque constat : kind (neg, pos, warn, pri, neu), kicker (catégorie), title, text.
    """
    out: list[dict] = []
    total = s["hours"].sum()
    if total == 0:
        return out
    billed = pnl.dropna(subset=["honoraires_periode"])
    for _, r in billed[billed["marge"] < 0].iterrows():
        sub = s[s["client"] == r["client"]]
        top_p = sub.groupby("person")["cost"].sum().sort_values(ascending=False)
        top_d = sub.groupby("document")["hours"].sum().sort_values(ascending=False)
        out.append({
            "kind": "neg", "kicker": "Client en perte",
            "title": f"{r['client']} perd {_eur(abs(r['marge']))} sur la période",
            "text": f"Coût d'équipe de {_eur(r['cout'])} pour {_eur(r['honoraires_periode'])} d'honoraires. "
                    f"{top_p.index[0]} porte {_p(top_p.iloc[0] / top_p.sum())} du coût, "
                    f"et « {top_d.index[0]} » concentre {_p(top_d.iloc[0] / top_d.sum())} du temps.",
        })
    if fc is not None and not fc.empty:  # la prévision : ce qui va se passer si rien ne change
        for _, r in fc[fc["date_depassement"].notna()].iterrows():
            out.append({"kind": "neg", "kicker": "Prévision",
                        "title": f"{r['client']} dépassera ses honoraires le {r['date_depassement']:%d/%m}",
                        "text": f"Au rythme actuel ({_eur(r['rythme_jour'])} par jour ouvré), le mois finira à {_eur(r['marge_projetee'])} de marge."
                                .replace("à -", "à −")})
    if not billed.empty:
        best = billed.sort_values("marge_pct", ascending=False).iloc[0]
        if best["marge"] > 0:
            out.append({"kind": "pos", "kicker": "Meilleur client",
                        "title": f"{best['client']} dégage {_p(best['marge_pct'])} de marge",
                        "text": f"Soit {_eur(best['marge'])} sur la période, pour {_h(best['heures'])} de travail."})
    nb = s[s["client"].isin(NON_BILLABLE)]["hours"].sum()
    nb_cost = s.loc[s["client"].isin(NON_BILLABLE), "cost"].sum()
    gross = (billed["honoraires_periode"] - billed["cout"]).sum() if not billed.empty else 0
    if gross > 0 and nb_cost > 0.5 * gross:  # le temps interne mange l'essentiel de la marge : c'est le vrai sujet
        out.append({"kind": "warn", "kicker": "Temps non facturable",
                    "title": f"Le temps interne absorbe {_p(nb_cost / gross)} de la marge brute",
                    "text": f"{_h(nb)} non facturables ({_p(nb / total)} du temps) coûtent {_eur(nb_cost)} : "
                            f"après eux, il reste {_eur(gross - nb_cost)} de marge sur {_eur(billed['honoraires_periode'].sum())} d'honoraires."})
    else:
        out.append({"kind": "warn", "kicker": "Temps non facturable",
                    "title": f"{_p(nb / total)} du temps n'est pas facturable",
                    "text": f"{_h(nb)} sur {_h(total)} vont à l'interne ou à des documents non rattachés à un client."})
    by_person = s.assign(nb=s["client"].isin(NON_BILLABLE)).groupby("person").apply(
        lambda g: g.loc[g["nb"], "hours"].sum() / g["hours"].sum(), include_groups=False)
    if not by_person.empty:
        p = by_person.sort_values(ascending=False)
        out.append({"kind": "pri", "kicker": "Équipe",
                    "title": f"{p.index[0]} passe {_p(p.iloc[0])} de son temps sur de l'interne",
                    "text": f"Contre {_p(p.iloc[-1])} pour {p.index[-1]}. À regarder avant de recruter ou de réaffecter."})
    return out


def _bdays(start: date, end: date) -> int:
    """Jours ouvrés (lundi-vendredi) entre deux dates incluses."""
    return 0 if start > end else len(pd.bdate_range(start, end))


def forecast(s: pd.DataFrame, tz: str, as_of: date | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Projection à la fin du mois, au rythme moyen des jours ouvrés observés.

    s : sessions enrichies. Seuls les clients facturés (avec honoraires) sont projetés.
    Le suivi commence au premier jour de données du mois : les honoraires mensuels sont ramenés
    à cette fenêtre (au prorata des jours ouvrés), pour comparer à périmètre égal.
    Retourne (résumé par client, série quotidienne du coût cumulé : réel puis projection).
    """
    empty = (pd.DataFrame(), pd.DataFrame())
    if s.empty:
        return empty
    local = s.assign(day=s["started_at"].dt.tz_convert(tz).dt.date)
    as_of = as_of or local["day"].max()
    month_start = as_of.replace(day=1)
    month_end = (pd.Timestamp(month_start) + pd.offsets.MonthEnd(0)).date()
    m = local[(local["day"] >= month_start) & (local["day"] <= as_of) & local["monthly_fee"].notna()]
    if m.empty:
        return empty
    first = m["day"].min()
    elapsed = max(_bdays(first, as_of), 1)
    remaining = _bdays(as_of + pd.Timedelta(days=1), month_end)
    window_share = _bdays(first, month_end) / _bdays(month_start, month_end)
    future = [d.date() for d in pd.bdate_range(as_of + pd.Timedelta(days=1), month_end)]
    days = [d.date() for d in pd.date_range(first, as_of)]

    rows, series = [], []
    for client, g in m.groupby("client"):
        fee = float(g["monthly_fee"].max()) * window_share
        cost, rate = g["cost"].sum(), g["cost"].sum() / elapsed
        projected = cost + rate * remaining
        daily = g.groupby("day")["cost"].sum().reindex(days, fill_value=0).cumsum()
        proj = pd.Series([cost + rate * (i + 1) for i in range(len(future))], index=future, dtype=float)
        full = pd.concat([daily, proj])
        crossed = full[full > fee]
        rows.append({
            "client": client, "heures": g["hours"].sum(), "cout": cost, "honoraires": fee, "consomme_pct": cost / fee if fee else None,
            "rythme_jour": rate, "cout_projete": projected, "marge_projetee": fee - projected,
            "marge_projetee_pct": (fee - projected) / fee if fee else None,
            "date_depassement": crossed.index[0] if not crossed.empty else None,
        })
        series += [{"client": client, "jour": d, "cout_cumule": v, "type": "Réel"} for d, v in daily.items()]
        # la projection part du dernier point réel, pour une courbe continue
        series += [{"client": client, "jour": d, "cout_cumule": v, "type": "Projection"}
                   for d, v in [(as_of, cost), *proj.items()]]
    summary = pd.DataFrame(rows).sort_values("marge_projetee").reset_index(drop=True)
    summary.attrs.update(as_of=as_of, first=first, month_end=month_end, remaining=remaining, elapsed=elapsed)
    return summary, pd.DataFrame(series)


def break_even(fee: float, cost: float, target: float) -> dict:
    """Ce qu'il faudrait changer pour atteindre la marge cible : hausse d'honoraires, ou baisse du temps passé.

    marge = (honoraires - coût) / honoraires. Valeurs à 0 si l'objectif est déjà atteint.
    """
    if fee <= 0 or cost <= 0:
        return {"fee_increase": 0.0, "time_cut": 0.0, "reached": fee > 0}
    reached = (fee - cost) / fee >= target
    return {"fee_increase": 0.0 if reached else cost / (fee * (1 - target)) - 1,
            "time_cut": 0.0 if reached else 1 - fee * (1 - target) / cost,
            "reached": reached}


def utilization(s: pd.DataFrame, tz: str, hours_per_day: float = 7.0) -> pd.Series:
    """Taux d'occupation par personne : heures tracées / (heures par jour × jours ouvrés de la période couverte)."""
    if s.empty:
        return pd.Series(dtype=float)
    days = s["started_at"].dt.tz_convert(tz).dt.date
    capacity = hours_per_day * max(_bdays(days.min(), days.max()), 1)
    return s.groupby("person")["hours"].sum() / capacity


def agency_pnl(s: pd.DataFrame, pnl: pd.DataFrame) -> list[dict]:
    """Compte de résultat simplifié de la période, des honoraires à la marge après temps non facturable.

    Étapes : honoraires des clients facturés, coût du temps passé chez eux, marge brute,
    coût du temps non facturable (interne, non rattaché), marge contributive (avant frais généraux).
    """
    billed = pnl.dropna(subset=["honoraires_periode"])
    fees = float(billed["honoraires_periode"].sum())
    billable_cost = float(billed["cout"].sum())
    non_billable_cost = float(s.loc[s["client"].isin(NON_BILLABLE), "cost"].sum())
    gross = fees - billable_cost
    return [
        {"etape": "Honoraires", "montant": fees, "type": "total"},
        {"etape": "Temps sur les clients", "montant": -billable_cost, "type": "delta"},
        {"etape": "Marge brute", "montant": gross, "type": "total"},
        {"etape": "Temps non facturable", "montant": -non_billable_cost, "type": "delta"},
        {"etape": "Marge contributive", "montant": gross - non_billable_cost, "type": "total"},
    ]
