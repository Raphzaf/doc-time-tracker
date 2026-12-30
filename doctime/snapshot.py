"""Instantané local des données lues en base.

Le dashboard l'écrit à chaque lecture réussie, et le relit si la base est injoignable :
la démo continue de tourner même sans réseau. DTT_OFFLINE=1 force le mode hors ligne.
"""
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from doctime.config import ROOT

SNAP_DIR = ROOT / "data" / "snapshot"
TABLES = ("events", "docs", "people", "truth", "fresh")


def forced_offline() -> bool:
    return os.getenv("DTT_OFFLINE", "").lower() in ("1", "true", "yes")


def save(frames: dict[str, pd.DataFrame]) -> None:
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    for name in TABLES:
        frames[name].to_pickle(SNAP_DIR / f"{name}.pkl")


def load() -> tuple[dict[str, pd.DataFrame], datetime]:
    paths = {name: SNAP_DIR / f"{name}.pkl" for name in TABLES}
    missing = [p.name for p in paths.values() if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Instantané incomplet : {', '.join(missing)}. Lance le dashboard une fois avec la base joignable.")
    saved = datetime.fromtimestamp(min(p.stat().st_mtime for p in paths.values()), tz=timezone.utc)
    return {name: pd.read_pickle(p) for name, p in paths.items()}, saved


def exists() -> bool:
    return all((SNAP_DIR / f"{name}.pkl").exists() for name in TABLES)


def snapshot_path() -> Path:
    return SNAP_DIR


def merge_recent(old: pd.DataFrame, recent: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Remplace les événements réels postérieurs à cutoff par ceux relus en base ; le reste (simulé, ancien) est conservé."""
    when = pd.to_datetime(old["occurred_at"], utc=True, format="ISO8601")
    keep = old[~((old["dataset"] == "real") & (when >= cutoff))]
    fresh = recent[pd.to_datetime(recent["occurred_at"], utc=True, format="ISO8601") >= cutoff]
    return pd.concat([keep, fresh], ignore_index=True)
