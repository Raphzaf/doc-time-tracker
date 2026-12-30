from datetime import datetime, timedelta, timezone

import pandas as pd

from doctime.analytics import (
    accuracy,
    agency_pnl,
    break_even,
    client_pnl,
    compute_sessions,
    enrich,
    forecast,
    insights,
    scenario,
    utilization,
)

T0 = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
DOCS = pd.DataFrame({"file_id": ["A", "B"], "document": ["Doc A", "Doc B"], "web_url": ["", ""],
                     "client": ["Nimbus", "Interne"], "monthly_fee": [300.0, None]})
PEOPLE = pd.DataFrame({"actor_email": ["lea", "tom"], "person": ["Lea", "Tom"], "hourly_cost": [100.0, 50.0]})


def events():
    rows = [("real", "lea", "A", "edit", T0 + timedelta(minutes=m)) for m in range(0, 120, 4)]
    rows += [("real", "tom", "B", "edit", T0 + timedelta(minutes=m)) for m in range(0, 60, 5)]
    return pd.DataFrame(rows, columns=["dataset", "actor_email", "file_id", "event_type", "occurred_at"])


def sessions():
    return enrich(compute_sessions(events(), 15, 3), DOCS, PEOPLE)


def test_compute_and_enrich():
    s = sessions()
    assert set(s["person"]) == {"Lea", "Tom"}
    lea = s[s["person"] == "Lea"]
    assert abs(lea["hours"].sum() - (116 + 3) / 60) < 1e-6
    assert abs(lea["cost"].sum() - lea["hours"].sum() * 100) < 1e-6


def test_pnl_prorates_fees():
    pnl = client_pnl(sessions(), days=15)
    nimbus = pnl[pnl["client"] == "Nimbus"].iloc[0]
    assert nimbus["honoraires_periode"] == 150  # 300 EUR/mois sur 15 jours
    assert nimbus["marge"] < 0  # ~2h x 100 EUR = 198 EUR de coût


def test_scenario_transfer_reduces_cost():
    s = sessions()
    res = scenario(s, "Nimbus", 30, {"Lea": 100, "Tom": 50}, transfer_from="Lea", transfer_to="Tom", transfer_share=0.5)
    assert res["after_cost"] < res["before_cost"]
    assert abs(res["after_cost"] - res["before_cost"] * 0.75) < 1e-6


def test_accuracy_perfect_when_equal():
    s = sessions()
    truth = s[["person", "client", "hours"]].copy()
    _, sm = accuracy(s, truth)
    assert sm["erreur_pct"] == 0


def test_insights_mentions_loss():
    s = sessions()
    texts = [f"{i['title']} {i['text']}" for i in insights(s, client_pnl(s, 15))]
    assert any("Nimbus perd" in t for t in texts)
    assert any("facturable" in t for t in texts)


def test_same_action_from_two_sources_is_counted_once():
    from doctime.analytics import dedupe_events
    e = events()
    dup = e.copy()
    dup["occurred_at"] = dup["occurred_at"] + timedelta(seconds=2)  # la même action, vue par l'autre source
    both = pd.concat([e, dup])
    assert len(dedupe_events(both)) == len(e)
    s1 = compute_sessions(e, 15, 3)
    s2 = compute_sessions(both, 15, 3)
    assert s1["minutes"].sum() == s2["minutes"].sum()
    assert s1["edit_count"].sum() == s2["edit_count"].sum()


def test_scenario_reports_monthly_and_yearly_impact():
    res = scenario(sessions(), "Nimbus", 15, {"Lea": 100, "Tom": 50}, fee_change=0.1)
    assert abs(res["delta_period"] - 15.0) < 1e-6  # +10 % de 150 EUR
    assert abs(res["delta_month"] - 30.0) < 1e-6
    assert abs(res["delta_year"] - 360.0) < 1e-6


