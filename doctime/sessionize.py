"""Cœur du calcul : transformer des événements bruts en sessions de travail.

Principe « ligne de temps » : pour chaque personne, on trie toutes ses actions.
Chaque action « réclame » le temps jusqu'à l'action suivante, sur le document concerné,
si l'écart est inférieur à GAP. Sinon, on ne lui crédite qu'un petit temps de fin (TAIL).
Les réclamations contiguës sur le même document forment une session.

Avantages : pas de double comptage quand quelqu'un passe d'un document à l'autre,
et un temps total qui ne peut pas dépasser le temps réellement écoulé.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby

from doctime.config import SESSION_GAP_MIN, TAIL_MIN


@dataclass(frozen=True)
class Event:
    actor: str
    file_id: str
    event_type: str  # view | edit | comment | create | other
    at: datetime


@dataclass
class Session:
    actor: str
    file_id: str
    start: datetime
    end: datetime
    event_count: int
    edit_count: int

    @property
    def minutes(self) -> float:
        return round((self.end - self.start).total_seconds() / 60, 2)

    @property
    def has_edit(self) -> bool:
        return self.edit_count > 0

    @property
    def edits_per_hour(self) -> float:
        return self.edit_count / max(self.minutes, 1) * 60

    @property
    def confidence(self) -> str:
        """Haute : travail actif et régulier. Moyenne : au moins une modification. Faible : lecture seule."""
        if self.edit_count >= 3 and self.edits_per_hour >= 8:
            return "high"
        if self.edit_count >= 1:
            return "medium"
        return "low"


def build_sessions(events: Iterable[Event], gap_min: float = SESSION_GAP_MIN, tail_min: float = TAIL_MIN) -> list[Session]:
    gap, tail = timedelta(minutes=gap_min), timedelta(minutes=tail_min)
    sessions: list[Session] = []
    ordered = sorted(events, key=lambda e: (e.actor, e.at))
    for actor, group in groupby(ordered, key=lambda e: e.actor):
        evs = list(group)
        current = None
        for i, ev in enumerate(evs):
            nxt = evs[i + 1].at if i + 1 < len(evs) else None
            end = nxt if nxt is not None and nxt - ev.at <= gap else ev.at + tail
            is_edit = ev.event_type in ("edit", "create", "comment")
            if current and current.file_id == ev.file_id and current.end == ev.at:
                current.end = end
                current.event_count += 1
                current.edit_count += int(is_edit)
            else:
                if current:
                    sessions.append(current)
                current = Session(actor, ev.file_id, ev.at, end, 1, int(is_edit))
        if current:
            sessions.append(current)
    return [s for s in sessions if s.minutes > 0]
