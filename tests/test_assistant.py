from types import SimpleNamespace

import pandas as pd

from doctime import assistant
from doctime.analytics import client_pnl, forecast


def _sessions():
    rows = []
    for d in range(7, 12):
        for person, role, client, fee, cost in (("Lea", "Consultante", "Nimbus", 1000.0, 300.0), ("Tom", "Consultant", "Interne", None, 50.0)):
            rows.append({"started_at": pd.Timestamp(f"2026-12-{d:02d} 10:00", tz="UTC"), "person": person, "role": role,
                         "client": client, "monthly_fee": fee, "cost": cost, "hours": 2.0, "hourly_cost": cost / 2,
                         "document": f"Doc {client}"})
    return pd.DataFrame(rows)


def test_context_contains_only_aggregates():
    s = _sessions()
    fc, _ = forecast(s, "Europe/Paris")
    ctx = assistant.build_context(s, client_pnl(s, 5), fc, "Europe/Paris", 5)
    assert "Nimbus" in ctx and "Prévision à fin de mois" in ctx
    assert "Lea" in ctx and "Doc Nimbus" in ctx
    assert "1500" in ctx  # coût Nimbus : 5 jours × 300 €


def test_pick_model_prefers_latest_stable_flash(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assistant._model_cache.clear()
    models = [SimpleNamespace(name=f"models/{n}", supported_actions=["generateContent"]) for n in
              ("gemini-2.0-flash", "gemini-3.0-flash", "gemini-3.0-flash-lite", "gemini-3.1-flash-image", "gemini-3.0-pro")]
    models.append(SimpleNamespace(name="models/text-embedding-9", supported_actions=["embedContent"]))
    client = SimpleNamespace(models=SimpleNamespace(list=lambda: models))
    assert assistant.pick_model(client) == "gemini-3.0-flash-lite"
    assert assistant.candidates(client) == ["gemini-3.0-flash-lite", "gemini-3.0-flash", "gemini-2.0-flash"]  # lite d'abord, pas de « pro »
    many = SimpleNamespace(models=SimpleNamespace(list=lambda: [SimpleNamespace(name=f"models/gemini-{v}-flash", supported_actions=["generateContent"])
                                                                 for v in ("3.8", "3.7", "3.6", "2.5")]))
    assistant._model_cache.clear()
    assert assistant.candidates(many)[:2] == ["gemini-3.8-flash", "gemini-3.7-flash"]  # sans lite : du plus récent au plus ancien


def test_ask_falls_back_to_next_model_when_saturated(monkeypatch):
    from google.genai import errors
    assistant._model_cache.clear()
    calls = []

    class Models:
        def list(self):
            return [SimpleNamespace(name=f"models/{n}", supported_actions=["generateContent"]) for n in ("gemini-3.0-flash", "gemini-2.0-flash")]

        def generate_content_stream(self, model, contents, config):
            calls.append(model)
            if model == "gemini-3.0-flash":
                raise errors.APIError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
            return iter([SimpleNamespace(text="Nimbus "), SimpleNamespace(text="perd.")])

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(assistant, "_client", lambda: SimpleNamespace(models=Models()))
    monkeypatch.setattr(assistant.time, "sleep", lambda s: None)
    assert "".join(assistant.ask("Pourquoi ?", "ctx", [])) == "Nimbus perd."
    assert calls == ["gemini-3.0-flash", "gemini-3.0-flash", "gemini-2.0-flash"]  # 2 essais, puis le modèle suivant
    assert assistant._model_cache["model"] == "gemini-2.0-flash"


def test_pick_model_respects_env(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-x")
    assert assistant.pick_model(None) == "gemini-x"


def test_ask_skips_a_model_that_times_out(monkeypatch):
    assistant._model_cache.clear()
    calls = []

    class Models:
        def list(self):
            return [SimpleNamespace(name=f"models/{n}", supported_actions=["generateContent"]) for n in ("gemini-3.0-flash", "gemini-2.0-flash")]

        def generate_content_stream(self, model, contents, config):
            calls.append(model)
            if model == "gemini-3.0-flash":
                raise TimeoutError("read timed out")
            return iter([SimpleNamespace(text="OK")])

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(assistant, "_client", lambda: SimpleNamespace(models=Models()))
    assert "".join(assistant.ask("?", "ctx", [])) == "OK"
    assert calls == ["gemini-3.0-flash", "gemini-2.0-flash"]  # pas de second essai après un délai dépassé


def test_ask_skips_a_retired_model(monkeypatch):
    from google.genai import errors
    assistant._model_cache.clear()
    calls = []

    class Models:
        def list(self):
            return [SimpleNamespace(name=f"models/{n}", supported_actions=["generateContent"]) for n in ("gemini-3.5-flash-lite", "gemini-2.5-flash")]

        def generate_content_stream(self, model, contents, config):
            calls.append(model)
            if model == "gemini-3.5-flash-lite":
                raise errors.APIError(404, {"error": {"code": 404, "message": "no longer available", "status": "NOT_FOUND"}})
            return iter([SimpleNamespace(text="OK")])

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(assistant, "_client", lambda: SimpleNamespace(models=Models()))
    assert "".join(assistant.ask("?", "ctx", [])) == "OK"
    assert calls == ["gemini-3.5-flash-lite", "gemini-2.5-flash"]