def _fc_sessions():
    """Deux clients, du lundi 7 au vendredi 11 décembre : A coûte 100 €/jour (honoraires 1 000), B 10 €/jour (honoraires 2 000)."""
    rows = []
    for d in range(7, 12):
        for client, fee, cost in (("A", 1000.0, 100.0), ("B", 2000.0, 10.0)):
            rows.append({"started_at": pd.Timestamp(f"2026-12-{d:02d} 10:00", tz="UTC"), "client": client,
                         "monthly_fee": fee, "cost": cost, "hours": 1.0})
    rows.append({"started_at": pd.Timestamp("2026-12-08 10:00", tz="UTC"), "client": "Interne", "monthly_fee": None, "cost": 50.0, "hours": 1.0})
    return pd.DataFrame(rows)


def test_forecast_projects_at_observed_business_day_rate():
    summary, series = forecast(_fc_sessions(), "Europe/Paris")
    a = summary.set_index("client").loc["A"]
    assert summary.attrs["remaining"] == 14  # du lundi 14 au jeudi 31 décembre
    assert a["cout"] == 500 and a["rythme_jour"] == 100
    assert a["cout_projete"] == 500 + 100 * 14
    # honoraires ramenés aux jours ouvrés suivis (7 au 31 = 19) sur ceux du mois (23)
    assert abs(a["honoraires"] - 1000 * 19 / 23) < 1e-9
    assert set(summary["client"]) == {"A", "B"}  # l'interne n'est pas projeté


def test_forecast_finds_the_day_fees_run_out():
    summary, series = forecast(_fc_sessions(), "Europe/Paris")
    a = summary.set_index("client").loc["A"]
    b = summary.set_index("client").loc["B"]
    assert str(a["date_depassement"]) == "2026-12-17"  # 826 € d'honoraires : franchis le 17 (900 €)
    assert b["date_depassement"] is None
    proj = series[(series["client"] == "A") & (series["type"] == "Projection")]
    assert proj["cout_cumule"].iloc[0] == 500  # la projection repart du dernier point réel


def test_break_even_gives_fee_increase_or_time_cut():
    r = break_even(fee=2800, cost=3133, target=0.20)
    assert not r["reached"]
    assert abs(2800 * (1 + r["fee_increase"]) * 0.8 - 3133) < 1e-6  # honoraires relevés : 20 % de marge exactement
    assert abs(3133 * (1 - r["time_cut"]) - 2800 * 0.8) < 1e-6  # ou temps réduit d'autant
    assert break_even(fee=1000, cost=500, target=0.20) == {"fee_increase": 0.0, "time_cut": 0.0, "reached": True}


def test_utilization_uses_business_days():
    s = pd.DataFrame({"person": ["Lea", "Lea", "Tom"], "hours": [7.0, 7.0, 3.5],
                      "started_at": pd.to_datetime(["2026-12-07 10:00", "2026-12-11 10:00", "2026-12-08 10:00"], utc=True)})
    u = utilization(s, "Europe/Paris")
    assert u["Lea"] == 14 / 35 and u["Tom"] == 3.5 / 35  # lundi 7 au vendredi 11 : 5 jours ouvrés × 7 h


def test_insights_announce_forecast_overrun():
    s = sessions()
    fc = pd.DataFrame([{"client": "Nimbus", "date_depassement": pd.Timestamp("2026-12-28").date(), "rythme_jour": 200.0,
                        "marge_projetee": -740.0}])
    texts = [f"{i['title']} {i['text']}" for i in insights(s, client_pnl(s, 15), fc)]
    assert any("dépassera ses honoraires le 28/12" in t and "−740" in t for t in texts)


def test_agency_pnl_bridges_fees_to_contribution_margin():
    s = pd.DataFrame({"client": ["A", "A", "Interne"], "cost": [300.0, 200.0, 150.0], "hours": [3.0, 2.0, 1.5],
                      "monthly_fee": [3000.0, 3000.0, None]})
    pnl = client_pnl(s, 30)
    steps = {r["etape"]: r["montant"] for r in agency_pnl(s, pnl)}
    assert steps["Honoraires"] == 3000 and steps["Temps sur les clients"] == -500
    assert steps["Marge brute"] == 2500 and steps["Temps non facturable"] == -150
    assert steps["Marge contributive"] == 2350
