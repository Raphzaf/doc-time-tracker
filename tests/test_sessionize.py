from datetime import datetime, timedelta

from doctime.sessionize import Event, build_sessions

T0 = datetime(2026, 12, 21, 9, 0)


def ev(minute, file_id="A", actor="lea", kind="edit"):
    return Event(actor, file_id, kind, T0 + timedelta(minutes=minute))


def test_close_edits_form_one_session():
    s = build_sessions([ev(0), ev(5), ev(10)])
    assert len(s) == 1
    assert s[0].minutes == 13
    assert s[0].confidence == "high"


def test_long_gap_splits_sessions():
    s = build_sessions([ev(0), ev(60)])
    assert [x.minutes for x in s] == [3, 3]


def test_switching_documents_never_double_counts():
    s = build_sessions([ev(0, "A"), ev(5, "B"), ev(10, "A")])
    assert [(x.file_id, x.minutes) for x in s] == [("A", 5), ("B", 5), ("A", 3)]
    assert sum(x.minutes for x in s) == 13


def test_people_are_independent():
    s = build_sessions([ev(0, actor="lea"), ev(1, actor="tom"), ev(5, actor="lea")])
    assert {x.actor: x.minutes for x in s} == {"lea": 8, "tom": 3}


def test_single_view_is_low_confidence():
    s = build_sessions([ev(0, kind="view")])
    assert s[0].confidence == "low"


def test_total_never_exceeds_elapsed_time_plus_tail():
    events = [ev(m, file_id="AB"[m % 2]) for m in range(0, 120, 7)]
    s = build_sessions(events)
    assert sum(x.minutes for x in s) <= 119 + 3


def test_sparse_edits_are_medium_confidence():
    s = build_sessions([ev(0), ev(14), ev(28), ev(42)], gap_min=15)
    assert len(s) == 1 and s[0].confidence == "medium"  # 4 modifs en 45 min


def test_smaller_gap_cuts_pauses():
    events = [ev(0), ev(3), ev(15), ev(18)]  # pause de 12 min au milieu
    assert len(build_sessions(events, gap_min=15)) == 1
    assert len(build_sessions(events, gap_min=10)) == 2
