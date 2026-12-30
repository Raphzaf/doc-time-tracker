"""Le parsing des réponses Google est testé sur des réponses figées, sans appel réseau."""
from doctime.ingest import parse_activities, parse_audit_items

KNOWN = {"doc1"}


def test_audit_maps_events_and_ignores_unknown_files():
    items = [{
        "actor": {"email": "Lea@demo.com"},
        "id": {"time": "2026-12-23T10:00:00.000Z"},
        "events": [
            {"name": "edit", "parameters": [{"name": "doc_id", "value": "doc1"}, {"name": "doc_title", "value": "Budget"}]},
            {"name": "view", "parameters": [{"name": "doc_id", "value": "doc1"}]},
            {"name": "add_comment", "parameters": [{"name": "doc_id", "value": "doc1"}]},
            {"name": "edit", "parameters": [{"name": "doc_id", "value": "autre"}]},
        ],
    }]
    rows = list(parse_audit_items(items, KNOWN))
    assert [r[3] for r in rows] == ["edit", "view", "comment"]
    assert rows[0][2] == "lea@demo.com"  # e-mail normalisé en minuscules


def test_drive_activity_resolves_people_and_targets():
    acts = [{
        "primaryActionDetail": {"edit": {}},
        "timestamp": "2026-12-23T10:00:00Z",
        "actors": [{"user": {"knownUser": {"personName": "people/42"}}}],
        "targets": [{"driveItem": {"name": "items/doc1"}}, {"driveItem": {"name": "items/autre"}}],
    }]
    rows = list(parse_activities(acts, {"people/42": "tom@demo.com"}, KNOWN))
    assert rows == [("drive_activity", "doc1", "tom@demo.com", "edit", "2026-12-23T10:00:00Z", {"action": "edit"})]


def test_drive_activity_skips_unknown_people():
    acts = [{"primaryActionDetail": {"edit": {}}, "timestamp": "t",
             "actors": [{"user": {"deletedUser": {}}}], "targets": [{"driveItem": {"name": "items/doc1"}}]}]
    assert list(parse_activities(acts, {}, KNOWN)) == []


def test_attribution_priority():
    from doctime.ingest import attribute_client
    assert attribute_client(["Clients", "Dune Ceramics"], "Forecast", set()) == ("Dune Ceramics", "dossier")
    assert attribute_client(["Interne"], "Planning", set()) == ("Interne", "dossier")
    assert attribute_client([], "Notes", {"nimbusbedding.com"}) == ("Nimbus Bedding", "partage")
    assert attribute_client([], "Bright Meridian - notes de réunion", set()) == ("Bright Meridian", "titre")
    assert attribute_client([], "Notes", {"gmail.com"}) == (None, None)
    # le dossier gagne sur le titre
    assert attribute_client(["Clients", "Dune Ceramics"], "Comparatif Bright Meridian", set()) == ("Dune Ceramics", "dossier")
