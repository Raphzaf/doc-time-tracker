import pandas as pd

from doctime.snapshot import merge_recent


def test_merge_recent_replaces_only_recent_real_events():
    old = pd.DataFrame({
        "dataset": ["synthetic", "real", "real"],
        "actor_email": ["a", "b", "c"],
        "occurred_at": pd.to_datetime(["2026-12-27 10:00", "2026-12-20 10:00", "2026-12-27 09:00"], utc=True),
    })
    recent = pd.DataFrame({
        "dataset": ["real", "real", "real"],
        "actor_email": ["c", "d", "e"],
        "occurred_at": pd.to_datetime(["2026-12-27 09:00", "2026-12-27 11:00", "2026-12-24 11:00"], utc=True),
    })
    out = merge_recent(old, recent, pd.Timestamp("2026-12-25", tz="UTC"))
    assert sorted(out["actor_email"]) == ["a", "b", "c", "d"]  # simulé et ancien gardés, récent remplacé sans doublon
