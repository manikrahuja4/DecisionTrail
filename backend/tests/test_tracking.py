"""Decision tracking across meetings: SRS UC-04..UC-15.

These are API and logic tests. The local language model is replaced by stub
functions, so nothing here measures extraction or linking accuracy; real-model
runs are recorded separately.
"""
import json
import sqlite3
from datetime import date, timedelta

import pytest

from backend.app import pipeline, status_engine
from backend.app.dates import resolve_deadline
from backend.app.extraction import InvalidModelOutput, LocalModelUnavailable
from backend.tests.test_projects import account, app, completed_meeting, team  # noqa: F401  (fixtures)

SETTINGS = {"extraction_model": "stub-model", "verifier_model": "stub-model", "embedding_model": "",
            "similarity_threshold": 0.1, "confidence_threshold": 0.75}


# ----- Pure rules --------------------------------------------------------------------

@pytest.mark.parametrize("current,update,expected", [
    ("Active", "risk", ("At Risk", "T2")), ("At Risk", "progress", ("Active", "T3")),
    ("At Risk", "blocker", ("Blocked", "T4")), ("Active", "blocker", ("Blocked", "T5")),
    ("Blocked", "progress", ("Active", "T6")), ("Active", "postponement", ("Delayed", "T7")),
    ("Delayed", "progress", ("Active", "T8")), ("Blocked", "postponement", ("Delayed", "T9")),
    ("At Risk", "postponement", ("Delayed", "T10")), ("Active", "completion", ("Completed", "T11")),
    ("Delayed", "completion", ("Completed", "T12")), ("Blocked", "change", ("Blocked", "T13")),
    ("Delayed", "cancellation", ("Cancelled", "T14")), ("At Risk", "replacement", ("Superseded", "T15")),
])
def test_permitted_transitions(current, update, expected):
    assert status_engine.transition(current, update) == expected


@pytest.mark.parametrize("current,update", [
    ("Blocked", "completion"), ("At Risk", "completion"), ("Completed", "blocker"),
    ("Cancelled", "progress"), ("Superseded", "change"), ("Delayed", "blocker"),
])
def test_unlisted_and_final_transitions_are_not_applied(current, update):
    with pytest.raises(status_engine.TransitionNotAllowed):
        status_engine.transition(current, update)


def test_overdue_is_a_flag_not_a_status():
    today = date(2026, 12, 13)
    assert status_engine.is_overdue("2026-12-12", "Active", today)
    assert status_engine.is_overdue("2026-12-12", "Delayed", today)
    assert not status_engine.is_overdue("2026-12-12", "Completed", today)
    assert not status_engine.is_overdue("2026-12-13", "Active", today)
    assert not status_engine.is_overdue(None, "Active", today)


@pytest.mark.parametrize("text,expected", [
    ("Let's ship it next Friday", "2026-12-18"),   # meeting on Sunday 13 Dec 2026
    ("Done by Wednesday", "2026-12-16"),
    ("I'll have it tomorrow", "2026-12-14"),
    ("by the end of the month", "2026-12-31"),
    ("in two weeks", "2026-12-27"),
    ("on 5 January", "2027-01-05"),
    ("due December 20", "2026-12-20"),
    ("2027-02-01 is the date", "2027-02-01"),
])
def test_relative_deadlines_become_calendar_dates(text, expected):
    assert resolve_deadline(text, "2026-12-13")[0] == expected


def test_unclear_deadline_is_flagged_not_guessed():
    value, phrase, unclear = resolve_deadline("We'll do it after the release", "2026-12-13")
    assert value is None and unclear and phrase == "after the release"
    assert resolve_deadline("We chose Postgres", "2026-12-13") == (None, None, False)


def test_owner_names_are_fuzzy_matched_only_when_reliable():
    people = ["Sara Khan", "Ahmed Ali"]
    assert pipeline.match_person("sara khan", people) == "Sara Khan"
    assert pipeline.match_person("Ahmed", people) == "Ahmed Ali"
    assert pipeline.match_person("Sarah Khan", people) == "Sara Khan"
    assert pipeline.match_person("Bilal", people) is None
    assert pipeline.match_person("we", people) is None


# ----- Helpers -------------------------------------------------------------------------

