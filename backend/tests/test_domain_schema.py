"""Preprocessing, decision-tracking schema and graph projection (FYP-I Gantt item 6).

Isolated temporary databases and imported text transcripts only; no inference runs.
"""
import sqlite3

import pytest

from backend.app.graph import (cypher_statements, derived_risk, downstream_of, impact_of_person,
                               would_create_cycle)
from backend.app.preprocessing import clean_text, utterances, window_text, windows
from backend.app.store import SCHEMA_VERSION, Store
from backend.tests.test_projects import account, app, team  # noqa: F401  (fixtures)

TRANSCRIPT = """[00:00:01.000] Sara: Um, so we we need to pick the payment provider.
[00:00:05.000] Ahmed: Uh.
[00:00:06.000] Ahmed: I think, uh, Stripe is the safer option.
[00:00:10.000] Sara: OK, we'll go with Stripe and launch on the first of March.
[00:00:15.000] Ahmed: I'll set up the sandbox account by Friday.
"""


def import_meeting(client, project_id, text=TRANSCRIPT, title="Payments"):
    response = client.post("/api/meetings/import", data={"title": title, "project_id": project_id},
                           files={"file": ("meeting.txt", text.encode(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add_decision(client, meeting_id, text, segment=3, **extra):
    response = client.post(f"/api/meetings/{meeting_id}/decisions",
                           json={"text": text, "evidence_segment_id": segment, **extra})
    assert response.status_code == 201, response.text
    return response.json()


# ----- Preprocessing --------------------------------------------------------------------

def test_cleaning_removes_hesitations_and_repeats_but_keeps_meaningful_words():
    assert clean_text("Um, so we we will go with the, uh, rubber case.") == "So we will go with the rubber case."
    assert clean_text("We agreed, um.") == "We agreed."
    assert clean_text("Uh.") == ""
    assert clean_text("of the district council, um, tonight") == "of the district council tonight"
    # Back-channels can accept a decision, and "hum" or "umbrella" are not fillers.
    assert clean_text("Mm-hmm, yeah.") == "Mm-hmm, yeah."
    assert clean_text("The umbrella hum is fine.") == "The umbrella hum is fine."


def test_windows_keep_provenance_and_skip_filler_only_context():
    segments = [
        {"id": 0, "start": 0.0, "end": 1.0, "text": "First point.", "speaker_id": "SPEAKER_00"},
        {"id": 1, "start": 1.0, "end": 2.0, "text": "Um.", "speaker_id": "SPEAKER_01"},
        {"id": 2, "start": 2.0, "end": 3.0, "text": "Second point.", "speaker_id": "SPEAKER_01"},
        {"id": 3, "start": 3.0, "end": 4.0, "text": "So we decided.", "speaker_id": "SPEAKER_00"},
    ]
    items = windows(utterances(segments, {"SPEAKER_00": "Sara"}))
    target = items[3]
    assert [line["segment_id"] for line in target["context"]] == [0, 2]
    assert (target["start"], target["end"], target["speaker_name"], target["text"]) == (3.0, 4.0, "Sara", "So we decided.")
    assert items[1]["filler_only"] and items[1]["text"] == "Um."
    assert windows(utterances([{"id": 0, "start": 0, "end": 1, "text": "Project Manager: Um, agreed."}]))[0][
        "speaker_name"] == "Project Manager"
    assert utterances([{"id": 0, "start": 0, "end": 1, "text": "The plan is this: ship it."}])[0]["inline_speaker"] is None
    assert window_text(target).splitlines() == ["   Sara: First point.", "   SPEAKER_01: Second point.",
                                                ">> Sara: So we decided."]
    assert windows(utterances(segments), context=0)[3]["context"] == []


def test_utterance_endpoint_serves_cleaned_windows_to_members_only(team):
    manager, member, outsider, project_id = team
    meeting_id = import_meeting(manager, project_id)
    items = member.get(f"/api/meetings/{meeting_id}/utterances").json()
    assert len(items) == 5
    assert items[0]["text"].startswith("Um, so we we need")  # original wording kept as evidence; "Sara" is the speaker
    assert items[0]["clean_text"] == "So we need to pick the payment provider."
    assert items[1]["filler_only"] is True
    assert [line["segment_id"] for line in items[3]["context"]] == [0, 2]
    assert items[3]["speaker_name"] == "Sara" and items[3]["start"] == 10.0
    assert ">> Sara: OK, we'll go with Stripe" in items[3]["window_text"]
    assert outsider.get(f"/api/meetings/{meeting_id}/utterances").status_code == 404
    assert member.get(f"/api/meetings/{meeting_id}/utterances?context=9").status_code == 422


def test_utterances_follow_speaker_relabelling_without_changing_segment_ids(app, tmp_path):
    store = app.state.store
    store.create("11111111-1111-1111-1111-111111111111", "m", "m.wav", 1, "base.en")
    meeting_id = "11111111-1111-1111-1111-111111111111"
    store.update(meeting_id, status="completed", segments=[
        {"id": 0, "start": 0.0, "end": 1.0, "text": "Hello.", "speaker_id": "SPEAKER_00"},
        {"id": 1, "start": 1.0, "end": 2.0, "text": "Hi.", "speaker_id": "SPEAKER_01"},
    ])
    store.merge_speakers(meeting_id, "SPEAKER_01", "SPEAKER_00")
    assert [(item["segment_id"], item["speaker_id"]) for item in store.list_utterances(meeting_id)] == [
        (0, "SPEAKER_00"), (1, "SPEAKER_00")]


# ----- History, evidence and audit ------------------------------------------------------

def test_decision_creation_records_evidence_history_and_audit(team):
    manager, member, outsider, project_id = team
    meeting_id = import_meeting(manager, project_id)
    decision = add_decision(manager, meeting_id, "Use Stripe and launch on 1 March",
                            owner_user_id=member.user["id"], deadline="2027-03-01")

    record = member.get(f"/api/decisions/{decision['id']}/history").json()
    assert [item["change_type"] for item in record["history"]] == ["created"]
    assert record["history"][0]["new_status"] == "Active"
    assert record["history"][0]["quote"].startswith("OK, we'll go with Stripe")
    [evidence] = record["evidence"]
    assert (evidence["segment_id"], evidence["start_seconds"], evidence["speaker_id"]) == (3, 10.0, "SPEAKER_00")  # the label named "Sara"
    assert outsider.get(f"/api/decisions/{decision['id']}/history").status_code == 404

    assert manager.patch(f"/api/decisions/{decision['id']}", json={"deadline": "2027-03-15"}).status_code == 200
    history = member.get(f"/api/decisions/{decision['id']}/history").json()["history"]
    assert history[-1]["change_type"] == "deadline"
    assert (history[-1]["previous_deadline"], history[-1]["new_deadline"]) == ("2027-03-01", "2027-03-15")
    assert history[-1]["actor_name"] == "Sara Manager"

    events = manager.get(f"/api/projects/{project_id}/audit").json()
    assert [(item["entity_type"], item["action"]) for item in events[:2]] == [
        ("decision", "updated"), ("decision", "created")]
    assert events[0]["previous"] == {"deadline": "2027-03-01"}
    assert member.get(f"/api/projects/{project_id}/audit").status_code == 403


def test_task_with_history_is_archived_and_untouched_task_is_deleted(team):
    manager, member, outsider, project_id = team
    meeting_id = import_meeting(manager, project_id)
    plain = manager.post(f"/api/meetings/{meeting_id}/tasks", json={"title": "Plain"}).json()
    worked = manager.post(f"/api/meetings/{meeting_id}/tasks", json={"title": "Sandbox"}).json()
    manager.patch(f"/api/tasks/{worked['id']}", json={"status": "In Progress"})

    assert manager.delete(f"/api/tasks/{plain['id']}").status_code == 204
    assert manager.delete(f"/api/tasks/{worked['id']}").status_code == 204
    assert manager.get(f"/api/meetings/{meeting_id}/tasks").json() == []
    assert manager.patch(f"/api/tasks/{worked['id']}", json={"title": "x"}).status_code == 404

    with sqlite3.connect(manager.app.state.store.path) as db:
        rows = dict(db.execute("SELECT id, archived_at FROM tasks").fetchall())
        links = db.execute("SELECT task_id FROM task_meetings").fetchall()
    assert plain["id"] not in rows and rows[worked["id"]] is not None
    assert links == [(worked["id"],)]
    actions = [(item["entity_id"], item["action"]) for item in manager.get(f"/api/projects/{project_id}/audit").json()]
    assert (worked["id"], "archived") in actions and (plain["id"], "deleted") in actions


# ----- Dependencies and graph ------------------------------------------------------------

def test_dependencies_reject_cycles_and_need_a_manager(team):
    manager, member, outsider, project_id = team
    meeting_id = import_meeting(manager, project_id)
    a, b, c = (add_decision(manager, meeting_id, text)["id"] for text in ("Pick Stripe", "Launch", "Announce"))
    url = f"/api/projects/{project_id}/dependencies"
    assert manager.post(url, json={"upstream_decision_id": a, "downstream_decision_id": b}).status_code == 201
    assert manager.post(url, json={"upstream_decision_id": b, "downstream_decision_id": c}).status_code == 201
    cycle = manager.post(url, json={"upstream_decision_id": c, "downstream_decision_id": a})
    assert cycle.status_code == 409 and "cycle" in cycle.json()["detail"]
    assert manager.post(url, json={"upstream_decision_id": a, "downstream_decision_id": a}).status_code == 422
    assert manager.post(url, json={"upstream_decision_id": a, "downstream_decision_id": b}).status_code == 409
    assert member.post(url, json={"upstream_decision_id": a, "downstream_decision_id": c}).status_code == 403
    assert outsider.get(url).status_code == 404

    other = manager.post("/api/projects", json={"name": "Other"}).json()["id"]
    foreign = add_decision(manager, import_meeting(manager, other), "Elsewhere")["id"]
    assert manager.post(url, json={"upstream_decision_id": foreign, "downstream_decision_id": a}).status_code == 422

    assert manager.delete(url, params={"upstream_decision_id": b, "downstream_decision_id": c}).status_code == 204
    assert manager.post(url, json={"upstream_decision_id": c, "downstream_decision_id": a}).status_code == 201


def test_project_graph_projects_records_and_derives_risk(team):
    manager, member, outsider, project_id = team
    meeting_id = import_meeting(manager, project_id)
    upstream = add_decision(manager, meeting_id, "Pick Stripe", owner_user_id=member.user["id"])["id"]
    downstream = add_decision(manager, meeting_id, "Launch on 1 March", segment=3)["id"]
    task = manager.post(f"/api/meetings/{meeting_id}/tasks", json={
        "title": "Sandbox account", "decision_id": upstream, "assignee_user_id": member.user["id"]}).json()["id"]
    manager.post(f"/api/projects/{project_id}/dependencies",
                 json={"upstream_decision_id": upstream, "downstream_decision_id": downstream})

    graph = member.get(f"/api/projects/{project_id}/graph").json()
    types = {item["id"]: item["type"] for item in graph["nodes"]}
    edges = {(item["source"], item["type"], item["target"]) for item in graph["edges"]}
    person = f"person:{member.user['id']}"
    assert types[f"meeting:{meeting_id}"] == "Meeting" and types[person] == "Person"
    assert (f"decision:{upstream}", "TAKEN_IN", f"meeting:{meeting_id}") in edges
    assert (f"decision:{upstream}", "OWNED_BY", person) in edges
    assert (f"decision:{upstream}", "HAS_TASK", f"task:{task}") in edges
    assert (f"task:{task}", "ASSIGNED_TO", person) in edges
    assert (f"task:{task}", "RELATED_TO_MEETING", f"meeting:{meeting_id}") in edges
    assert (f"decision:{downstream}", "DEPENDS_ON", f"decision:{upstream}") in edges
    assert (f"utterance:{meeting_id}:3", "EVIDENCE_FOR", f"decision:{upstream}") in edges
    assert graph["derived_risk"] == []
    impact = member.get(f"/api/projects/{project_id}/graph", params={"person_id": person}).json()["impact"]
    assert impact["decision_ids"] == [f"decision:{upstream}", f"decision:{downstream}"]
    assert outsider.get(f"/api/projects/{project_id}/graph").status_code == 404

    # A blocked upstream gives the open dependant a derived warning; stored status is unchanged.
    with sqlite3.connect(manager.app.state.store.path) as db:
        db.execute("UPDATE decisions SET status='Blocked' WHERE id=?", (upstream,))
    graph = member.get(f"/api/projects/{project_id}/graph").json()
    assert graph["derived_risk"] == [{"decision_id": downstream, "derived_status": "At Risk",
                                      "causes": [{"upstream_decision_id": upstream, "upstream_status": "Blocked"}]}]
    assert next(n for n in graph["nodes"] if n["id"] == f"decision:{downstream}")["status"] == "Active"


def test_graph_helpers():
    edges = [("a", "b"), ("b", "c")]
    assert would_create_cycle(edges, "c", "a") and would_create_cycle(edges, "a", "a")
    assert not would_create_cycle(edges, "a", "c")
    assert downstream_of(edges, "a") == ["b", "c"]
    decisions = [{"id": "a", "status": "Cancelled"}, {"id": "b", "status": "Completed"},
                 {"id": "c", "status": "Delayed"}]
    # Derived risk travels through a chain but only marks open decisions.
    assert [item["decision_id"] for item in derived_risk(decisions, edges)] == ["c"]
    graph = {"nodes": [{"id": "decision:a", "type": "Decision", "status": "Active", "label": "O'Neil's plan"},
                       {"id": "person:1", "type": "Person", "label": "Ahmed"}],
             "edges": [{"source": "decision:a", "target": "person:1", "type": "OWNED_BY"}]}
    assert impact_of_person(graph, "person:1") == ["decision:a"]
    statements = cypher_statements(graph)
    assert statements[0] == "MERGE (n:Decision {id: 'decision:a'}) SET n.status = 'Active', n.label = 'O\\'Neil\\'s plan';"
    assert statements[-1].endswith("MERGE (a)-[:OWNED_BY]->(b);")


# ----- Migration and deletion ------------------------------------------------------------

def test_schema_upgrade_backfills_utterances_evidence_and_history(tmp_path):
    path = tmp_path / "decisiontrail.db"
    store = Store(path)
    with sqlite3.connect(path) as db:  # Created by Auth in the running app.
        db.execute("CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT)")
    meeting_id = "22222222-2222-2222-2222-222222222222"
    store.create(meeting_id, "Old", "old.wav", 1, "base.en")
    with sqlite3.connect(path) as db:
        db.execute("UPDATE meetings SET status='completed', segments=? WHERE id=?",
                   ('[{"id": 0, "start": 0.0, "end": 2.0, "text": "Uh, we ship Friday."}]', meeting_id))
        db.execute("INSERT INTO decisions(id,meeting_id,owner_id,text,owner,evidence_segment_id,evidence_text,"
                   "evidence_start,evidence_end,created_at) VALUES ('d1',?,'u1','Ship Friday','Unassigned',0,"
                   "'Uh, we ship Friday.',0.0,2.0,'2026-01-01T00:00:00+00:00')", (meeting_id,))
        db.execute("INSERT INTO tasks(id,meeting_id,owner_id,title,created_at,updated_at) "
                   "VALUES ('t1',?,'u1','Prepare build','2026-01-01','2026-01-01')", (meeting_id,))
        db.execute("DELETE FROM utterances")
        db.execute("PRAGMA user_version=9")

    upgraded = Store(path)
    assert upgraded.list_utterances(meeting_id)[0]["clean_text"] == "We ship Friday."
    assert [item["change_type"] for item in upgraded.decision_history("d1")] == ["created"]
    assert upgraded.list_evidence("d1")[0]["quote"] == "Uh, we ship Friday."
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert db.execute("SELECT task_id, meeting_id FROM task_meetings").fetchall() == [("t1", meeting_id)]
    Store(path)  # Reopening an upgraded database adds nothing twice.
    assert len(upgraded.decision_history("d1")) == 1


def test_deleting_a_meeting_removes_every_derived_record(team):
    manager, member, outsider, project_id = team
    meeting_id = import_meeting(manager, project_id)
    a = add_decision(manager, meeting_id, "Pick Stripe")["id"]
    b = add_decision(manager, meeting_id, "Launch")["id"]
    manager.post(f"/api/meetings/{meeting_id}/tasks", json={"title": "Sandbox", "decision_id": a})
    manager.post(f"/api/projects/{project_id}/dependencies",
                 json={"upstream_decision_id": a, "downstream_decision_id": b})
    assert manager.delete(f"/api/meetings/{meeting_id}").status_code == 204
    with sqlite3.connect(manager.app.state.store.path) as db:
        for table in ("utterances", "evidence", "decision_history", "task_meetings",
                      "decision_dependencies", "audit_events", "decisions", "tasks"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
