"""API testée avec des données figées : pas de base, pas de réseau."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from doctime import api, config, service

T0 = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)  # un lundi


def frames():
    ev = []
    for day in range(3):
        for i in range(10):  # 10 modifications toutes les 3 minutes, chaque matin, sur le doc Nimbus
            ev.append(("real", "tom@demo.com", "doc1", "edit", T0 + timedelta(days=day, minutes=3 * i)))
        ev.append(("real", "lea@demo.com", "doc2", "view", T0 + timedelta(days=day, hours=2)))
    events = pd.DataFrame(ev, columns=["dataset", "actor_email", "file_id", "event_type", "occurred_at"])
    docs = pd.DataFrame([("doc1", "Contrat cadre", None, None, "dossier", "Nimbus Bedding", 4000),
                         ("doc2", "Process qualité", None, None, "dossier", "Interne", None)],
                        columns=["file_id", "document", "web_url", "mime_type", "attribution", "client", "monthly_fee"])
    people = pd.DataFrame([("tom@demo.com", "Tom", "Consultant", 60), ("lea@demo.com", "Lea", "Senior", 85)],
                          columns=["actor_email", "person", "role", "hourly_cost"])
    return {"events": events, "docs": docs, "people": people}


@pytest.fixture
def client():
    api.app.dependency_overrides[api.get_data] = lambda: service.typed(frames())
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def test_sessions_are_paginated_and_filtered(client):
    r = client.get("/sessions", params={"client": "Nimbus Bedding", "limit": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3 and len(body["items"]) == 2
    first = body["items"][0]
    assert first["person"] == "Tom" and first["minutes"] == 28.0  # 9 écarts de 3 min + 1 min de fin
    assert first["started_at"] > body["items"][1]["started_at"]  # plus récent d'abord


def test_pnl_matches_the_dashboard_formula(client):
    body = client.get("/clients/pnl", params={"dataset": "real"}).json()
    nimbus = next(c for c in body["clients"] if c["client"] == "Nimbus Bedding")
    assert body["days"] == 3
    assert nimbus["period_fee"] == pytest.approx(4000 * 3 / 30)
    assert nimbus["cost"] == pytest.approx(3 * 28 / 60 * 60)
    assert [s["step"] for s in body["agency"]][-1] == "Marge contributive"


def test_gap_changes_the_result(client):
    short = client.get("/clients/pnl", params={"gap": 2}).json()["hours"]
    default = client.get("/clients/pnl").json()["hours"]
    assert short < default  # avec une pause max de 2 min, les écarts de 3 min coupent les sessions


def test_bad_parameters_are_rejected(client):
    assert client.get("/sessions", params={"gap": 0}).status_code == 422
    assert client.get("/sessions", params={"start": "2026-12-25", "end": "2026-12-01"}).status_code == 422
    assert client.get("/sessions", params={"dataset": "autre"}).status_code == 422


def test_sync_requires_the_api_key(client, monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret")
    assert client.post("/sync").status_code == 401
    assert client.post("/sync", headers={"X-API-Key": "faux"}).status_code == 401
    monkeypatch.setattr(config, "API_KEY", None)
    assert client.post("/sync", headers={"X-API-Key": "secret"}).status_code == 503


def test_forecast(client):
    rows = client.get("/forecast", params={"as_of": "2026-12-23"}).json()
    assert [r["client"] for r in rows] == ["Nimbus Bedding"]
    assert rows[0]["projected_cost"] > rows[0]["cost"]