def import_meeting(client, project_id, text, title="Planning", meeting_date="2026-12-01", participants=""):
    response = client.post("/api/meetings/import", data={
        "project_id": project_id, "title": title, "meeting_date": meeting_date, "participants": participants,
    }, files={"file": ("meeting.txt", text.encode(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()


def run_queued(store, settings=SETTINGS):
    summaries = []
    while (job := store.claim_extraction_job()):
        summaries.append(pipeline.process_meeting(store, job, store.get_settings(settings), "http://127.0.0.1:11434"))
    return summaries


def stub_extraction(monkeypatch, by_text):
    """Return canned extraction output for chunks containing a key phrase."""
    calls = []

    def fake(segments, base_url, model, timeout, num_ctx, meeting_date, verify=False, verify_model=None):
        calls.append([item["id"] for item in segments])
        for phrase, decisions in by_text.items():
            if any(phrase in item["text"] for item in segments):
                return {"decisions": decisions(segments) if callable(decisions) else decisions,
                        "model": model, "source": "local-llm"}
        return {"decisions": [], "model": model, "source": "local-llm"}

    monkeypatch.setattr(pipeline, "extract_decisions", fake)
    return calls


MEETING_ONE = """[00:00:01] Sara Manager: We decided to migrate the reporting database to Postgres.
[00:00:05] Ahmed Member: I'll handle the migration and finish it by next Friday.
[00:00:09] Sara Manager: The dashboard launch depends on the migration.
[00:00:12] Sara Manager: We will launch the new dashboard after the migration.
"""


def extraction_output(segments):
    return [
        {"text": "Migrate the reporting database to Postgres", "evidence_segment_ids": [0, 1],
         "owner": None, "deadline": None, "reason": "Better reporting performance",
         "tasks": [{"title": "Run the migration scripts", "evidence_segment_id": 1, "assignee": "Ahmed",
                    "due_date": None}], "dependencies": []},
        {"text": "Launch the new dashboard", "evidence_segment_ids": [3], "owner": "Sara",
         "deadline": None, "reason": None, "tasks": [],
         "dependencies": [{"target": "migrate the reporting database", "evidence_segment_id": 2},
                          {"target": "Security sign-off", "evidence_segment_id": 2}]},
    ]


def processed_project(team, monkeypatch):
    manager, member, outsider, project_id = team
    stub_extraction(monkeypatch, {"decided to migrate": extraction_output})
    meeting = import_meeting(manager, project_id, MEETING_ONE, "Kick-off", "2026-12-13",
                             "Sara Manager, Ahmed Member")
    run_queued(manager.app.state.store)
    return meeting


# ----- UC-05 extraction ----------------------------------------------------------------

def test_extraction_saves_active_decisions_with_rules_tasks_and_dependencies(team, monkeypatch):
    manager, member, outsider, project_id = team
    meeting = processed_project(team, monkeypatch)
    detail = manager.get(f"/api/meetings/{meeting['id']}").json()
    assert detail["pipeline"] == "processed" and detail["pipeline_label"] == "Processed"
    assert detail["linking_summary"]["decisions"] == 2
    decisions = {item["text"]: item for item in manager.get(f"/api/meetings/{meeting['id']}/decisions").json()}
    migrate = decisions["Migrate the reporting database to Postgres"]
    # First-person commitment rule: the speaker who says "I'll handle" owns it, and is a member.
    assert migrate["owner"] == "Ahmed Member" and migrate["owner_user_id"] == member.user["id"]
    assert migrate["owner_flag"] is None and migrate["status"] == "Active" and migrate["source"] == "extracted"
    assert migrate["deadline"] == "2026-12-18"           # "next Friday" from the meeting date
    assert migrate["evidence_text"].startswith("We decided")
    history = manager.get(f"/api/decisions/{migrate['id']}/history").json()["history"]
    assert history[0]["change_type"] == "created" and history[0]["reason"].startswith("T1")
    launch = decisions["Launch the new dashboard"]
    assert launch["owner"] == "Sara Manager" and launch["owner_flag"] == "low_confidence"
    tasks = manager.get(f"/api/meetings/{meeting['id']}/tasks").json()
    assert tasks[0]["source"] == "Meeting Extracted" and tasks[0]["assignee_user_id"] == member.user["id"]
    assert tasks[0]["decision_id"] == migrate["id"]
    graph = manager.get(f"/api/projects/{project_id}/graph").json()
    depends = [edge for edge in graph["edges"] if edge["type"] == "DEPENDS_ON"]
    assert {edge["target"] for edge in depends} == {f"decision:{migrate['id']}", "dependency:security sign-off"}
    review = manager.get(f"/api/projects/{project_id}/review").json()
    assert [item["review_type"] for item in review] == ["uncertain_owner"]
    # The member receives an in-app notification for the extracted task.
    assert member.get(f"/api/alerts/unread?project_id={project_id}").json()["unread"] == 1


def test_invalid_model_output_is_retried_twice_then_queued_for_review(team, monkeypatch):
    manager, member, outsider, project_id = team
    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        raise InvalidModelOutput("schema mismatch")
    monkeypatch.setattr(pipeline, "extract_decisions", broken)
    meeting = import_meeting(manager, project_id, MEETING_ONE)
    run_queued(manager.app.state.store)
    assert len(calls) == 3
    review = manager.get(f"/api/projects/{project_id}/review").json()
    assert review[0]["review_type"] == "invalid_model_output" and review[0]["meeting_id"] == meeting["id"]
    assert manager.get(f"/api/meetings/{meeting['id']}").json()["pipeline"] == "processed"
    # Accepting re-queues the meeting for extraction.
    stub_extraction(monkeypatch, {"decided to migrate": extraction_output})
    assert manager.post(f"/api/review/{review[0]['id']}/resolve", json={"action": "accept"}).status_code == 200
    run_queued(manager.app.state.store)
    assert len(manager.get(f"/api/meetings/{meeting['id']}/decisions").json()) == 2


def test_re_running_extraction_does_not_duplicate_decisions(team, monkeypatch):
    manager, member, outsider, project_id = team
    meeting = processed_project(team, monkeypatch)
    assert manager.post(f"/api/meetings/{meeting['id']}/extract").status_code == 202
    run_queued(manager.app.state.store)
    assert len(manager.get(f"/api/meetings/{meeting['id']}/decisions").json()) == 2


def test_extraction_needs_a_manager_and_stays_local(team, monkeypatch):
    manager, member, outsider, project_id = team
    meeting = import_meeting(manager, project_id, MEETING_ONE)
    store = manager.app.state.store
    store.set_pipeline(meeting["id"], "processed")
    assert member.post(f"/api/meetings/{meeting['id']}/extract").status_code == 403
    assert outsider.post(f"/api/meetings/{meeting['id']}/extract").status_code == 404
    with pytest.raises(ValueError):
        pipeline.extract_decisions = pipeline.extract_decisions  # keep reference stable
        from backend.app.extraction import extract_decisions
        extract_decisions([{"id": 0, "text": "x"}], "http://example.com:11434", "m")


# ----- UC-04 speaker mapping ------------------------------------------------------------

def test_save_mapping_requires_every_label_named_or_unknown_then_starts_extraction(team):
    manager, member, outsider, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    store = manager.app.state.store
    store.update(meeting_id, pipeline="awaiting_mapping")
    assert manager.get(f"/api/meetings/{meeting_id}").json()["pipeline_label"] == "Awaiting Speaker Mapping"
    manager.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_00", json={"member_user_id": member.user["id"]})
    missing = manager.post(f"/api/meetings/{meeting_id}/speakers/confirm", json={})
    assert missing.status_code == 422 and "SPEAKER_01" in missing.json()["detail"]
    assert member.post(f"/api/meetings/{meeting_id}/speakers/confirm", json={}).status_code == 403
    saved = manager.post(f"/api/meetings/{meeting_id}/speakers/confirm", json={"unknown_ids": ["SPEAKER_01"]})
    assert saved.status_code == 200
    assert saved.json()["pipeline_label"] == "Processing Decisions" and saved.json()["mapping_saved_at"]
    names = {item["speaker_id"]: item["name"] for item in manager.get(f"/api/meetings/{meeting_id}/speakers").json()}
    assert names == {"SPEAKER_00": "Ahmed Member", "SPEAKER_01": "Unknown"}


def test_upload_records_date_participants_and_accepts_txt_through_upload(team):
    manager, member, outsider, project_id = team
    from backend.tests.test_api import wav_bytes
    audio = manager.post("/api/meetings", data={"project_id": project_id, "meeting_date": "2026-12-10",
                                                "participants": "Sara, Ahmed\nOmar"},
                         files={"file": ("m.wav", wav_bytes(), "audio/wav")}).json()
    assert audio["meeting_date"] == "2026-12-10" and audio["participants"] == ["Sara", "Ahmed", "Omar"]
    assert audio["pipeline_label"] == "Queued"
    text = manager.post("/api/meetings", data={"project_id": project_id},
                        files={"file": ("notes.txt", b"Sara: We ship Friday.", "text/plain")})
    assert text.json()["source_type"] == "text"
    bad = manager.post("/api/meetings", data={"project_id": project_id, "meeting_date": "13/12/2026"},
                       files={"file": ("m.wav", wav_bytes(), "audio/wav")})
    assert bad.status_code == 422


def test_worker_moves_diarized_meetings_to_mapping_and_retries_failed_gpu_on_cpu(tmp_path):
    from backend.app.store import Store
    from backend.app.worker import process_job
    from backend.tests.test_api import wav_bytes
    store = Store(tmp_path / "db.sqlite")
    (tmp_path / "uploads").mkdir()
    (tmp_path / "audio").mkdir()
    meeting = store.create("33333333-3333-3333-3333-333333333333", "m", "m.wav", 1, "base.en")
    (tmp_path / "uploads" / meeting["id"]).write_bytes(wav_bytes())

    class Gpu:
        device = "cuda"

        def transcribe(self, *args):
            raise RuntimeError("CUDA out of memory")

    class Cpu:
        device = "cpu"
        diarization_enabled = True
        diarization_backend = "stub"

        def transcribe(self, path, model, progress):
            return [{"id": 0, "start": 0.0, "end": 1.0, "text": "Hello."}]

        def diarize(self, path, segments, count, progress=None):
            return [{**item, "speaker_id": "SPEAKER_00"} for item in segments]

    process_job(store, store.claim(), tmp_path, Gpu(), lambda: Cpu())
    saved = store.get(meeting["id"])
    assert saved["status"] == "completed" and saved["fallback_device"] == "cpu"
    assert saved["pipeline"] == "awaiting_mapping"


# ----- UC-06/07 linking and status inference -----------------------------------------

MEETING_TWO = """[00:00:01] Ahmed Member: The DBA might not be available next week for the Postgres migration.
[00:00:06] Sara Manager: Okay, let's keep an eye on it.
"""


def stub_verifier(monkeypatch, update_type="risk", confidence=0.9, new_deadline=None):
    def fake(statement, context, candidates, base_url, model, meeting_date=None, timeout=120):
        if "DBA" in statement["text"] or "migration" in statement["text"].lower():
            index = next(i for i, item in enumerate(candidates) if "Postgres" in item["text"])
            return {"candidate": index, "update_type": update_type, "confidence": confidence,
                    "new_deadline": new_deadline, "explanation": "stub"}
        return {"candidate": -1, "update_type": "no_relation", "confidence": 0.9, "new_deadline": None,
                "explanation": "stub"}
    monkeypatch.setattr(pipeline, "verify_with_model", fake)


def decision_named(client, project_id, prefix):
    return next(item for item in client.get(f"/api/projects/{project_id}/decisions").json()
                if item["text"].startswith(prefix))


def test_later_statement_changes_status_with_evidence_history_and_alerts(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    stub_verifier(monkeypatch, "risk", 0.92)
    second = import_meeting(manager, project_id, MEETING_TWO, "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    migrate = decision_named(manager, project_id, "Migrate")
    assert migrate["status"] == "At Risk"
    detail = manager.get(f"/api/decisions/{migrate['id']}").json()
    last = detail["history"][-1]
    assert last["previous_status"] == "Active" and last["new_status"] == "At Risk"
    assert last["reason"].startswith("T2") and last["confidence"] == 0.92
    assert last["quote"].startswith("The DBA") and last["meeting_title"] == "Week 2"
    assert any(item["evidence_type"] == "risk" and item["meeting_id"] == second["id"] for item in detail["evidence"])
    alerts = member.get(f"/api/projects/{project_id}/alerts").json()
    assert any(item["alert_type"] == "At Risk" and item["decision_id"] == migrate["id"] for item in alerts)
    summary = manager.get(f"/api/meetings/{second['id']}").json()["linking_summary"]["linking"]
    assert summary["applied"] == 1 and summary["verifier"] == "stub-model"


def test_low_confidence_and_disallowed_links_go_to_review(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    stub_verifier(monkeypatch, "completion", 0.5)
    import_meeting(manager, project_id, MEETING_TWO, "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    assert decision_named(manager, project_id, "Migrate")["status"] == "Active"
    items = manager.get(f"/api/projects/{project_id}/review").json()
    link = next(item for item in items if item["review_type"] == "low_confidence_link")
    assert link["suggested_status"] == "Completed" and link["confidence"] == 0.5
    assert link["statement"].startswith("The DBA")

    # A Blocked decision cannot become Completed automatically (unlisted transition).
    migrate = decision_named(manager, project_id, "Migrate")
    manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Blocked", "change_reason": "DBA left"})
    stub_verifier(monkeypatch, "completion", 0.95)
    import_meeting(manager, project_id, MEETING_TWO, "Week 3", "2026-12-27")
    run_queued(manager.app.state.store)
    assert decision_named(manager, project_id, "Migrate")["status"] == "Blocked"
    types = [item["review_type"] for item in manager.get(f"/api/projects/{project_id}/review").json()]
    assert "disallowed_transition" in types


def test_keyword_baseline_is_used_when_the_model_is_down_and_always_reviewed(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)

    def down(*args, **kwargs):
        raise LocalModelUnavailable("down")
    monkeypatch.setattr(pipeline, "verify_with_model", down)
    second = import_meeting(manager, project_id, MEETING_TWO, "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    assert decision_named(manager, project_id, "Migrate")["status"] == "Active"
    item = next(i for i in manager.get(f"/api/projects/{project_id}/review").json()
                if i["review_type"] == "low_confidence_link")
    assert item["confidence"] is None and item["suggestion"]["update_type"] == "risk"
    linking = manager.get(f"/api/meetings/{second['id']}").json()["linking_summary"]["linking"]
    assert linking["verifier"].startswith("keyword rules")


def test_blocked_upstream_propagates_derived_risk_and_recovery_clears_it(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    migrate = decision_named(manager, project_id, "Migrate")
    launch = decision_named(manager, project_id, "Launch")
    assert manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Blocked"}).status_code == 422  # reason needed
    assert manager.patch(f"/api/decisions/{migrate['id']}",
                         json={"status": "Blocked", "change_reason": "DBA unavailable"}).status_code == 200
    launch = decision_named(manager, project_id, "Launch")
    assert launch["status"] == "Active" and launch["effective_status"] == "At Risk" and launch["derived"]
    assert launch["derived_causes"][0]["upstream_decision_id"] == migrate["id"]
    alerts = manager.get(f"/api/projects/{project_id}/alerts").json()
    assert any(item["derived"] and item["decision_id"] == launch["id"] for item in alerts)
    dashboard = manager.get(f"/api/projects/{project_id}/dashboard").json()
    assert dashboard["counts"]["Blocked"] == 1 and dashboard["counts"]["At Risk"] == 1
    assert dashboard["derived_at_risk"] == 1
    impact = manager.get(f"/api/projects/{project_id}/graph?decision_id={migrate['id']}").json()["impact"]
    assert impact["decision_ids"] == [f"decision:{launch['id']}"]
    manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Active", "change_reason": "DBA back"})
    launch = decision_named(manager, project_id, "Launch")
    assert launch["effective_status"] == "Active" and not launch["derived"]


def test_ai_update_conflicting_with_later_manual_change_is_reviewed_first(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    migrate = decision_named(manager, project_id, "Migrate")
    manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Delayed", "change_reason": "Moved"})
    stub_verifier(monkeypatch, "progress", 0.95)
    # Notes of a same-day meeting imported after the manager's manual change.
    import_meeting(manager, project_id, MEETING_TWO, "Notes", "2026-12-13")
    run_queued(manager.app.state.store)
    assert decision_named(manager, project_id, "Migrate")["status"] == "Delayed"
    assert "manual_conflict" in [item["review_type"] for item in manager.get(f"/api/projects/{project_id}/review").json()]


def test_replacement_supersedes_and_asks_before_relinking_dependants(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    stub_verifier(monkeypatch, "replacement", 0.95)
    import_meeting(manager, project_id,
                   "[00:00:01] Sara Manager: We will use MySQL instead of the Postgres migration.\n", "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    migrate = decision_named(manager, project_id, "Migrate")
    assert migrate["status"] == "Superseded" and migrate["replacement_id"]
    replacement = manager.get(f"/api/decisions/{migrate['replacement_id']}").json()["decision"]
    assert replacement["status"] == "Active" and "MySQL" in replacement["text"]
    relink = next(item for item in manager.get(f"/api/projects/{project_id}/review").json()
                  if item["review_type"] == "relink_dependants")
    assert manager.post(f"/api/review/{relink['id']}/resolve", json={"action": "accept"}).status_code == 200
    deps = manager.get(f"/api/projects/{project_id}/dependencies").json()
    assert [(d["upstream_decision_id"]) for d in deps] == [replacement["id"]]


def test_tasks_mentioned_later_are_linked_not_duplicated(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    task = manager.get(f"/api/projects/{project_id}/tasks").json()[0]

    def fake(statement, context, candidates, base_url, model, meeting_date=None, timeout=120):
        index = next((i for i, item in enumerate(candidates) if item["kind"] == "task"), -1)
        return {"candidate": index, "update_type": "completion", "confidence": 0.9, "new_deadline": None,
                "explanation": "stub"}
    monkeypatch.setattr(pipeline, "verify_with_model", fake)
    second = import_meeting(manager, project_id,
                            "[00:00:01] Ahmed Member: The migration scripts have been run and are finished.\n",
                            "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    tasks = manager.get(f"/api/projects/{project_id}/tasks").json()
    assert len(tasks) == 1 and second["id"] in tasks[0]["meeting_ids"] and tasks[0]["status"] == "To Do"
    detail = manager.get(f"/api/tasks/{task['id']}").json()
    assert any(item["meeting_id"] == second["id"] for item in detail["evidence"])
    item = next(i for i in manager.get(f"/api/projects/{project_id}/review").json() if i["review_type"] == "task_update")
    manager.post(f"/api/review/{item['id']}/resolve", json={"action": "accept"})
    assert manager.get(f"/api/tasks/{task['id']}").json()["task"]["status"] == "Completed"
    # REQ-56: completing a task never completes its parent decision.
    assert decision_named(manager, project_id, "Migrate")["status"] == "Active"


# ----- UC-08 review queue -------------------------------------------------------------

def test_review_resolution_is_manager_only_first_wins_and_detects_outdated_items(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    stub_verifier(monkeypatch, "risk", 0.4)
    import_meeting(manager, project_id, MEETING_TWO, "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    item = next(i for i in manager.get(f"/api/projects/{project_id}/review").json()
                if i["review_type"] == "low_confidence_link")
    detail = manager.get(f"/api/review/{item['id']}").json()
    assert detail["context"][0]["text"].startswith("The DBA") and detail["context"][0]["speaker"] == "Ahmed Member" and detail["decision"]["status"] == "Active"
    assert member.post(f"/api/review/{item['id']}/resolve", json={"action": "accept"}).status_code == 403
    assert outsider.get(f"/api/review/{item['id']}").status_code == 404
    accepted = manager.post(f"/api/review/{item['id']}/resolve", json={"action": "accept", "note": "Confirmed"})
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    assert manager.post(f"/api/review/{item['id']}/resolve", json={"action": "reject"}).status_code == 409
    assert decision_named(manager, project_id, "Migrate")["status"] == "At Risk"

    owner_item = next(i for i in manager.get(f"/api/projects/{project_id}/review").json()
                      if i["review_type"] == "uncertain_owner")
    launch = decision_named(manager, project_id, "Launch")
    manager.patch(f"/api/decisions/{launch['id']}", json={"reason": "Edited after the suggestion"})
    assert next(i for i in manager.get(f"/api/projects/{project_id}/review").json()
                if i["id"] == owner_item["id"])["outdated"]
    manager.post(f"/api/review/{owner_item['id']}/resolve", json={"action": "reject"})
    assert decision_named(manager, project_id, "Launch")["owner"] == "Unassigned"


# ----- UC-07/REQ-23 manual decision editing --------------------------------------------

def test_manual_edits_keep_history_and_final_states_reopen_only_with_reason(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    migrate = decision_named(manager, project_id, "Migrate")
    assert member.patch(f"/api/decisions/{migrate['id']}", json={"text": "x"}).status_code == 403
    manager.patch(f"/api/decisions/{migrate['id']}", json={"text": "Migrate reporting to Postgres 17",
                                                           "change_reason": "Version agreed"})
    manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Completed", "change_reason": "Done in demo"})
    assert manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Active"}).status_code == 422
    reopened = manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Active", "change_reason": "Bug found"})
    assert reopened.status_code == 200 and reopened.json()["status"] == "Active"
    history = manager.get(f"/api/decisions/{migrate['id']}/history").json()["history"]
    assert [row["change_type"] for row in history] == ["created", "text", "status", "status"]
    assert history[-1]["reason"] == "Bug found" and history[-1]["previous_status"] == "Completed"
    bad = manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Superseded", "change_reason": "x"})
    assert bad.status_code == 422
    assert manager.delete(f"/api/decisions/{migrate['id']}?reason=Duplicate").status_code == 204
    assert manager.get(f"/api/decisions/{migrate['id']}").status_code == 404
    audit = manager.get(f"/api/projects/{project_id}/audit").json()
    assert any(row["action"] == "deleted" and row["entity_id"] == migrate["id"] for row in audit)


# ----- UC-11 dashboard, search and filters ---------------------------------------------

def test_dashboard_search_and_combined_filters(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    migrate = decision_named(manager, project_id, "Migrate")
    past = (date.today() - timedelta(days=2)).isoformat()
    manager.patch(f"/api/decisions/{migrate['id']}", json={"deadline": past})
    dashboard = manager.get(f"/api/projects/{project_id}/dashboard").json()
    assert dashboard["total"] == 2 and dashboard["overdue"] == 1 and dashboard["counts"]["Active"] == 2
    assert dashboard["open_review_items"] == 1
    url = f"/api/projects/{project_id}/decisions"
    assert [d["id"] for d in manager.get(url, params={"q": "performance"}).json()] == [migrate["id"]]  # reason text
    assert [d["id"] for d in manager.get(url, params={"q": "decided migrate"}).json()] == [migrate["id"]]  # evidence
    assert [d["id"] for d in manager.get(url, params={"status": "Overdue"}).json()] == [migrate["id"]]
    assert [d["id"] for d in manager.get(url, params={"owner": member.user["id"], "status": "Active"}).json()] == [migrate["id"]]
    assert manager.get(url, params={"owner": member.user["id"], "status": "Blocked"}).json() == []
    assert [d["id"] for d in manager.get(url, params={"date_from": past, "date_to": past}).json()] == [migrate["id"]]
    assert outsider.get(url).status_code == 404
    alerts = manager.get(f"/api/projects/{project_id}/alerts").json()
    assert any(item["alert_type"] == "Overdue" for item in alerts)


# ----- UC-10 alerts ---------------------------------------------------------------------

def test_alerts_have_unread_counts_mark_read_and_suppress_duplicates(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    store = manager.app.state.store
    migrate = decision_named(manager, project_id, "Migrate")
    manager.patch(f"/api/decisions/{migrate['id']}", json={"status": "Blocked", "change_reason": "DBA left"})
    before = manager.get(f"/api/alerts/unread?project_id={project_id}").json()["unread"]
    assert store.raise_alert(project_id, "Blocked", "Decision is now Blocked.", [manager.user["id"]],
                             decision_id=migrate["id"]) == 0
    assert store.raise_alert(project_id, "Blocked", "Blocked (manual): DBA left", [manager.user["id"]],
                             decision_id=migrate["id"]) == 0
    assert manager.get(f"/api/alerts/unread?project_id={project_id}").json()["unread"] == before
    alert = manager.get(f"/api/projects/{project_id}/alerts").json()[0]
    assert member.post(f"/api/alerts/{alert['id']}/read").status_code == 404
    assert manager.post(f"/api/alerts/{alert['id']}/read").status_code == 200
    assert manager.get(f"/api/alerts/unread?project_id={project_id}").json()["unread"] == before - 1
    manager.post(f"/api/projects/{project_id}/alerts/read-all")
    assert manager.get(f"/api/alerts/unread?project_id={project_id}").json()["unread"] == 0
    assert pipeline.check_all_overdue(store) == 0


# ----- UC-13 task management -------------------------------------------------------------

def test_standalone_tasks_link_to_several_meetings_with_history(team, monkeypatch):
    manager, member, outsider, project_id = team
    first = processed_project(team, monkeypatch)
    second = import_meeting(manager, project_id, MEETING_TWO, "Week 2", "2026-12-20")
    migrate = decision_named(manager, project_id, "Migrate")
    created = member.post(f"/api/projects/{project_id}/tasks", json={
        "title": "Write the rollback plan", "assignee_user_id": member.user["id"], "decision_id": migrate["id"],
    })
    assert created.status_code == 201 and created.json()["meeting_ids"] == [] and created.json()["source"] == "Manual"
    task = created.json()
    assert member.post(f"/api/tasks/{task['id']}/meetings/{first['id']}").status_code == 201
    assert member.post(f"/api/tasks/{task['id']}/meetings/{second['id']}").json()["meeting_ids"] == [first["id"], second["id"]]
    assert task["id"] in [item["id"] for item in member.get(f"/api/meetings/{second['id']}/tasks").json()]
    other = manager.post(f"/api/projects/{project_id}/tasks", json={"title": "Manager's", "assignee": "Contractor"}).json()
    assert member.patch(f"/api/tasks/{other['id']}", json={"status": "Completed"}).status_code == 403
    assert member.post(f"/api/tasks/{other['id']}/meetings/{first['id']}").status_code == 403
    member.patch(f"/api/tasks/{task['id']}", json={"status": "Completed", "change_reason": "Reviewed with DBA"})
    detail = member.get(f"/api/tasks/{task['id']}").json()
    assert [row["action"] for row in detail["history"]] == ["created", "linked_meeting", "linked_meeting", "updated"]
    assert detail["history"][-1]["reason"] == "Reviewed with DBA" and detail["decision"]["id"] == migrate["id"]
    assert decision_named(manager, project_id, "Migrate")["status"] == "Active"
    # Linked tasks survive deletion of one meeting; the history makes deletion an archive.
    assert manager.delete(f"/api/meetings/{second['id']}").status_code == 204
    assert member.get(f"/api/tasks/{task['id']}").json()["task"]["meeting_ids"] == [first["id"]]
    assert manager.delete(f"/api/tasks/{task['id']}").status_code == 204
    assert member.get(f"/api/tasks/{task['id']}").status_code == 404
    with sqlite3.connect(manager.app.state.store.path) as db:
        assert db.execute("SELECT archived_at FROM tasks WHERE id=?", (task["id"],)).fetchone()[0]
    assert outsider.post(f"/api/projects/{project_id}/tasks", json={"title": "x"}).status_code == 404
    assert manager.post(f"/api/projects/{project_id}/tasks",
                        json={"title": "x", "meeting_ids": ["00000000-0000-0000-0000-000000000000"]}).status_code == 422


# ----- UC-14 settings and UC-15 backups --------------------------------------------------

def test_only_administrators_change_settings_with_validation(team, monkeypatch):
    manager, member, outsider, project_id = team
    from backend.app import routes_tracking
    assert manager.get("/api/auth/me").json()["is_admin"] is True   # first account
    assert member.get("/api/admin/settings").status_code == 403
    monkeypatch.setattr(routes_tracking, "ollama_models", lambda url: ["qwen2.5:1.5b", "decisiontrail-extract-iter1:latest"])
    loads = []
    monkeypatch.setattr(routes_tracking, "ollama_load", lambda url, model: loads.append(model))
    settings = manager.get("/api/admin/settings").json()
    assert settings["installed"]["ollama"] == ["qwen2.5:1.5b", "decisiontrail-extract-iter1:latest"]
    assert manager.put("/api/admin/settings", json={"confidence_threshold": 1.5}).json()["detail"] == \
        "Threshold must be between 0 and 1."
    assert manager.put("/api/admin/settings", json={"extraction_model": "llama3:70b"}).json()["detail"] == \
        "Model not found on the server."
    assert manager.put("/api/admin/settings", json={"whisper_model": "large-v3"}).status_code == 422
    saved = manager.put("/api/admin/settings", json={"extraction_model": "decisiontrail-extract-iter1",
                                                     "confidence_threshold": 0.8})
    assert saved.status_code == 200 and loads == ["decisiontrail-extract-iter1"]
    assert saved.json()["settings"]["extraction_model"] == "decisiontrail-extract-iter1"
    assert saved.json()["settings"]["verifier_model"] == "decisiontrail-extract-iter1"
    assert saved.json()["settings"]["verify_extraction"] is False

    def fail(url, model):
        raise LocalModelUnavailable("out of memory")
    monkeypatch.setattr(routes_tracking, "ollama_load", fail)
    failed = manager.put("/api/admin/settings", json={"extraction_model": "qwen2.5:1.5b"})
    assert failed.json()["detail"] == "Could not load the selected model; previous settings restored."
    assert manager.get("/api/admin/settings").json()["settings"]["extraction_model"] == "decisiontrail-extract-iter1"
    audit = manager.get("/api/admin/audit").json()
    assert audit[0]["entity_type"] == "settings" and audit[0]["new"]["confidence_threshold"] == 0.8
    assert manager.put("/api/admin/settings", json={"verify_extraction": True}).json()["settings"]["verify_extraction"] is True
    users = manager.patch(f"/api/admin/users/{member.user['id']}", json={"is_admin": True}).json()
    assert [u["is_admin"] for u in users if u["id"] == member.user["id"]] == [True]


def test_backup_and_restore_with_maintenance_and_rollback(team, monkeypatch):
    manager, member, outsider, project_id = team
    meeting = import_meeting(manager, project_id, MEETING_ONE, "Before backup")
    assert member.post("/api/admin/backups").status_code == 403
    created = manager.post("/api/admin/backups")
    assert created.status_code == 201 and created.json()["status"] == "verified"
    assert created.json()["counts"]["meetings"] == 1
    name = created.json()["name"]
    import_meeting(manager, project_id, MEETING_TWO, "After backup")
    assert len(manager.get(f"/api/meetings?project_id={project_id}").json()) == 2
    assert manager.post(f"/api/admin/backups/{name}/restore", json={"confirm": False}).status_code == 422
    restored = manager.post(f"/api/admin/backups/{name}/restore", json={"confirm": True})
    assert restored.status_code == 200, restored.text
    titles = [m["title"] for m in manager.get(f"/api/meetings?project_id={project_id}").json()]
    assert titles == ["Before backup"]                                    # still signed in after the restore
    assert (manager.app.state.store.path.parent / "uploads" / meeting["id"]).is_file()
    backups = manager.get("/api/admin/backups").json()
    assert any(item["kind"] == "pre-restore" for item in backups["backups"]) and not backups["maintenance"]
    assert any(row["action"] == "restored" for row in manager.get("/api/admin/audit").json())

    from backend.app import backup
    real = backup._replace_folders

    def explode(*args):
        real(*args)
        raise OSError("disk failure")
    monkeypatch.setattr(backup, "_replace_folders", explode)
    import_meeting(manager, project_id, MEETING_TWO, "Kept on failure")
    failed = manager.post(f"/api/admin/backups/{name}/restore", json={"confirm": True})
    assert failed.status_code == 500 and "returned to its previous state" in failed.json()["detail"]
    titles = sorted(m["title"] for m in manager.get(f"/api/meetings?project_id={project_id}").json())
    assert titles == ["Before backup", "Kept on failure"]
    assert not manager.get("/api/admin/backups").json()["maintenance"]


def test_maintenance_mode_blocks_project_requests(team):
    manager, member, outsider, project_id = team
    manager.app.state.store.set_flag("maintenance", True)
    assert member.get(f"/api/meetings?project_id={project_id}").status_code == 503
    assert member.get("/api/auth/me").status_code == 200
    manager.app.state.store.set_flag("maintenance", False)
    assert member.get(f"/api/meetings?project_id={project_id}").status_code == 200


def test_schema_11_upgrade_keeps_existing_decisions_and_tasks(tmp_path):
    from backend.app.store import Store, SCHEMA_VERSION
    path = tmp_path / "decisiontrail.db"
    Store(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO meetings(id,title,filename,created_at,size_bytes,model,project_id,status) "
                   "VALUES ('m','t','f','2026-01-01',1,'x','p','completed')")
        db.execute("INSERT INTO decisions(id,meeting_id,owner_id,text,evidence_segment_id,evidence_text,created_at) "
                   "VALUES ('d','m','u','Ship',0,'We ship','2026-01-01')")
        db.execute("INSERT INTO tasks(id,meeting_id,owner_id,title,created_at,updated_at) VALUES ('t','m','u','Do','x','x')")
        db.execute("UPDATE tasks SET project_id=NULL")
    store = Store(path)
    assert store.list_project_tasks("p")[0]["id"] == "t"
    assert store.get_decision("d")["evidence_start"] is None
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 11
        assert "decisions_v10" not in json.dumps(db.execute("SELECT sql FROM sqlite_master").fetchall())


@pytest.mark.parametrize("text,expected", [
    ("Let's push the migration to the twentieth of March", "2027-03-20"),
    ("The DBA is back on the second of March", "2027-03-02"),
    ("Let's target the twentieth", "2026-12-20"),
    ("We'll add Urdu by mid January", "2027-01-15"),
    ("on the twenty-first of December", "2026-12-21"),
])
def test_spoken_ordinal_dates(text, expected):
    assert resolve_deadline(text, "2026-12-13")[0] == expected


def test_ordinary_ordinals_are_not_dates():
    assert resolve_deadline("Give me a second, the second item is fine", "2026-12-13") == (None, None, False)


def test_completion_without_an_explicit_statement_is_reviewed_not_applied(team, monkeypatch):
    manager, member, outsider, project_id = team
    processed_project(team, monkeypatch)
    stub_verifier(monkeypatch, "completion", 0.97)   # confident, but the statement only mentions availability
    import_meeting(manager, project_id, MEETING_TWO, "Week 2", "2026-12-20")
    run_queued(manager.app.state.store)
    assert decision_named(manager, project_id, "Migrate")["status"] == "Active"
    item = next(i for i in manager.get(f"/api/projects/{project_id}/review").json() if i["review_type"] == "low_confidence_link")
    assert "explicitly" in item["reason"] and item["suggested_status"] == "Completed"
    stub_verifier(monkeypatch, "completion", 0.97)
    import_meeting(manager, project_id,
                   "[00:00:01] Ahmed Member: The Postgres migration is finished and the reporting database is live.\n",
                   "Week 3", "2026-12-27")
    run_queued(manager.app.state.store)
    assert decision_named(manager, project_id, "Migrate")["status"] == "Completed"


# ----- Two-step extraction: decision-line detector, then the language model ---------------

class FakeDetector:
    """Stands in for the ONNX detector: flags fixed line positions."""
    threshold = 0.5

    def __init__(self, spans):
        self._spans = spans
        self.calls = []

    def spans(self, lines, threshold=None):
        self.calls.append((len(lines), threshold))
        return self._spans


def test_detector_spans_limit_what_the_model_reads_and_cites(team, monkeypatch):
    manager, member, outsider, project_id = team
    detector = FakeDetector([(0, 1, 0.92), (3, 3, 0.71)])
    monkeypatch.setattr(pipeline, "load_detector", lambda folder: detector if folder == "detector-folder" else None)
    calls = stub_extraction(monkeypatch, {"decided to migrate": extraction_output})
    meeting = import_meeting(manager, project_id, MEETING_ONE, "Kick-off", "2026-12-13", "Sara Manager, Ahmed Member")
    run_queued(manager.app.state.store, {**SETTINGS, "detector_dir": "detector-folder"})
    # One model call per detected span (with context lines), not per 20-line chunk.
    assert len(calls) == 2 and detector.calls == [(4, None)]
    decisions = sorted(item["text"] for item in manager.get(f"/api/meetings/{meeting['id']}/decisions").json())
    # Each span keeps only the decision that cites its own flagged lines, so nothing is saved twice.
    assert decisions == ["Launch the new dashboard", "Migrate the reporting database to Postgres"]
    summary = manager.get(f"/api/meetings/{meeting['id']}").json()["linking_summary"]
    assert summary["decisions"] == 2


def test_detector_threshold_override_and_switch_off(team, monkeypatch):
    manager, member, outsider, project_id = team
    detector = FakeDetector([(0, 1, 0.9)])
    monkeypatch.setattr(pipeline, "load_detector", lambda folder: detector)
    calls = stub_extraction(monkeypatch, {"decided to migrate": extraction_output})
    import_meeting(manager, project_id, MEETING_ONE, "Kick-off", "2026-12-13")
    run_queued(manager.app.state.store, {**SETTINGS, "detector_dir": "x", "detector_threshold": 0.8})
    assert detector.calls == [(4, 0.8)]
    import_meeting(manager, project_id, MEETING_ONE, "Again", "2026-12-14")
    run_queued(manager.app.state.store, {**SETTINGS, "detector_dir": "x", "use_detector": False})
    assert len(detector.calls) == 1 and len(calls) == 2  # second meeting: one plain 20-line chunk


def test_flagged_lines_without_a_written_decision_become_possible_decisions(team, monkeypatch):
    manager, member, outsider, project_id = team
    monkeypatch.setattr(pipeline, "load_detector", lambda folder: FakeDetector([(3, 3, 0.66)]))
    stub_extraction(monkeypatch, {})  # the language model writes nothing
    meeting = import_meeting(manager, project_id, MEETING_ONE, "Kick-off", "2026-12-13", "Sara Manager, Ahmed Member")
    store = manager.app.state.store
    run_queued(store, {**SETTINGS, "detector_dir": "x"})
    review = manager.get(f"/api/projects/{project_id}/review").json()
    assert [item["review_type"] for item in review] == ["possible_decision"]
    item = review[0]
    assert item["segment_id"] == 3 and item["confidence"] == 0.66
    assert item["suggestion"]["text"].startswith("We will launch the new dashboard")
    # Re-running extraction does not queue the same lines twice.
    assert store.request_extraction(meeting["id"])
    run_queued(store, {**SETTINGS, "detector_dir": "x"})
    assert len(manager.get(f"/api/projects/{project_id}/review").json()) == 1
    # Team members cannot resolve; the manager edits the wording and accepts.
    assert member.post(f"/api/review/{item['id']}/resolve", json={"action": "accept"}).status_code == 403
    assert manager.post(f"/api/review/{item['id']}/resolve",
                        json={"action": "accept", "text": "  "}).json()["detail"] == "Write the decision before accepting."
    accepted = manager.post(f"/api/review/{item['id']}/resolve", json={
        "action": "accept", "text": "Launch the new dashboard after the migration",
        "owner_user_id": member.user["id"], "new_deadline": "2027-01-15"})
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    decision = manager.get(f"/api/meetings/{meeting['id']}/decisions").json()[0]
    assert decision["text"] == "Launch the new dashboard after the migration" and decision["source"] == "review"
    assert decision["owner"] == "Ahmed Member" and decision["deadline"] == "2027-01-15"
    assert decision["evidence_segment_id"] == 3 and decision["status"] == "Active"
