"""API HTTP au-dessus des mêmes calculs que le dashboard.

Lancer : uvicorn doctime.api:app --reload    puis http://localhost:8000/docs

Lecture seule, sauf POST /sync, protégé par une clé (en-tête X-API-Key = API_KEY du .env).
Les réglages de l'algo (gap, tail) sont des paramètres : on peut comparer deux réglages sans rien redéployer.
"""
import logging
import math
import secrets
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from doctime import config, service
from doctime.config import DEFAULT_GAP_MIN, DEFAULT_TAIL_MIN, TIMEZONE

log = logging.getLogger(__name__)
app = FastAPI(title="Doc Time Tracker API", version="1.0.0",
              description="Temps passé par personne et par client, reconstitué depuis l'activité Google Drive.")

_source = service.DatabaseSource()


def get_data() -> service.Data:
    """Remplacée par des données figées dans les tests (app.dependency_overrides)."""
    try:
        return _source.get()
    except Exception as exc:
        log.exception("lecture de la base impossible")
        raise HTTPException(503, "base de données injoignable") from exc


DataDep = Annotated[service.Data, Depends(get_data)]


def query_params(
    start: date | None = None,
    end: date | None = None,
    dataset: Literal["real", "synthetic", "all"] = "all",
    gap: Annotated[float, Query(gt=0, le=120, description="pause max entre deux actions d'une même session, en minutes")] = DEFAULT_GAP_MIN,
    tail: Annotated[float, Query(ge=0, le=30, description="temps crédité après la dernière action, en minutes")] = DEFAULT_TAIL_MIN,
    min_confidence: Literal["low", "medium", "high"] = "low",
) -> service.Query:
    if start and end and start > end:
        raise HTTPException(422, "start doit être avant end")
    return service.Query(start, end, dataset, gap, tail, min_confidence, TIMEZONE)


QueryDep = Annotated[service.Query, Depends(query_params)]


def _num(x: object) -> float | None:
    """NaN -> None : le JSON n'a pas de NaN."""
    if x is None:
        return None
    f = float(x)  # type: ignore[arg-type]
    return None if math.isnan(f) else f


# ------------------------------------------------------------------ modèles de réponse
class SessionOut(BaseModel):
    person: str
    email: str
    document: str
    client: str
    started_at: str
    ended_at: str
    minutes: float
    events: int
    edits: int
    confidence: Literal["low", "medium", "high"]
    cost: float


class SessionsPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[SessionOut]


class ClientPnl(BaseModel):
    client: str
    hours: float
    cost: float
    monthly_fee: float | None
    period_fee: float | None
    margin: float | None
    margin_pct: float | None


class AgencyStep(BaseModel):
    step: str
    amount: float
    kind: Literal["total", "delta"]


class Summary(BaseModel):
    days: int = Field(description="jours couverts par les données, base du prorata des honoraires")
    sessions: int
    hours: float
    cost: float
    fees: float
    gross_margin: float
    billable_share: float | None
    clients: list[ClientPnl]
    agency: list[AgencyStep]


class ForecastRow(BaseModel):
    client: str
    hours: float
    cost: float
    fee: float
    consumed_pct: float | None
    cost_per_day: float
    projected_cost: float
    projected_margin: float
    overrun_date: date | None


class SyncSource(BaseModel):
    source: str
    last_event_at: str | None
    last_run_at: str | None
    last_status: str | None
    last_error: str | None
    events_read: int | None


# ------------------------------------------------------------------ routes
@app.get("/health")
def health() -> dict:
    """Répond même si la base est tombée : c'est le rôle d'un health check de le dire, pas de planter."""
    try:
        from doctime.db import connect
        with connect(autocommit=True) as conn:
            conn.execute("select 1")
        db = "ok"
    except Exception:
        db = "unreachable"
    return {"status": "ok", "database": db}


@app.get("/sessions", response_model=SessionsPage)
def list_sessions(data: DataDep, q: QueryDep, person: str | None = None, client: str | None = None,
                  limit: Annotated[int, Query(ge=1, le=1000)] = 100, offset: Annotated[int, Query(ge=0)] = 0) -> SessionsPage:
    s = service.sessions(data, q)
    if person:
        s = s[(s["actor_email"] == person.lower()) | (s["person"] == person)]
    if client:
        s = s[s["client"] == client]
    s = s.sort_values("started_at", ascending=False)
    page = s.iloc[offset:offset + limit]
    items = [SessionOut(person=r.person, email=r.actor_email, document=r.document, client=r.client,
                        started_at=r.started_at.isoformat(), ended_at=r.ended_at.isoformat(), minutes=float(r.minutes),
                        events=int(r.event_count), edits=int(r.edit_count), confidence=r.confidence, cost=round(float(r.cost), 2))
             for r in page.itertuples()]
    return SessionsPage(total=len(s), limit=limit, offset=offset, items=items)


@app.get("/clients/pnl", response_model=Summary)
def clients_pnl(data: DataDep, q: QueryDep) -> Summary:
    out = service.summary(data, q)
    clients = [ClientPnl(client=r["client"], hours=float(r["heures"]), cost=float(r["cout"]), monthly_fee=_num(r["honoraires_mensuels"]),
                         period_fee=_num(r["honoraires_periode"]), margin=_num(r["marge"]), margin_pct=_num(r["marge_pct"]))
               for r in out["clients"]]
    agency = [AgencyStep(step=x["etape"], amount=x["montant"], kind=x["type"]) for x in out["agency"]]
    return Summary(**{**out, "clients": clients, "agency": agency})


@app.get("/forecast", response_model=list[ForecastRow])
def month_forecast(data: DataDep, q: QueryDep, as_of: date | None = None) -> list[ForecastRow]:
    fc = service.month_forecast(data, q, as_of)
    return [ForecastRow(client=r.client, hours=float(r.heures), cost=float(r.cout), fee=float(r.honoraires),
                        consumed_pct=_num(r.consomme_pct), cost_per_day=float(r.rythme_jour), projected_cost=float(r.cout_projete),
                        projected_margin=float(r.marge_projetee), overrun_date=r.date_depassement)
            for r in fc.itertuples()]


def require_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    if not config.API_KEY:
        raise HTTPException(503, "synchronisation désactivée : API_KEY n'est pas défini")
    if not x_api_key or not secrets.compare_digest(x_api_key, config.API_KEY):
        raise HTTPException(401, "clé API invalide")


@app.get("/sync/status", response_model=list[SyncSource])
def sync_status() -> list[SyncSource]:
    from doctime import repository
    from doctime.db import connect
    with connect(autocommit=True) as conn:
        rows = repository.sync_status(conn)
    return [SyncSource(**{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}) for r in rows]


@app.post("/sync", dependencies=[Depends(require_key)])
def run_sync() -> dict:
    """Synchro incrémentale. Route synchrone : FastAPI la fait tourner dans un thread, la boucle reste libre."""
    from doctime.pipeline import sync
    report = sync()
    _source.invalidate()
    return report
