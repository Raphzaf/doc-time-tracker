"""Les calculs du dashboard, sans Streamlit : utilisés par l'API.

Même logique que app.py : sessions recalculées avec le réglage demandé, filtre sur les jours locaux,
honoraires proratisés sur les jours réellement couverts.
"""
import time
from dataclasses import dataclass, field
from datetime import date
from threading import Lock

import pandas as pd

from doctime import repository
from doctime.analytics import NON_BILLABLE, agency_pnl, client_pnl, compute_sessions, enrich, forecast
from doctime.config import DEFAULT_GAP_MIN, DEFAULT_TAIL_MIN, TIMEZONE
from doctime.db import connect

DATASETS = {"real": ["real"], "synthetic": ["synthetic"], "all": ["real", "synthetic"]}
RANK = {"low": 0, "medium": 1, "high": 2}


@dataclass
class Data:
    events: pd.DataFrame
    docs: pd.DataFrame
    people: pd.DataFrame


def typed(frames: dict[str, pd.DataFrame]) -> Data:
    events, docs, people = frames["events"].copy(), frames["docs"].copy(), frames["people"].copy()
    events["occurred_at"] = pd.to_datetime(events["occurred_at"], utc=True, format="ISO8601")
    docs["monthly_fee"] = pd.to_numeric(docs["monthly_fee"]).astype(float)
    people["hourly_cost"] = pd.to_numeric(people["hourly_cost"]).astype(float)
    return Data(events, docs, people)


@dataclass
class DatabaseSource:
    """Lit la base et garde le résultat `ttl` secondes : la lecture complète prend 1 à 2 s depuis l'Asie."""
    ttl: float = 60
    _data: Data | None = field(default=None, init=False)
    _at: float = field(default=0.0, init=False)
    _lock: Lock = field(default_factory=Lock, init=False)

    def get(self) -> Data:
        with self._lock:
            if self._data is None or time.monotonic() - self._at > self.ttl:
                with connect(autocommit=True) as conn:
                    frames = repository.load_tables(conn)
                    frames["events"] = repository.load_events(conn)
                self._data, self._at = typed(frames), time.monotonic()
            return self._data

    def invalidate(self) -> None:
        with self._lock:
            self._data = None


@dataclass(frozen=True)
class Query:
    start: date | None = None
    end: date | None = None
    dataset: str = "all"
    gap: float = DEFAULT_GAP_MIN
    tail: float = DEFAULT_TAIL_MIN
    min_confidence: str = "low"
    tz: str = TIMEZONE


def all_sessions(data: Data, q: Query) -> pd.DataFrame:
    ev = data.events[data.events["dataset"].isin(DATASETS[q.dataset])]
    s = enrich(compute_sessions(ev, q.gap, q.tail), data.docs, data.people)
    return s[s["confidence"].map(RANK) >= RANK[q.min_confidence]]


def sessions(data: Data, q: Query) -> pd.DataFrame:
    s = all_sessions(data, q)
    day = s["started_at"].dt.tz_convert(q.tz).dt.date
    keep = pd.Series(True, index=s.index)
    if q.start:
        keep &= day >= q.start
    if q.end:
        keep &= day <= q.end
    return s[keep]


def covered_days(s: pd.DataFrame, tz: str) -> int:
    day = s["started_at"].dt.tz_convert(tz).dt.date
    return (day.max() - day.min()).days + 1 if len(s) else 0


def summary(data: Data, q: Query) -> dict:
    s = sessions(data, q)
    if s.empty:
        return {"days": 0, "sessions": 0, "hours": 0.0, "cost": 0.0, "fees": 0.0, "gross_margin": 0.0,
                "billable_share": None, "clients": [], "agency": []}
    days = covered_days(s, q.tz)
    pnl = client_pnl(s, days)
    billed = pnl.dropna(subset=["honoraires_periode"])
    hours = float(s["hours"].sum())
    return {
        "days": days, "sessions": len(s), "hours": hours, "cost": float(s["cost"].sum()),
        "fees": float(billed["honoraires_periode"].sum()), "gross_margin": float(billed["marge"].sum()),
        "billable_share": 1 - float(s[s["client"].isin(NON_BILLABLE)]["hours"].sum()) / hours,
        "clients": pnl.to_dict("records"), "agency": agency_pnl(s, pnl),
    }


def month_forecast(data: Data, q: Query, as_of: date | None = None) -> pd.DataFrame:
    fc, _ = forecast(all_sessions(data, q), q.tz, as_of)
    return fc
