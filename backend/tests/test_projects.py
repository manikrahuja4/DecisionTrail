"""Project workspaces, membership and role-based access (SRS 4.2, UC-02, REQ-6..9, BR-1).

All tests use isolated temporary databases and stub inference; no recordings are used.
"""
import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.tests.test_api import wav_bytes

PASSWORD = "a-long-test-passphrase"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path)


def account(app, name, email):
    client = TestClient(app, headers={"X-DecisionTrail-Request": "1"})
    path = app.state.auth.setup_path
    code = path.read_text() if path.exists() else ""
    response = client.post("/api/auth/register", json={
        "name": name, "email": email, "password": PASSWORD, "setup_code": code,
    })
    assert response.status_code == 201
    client.user = response.json()
    return client


@pytest.fixture
def team(app):
    """A manager's project with one Team Member, plus an outsider."""
    manager = account(app, "Sara Manager", "sara@example.com")
    member = account(app, "Ahmed Member", "ahmed@example.com")
    outsider = account(app, "Omar Outsider", "omar@example.com")
    project = manager.post("/api/projects", json={"name": "Reporting release"}).json()
    assert manager.post(f"/api/projects/{project['id']}/members",
                        json={"email": "ahmed@example.com", "role": "member"}).status_code == 201
    yield manager, member, outsider, project["id"]
    for client in (manager, member, outsider):
        client.close()


def completed_meeting(client, project_id, segments=None):
    meeting = client.post("/api/meetings", data={"project_id": project_id},
                          files={"file": ("meeting.wav", wav_bytes(), "audio/wav")})
    assert meeting.status_code == 202
    meeting_id = meeting.json()["id"]
    client.app.state.store.update(meeting_id, status="completed", segments=segments or [
        {"id": 0, "start": 0.0, "end": 1.0, "text": "We will release on Friday.", "speaker_id": "SPEAKER_00"},
        {"id": 1, "start": 1.0, "end": 2.0, "text": "I will update the tests.", "speaker_id": "SPEAKER_01"},
    ])
    return meeting_id


def test_registration_creates_a_managed_personal_project(app):
    client = account(app, "Owner", "owner@example.com")
    projects = client.get("/api/projects").json()
    assert len(projects) == 1
    assert projects[0]["name"] == "Personal workspace"
    assert projects[0]["role"] == "manager"
    assert projects[0]["member_count"] == 1
    meeting = client.post("/api/meetings", files={"file": ("a.wav", wav_bytes(), "audio/wav")}).json()
    assert meeting["project_id"] == projects[0]["id"]


def test_create_project_records_creator_as_manager_and_validates_name(app):
    client = account(app, "Owner", "owner@example.com")
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    created = client.post("/api/projects", json={"name": " Data platform ", "description": "Migration"})
    assert created.status_code == 201
    project = created.json()
    assert project["name"] == "Data platform" and project["role"] == "manager"
    members = client.get(f"/api/projects/{project['id']}/members").json()
    assert [(m["email"], m["role"]) for m in members] == [("owner@example.com", "manager")]
    renamed = client.patch(f"/api/projects/{project['id']}", json={"name": "Data platform v2"})
    assert renamed.json()["name"] == "Data platform v2"


def test_add_member_by_email_and_visibility(team):
    manager, member, outsider, project_id = team
    missing = manager.post(f"/api/projects/{project_id}/members", json={"email": "nobody@example.com"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "No registered user found with this email."
    duplicate = manager.post(f"/api/projects/{project_id}/members", json={"email": "AHMED@example.com"})
    assert duplicate.status_code == 409

    assert project_id in [p["id"] for p in member.get("/api/projects").json()]
    assert project_id not in [p["id"] for p in outsider.get("/api/projects").json()]
    meeting_id = completed_meeting(manager, project_id)
    assert [m["id"] for m in member.get(f"/api/meetings?project_id={project_id}").json()] == [meeting_id]
    assert member.get(f"/api/meetings/{meeting_id}").json()["viewer_role"] == "member"
    for client in (outsider,):
        assert client.get(f"/api/meetings?project_id={project_id}").status_code == 404
        assert client.get(f"/api/projects/{project_id}/members").status_code == 404
        for suffix in ("", "/audio", "/export", "/decisions", "/tasks", "/speakers"):
            assert client.get(f"/api/meetings/{meeting_id}{suffix}").status_code == 404
        assert client.post("/api/meetings", data={"project_id": project_id},
                           files={"file": ("a.wav", wav_bytes())}).status_code == 404


def test_only_managers_manage_membership(team):
    manager, member, outsider, project_id = team
    url = f"/api/projects/{project_id}/members"
    assert member.post(url, json={"email": "omar@example.com"}).status_code == 403
    assert member.patch(f"{url}/{manager.user['id']}", json={"role": "member"}).status_code == 403
    assert member.delete(f"{url}/{manager.user['id']}").status_code == 403
    assert member.patch(f"/api/projects/{project_id}", json={"name": "Renamed"}).status_code == 403
    assert outsider.post(url, json={"email": "omar@example.com"}).status_code == 404


def test_last_manager_cannot_be_demoted_or_removed(team):
    manager, member, _, project_id = team
    url = f"/api/projects/{project_id}/members"
    demote = manager.patch(f"{url}/{manager.user['id']}", json={"role": "member"})
    assert demote.status_code == 409
    assert demote.json()["detail"] == "A project must have at least one Project Manager."
    assert manager.delete(f"{url}/{manager.user['id']}").status_code == 409

    assert manager.patch(f"{url}/{member.user['id']}", json={"role": "manager"}).json()["role"] == "manager"
    assert manager.patch(f"{url}/{manager.user['id']}", json={"role": "member"}).status_code == 200
    assert member.delete(f"{url}/{manager.user['id']}").status_code == 200
    assert manager.get(f"/api/projects/{project_id}").status_code == 404


def test_team_member_permissions_follow_br1(team):
    manager, member, _, project_id = team
    meeting_id = completed_meeting(manager, project_id)

    # Members view data and create tasks...
    assert member.get(f"/api/meetings/{meeting_id}/tasks").status_code == 200
    own = member.post(f"/api/meetings/{meeting_id}/tasks", json={
        "title": "Update tests", "assignee_user_id": member.user["id"],
    })
    assert own.status_code == 201
    assert own.json()["assignee"] == "Ahmed Member"
    other = member.post(f"/api/meetings/{meeting_id}/tasks", json={
        "title": "Approve release", "assignee_user_id": manager.user["id"],
    }).json()
    # ...edit only tasks assigned to them, and never delete.
    assert member.patch(f"/api/tasks/{own.json()['id']}", json={"status": "In Progress"}).status_code == 200
    assert member.patch(f"/api/tasks/{other['id']}", json={"status": "Completed"}).status_code == 403
    assert member.delete(f"/api/tasks/{own.json()['id']}").status_code == 403
    assert manager.patch(f"/api/tasks/{other['id']}", json={"status": "Completed"}).status_code == 200
    assert manager.delete(f"/api/tasks/{other['id']}").status_code == 204

    # Decisions, extraction, deletion and speaker mapping of others' uploads are manager actions.
    decision = {"text": "Release Friday", "evidence_segment_id": 0}
    assert member.post(f"/api/meetings/{meeting_id}/decisions", json=decision).status_code == 403
    assert member.post(f"/api/meetings/{meeting_id}/extract").status_code == 403
    assert member.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_00", json={"name": "X"}).status_code == 403
    assert member.post(f"/api/meetings/{meeting_id}/retry").status_code == 403
    assert member.delete(f"/api/meetings/{meeting_id}").status_code == 403
    assert manager.post(f"/api/meetings/{meeting_id}/decisions", json=decision).status_code == 201

    # Members may upload and map speakers on their own uploads.
    own_meeting = completed_meeting(member, project_id)
    mapped = member.patch(f"/api/meetings/{own_meeting}/speakers/SPEAKER_00",
                          json={"member_user_id": manager.user["id"]})
    assert mapped.status_code == 200
    assert mapped.json()["name"] == "Sara Manager"
    assert mapped.json()["member_user_id"] == manager.user["id"]
    assert member.delete(f"/api/meetings/{own_meeting}").status_code == 403
    assert manager.delete(f"/api/meetings/{own_meeting}").status_code == 204


def test_assignees_and_owners_must_be_project_members(team):
    manager, _, outsider, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    outsider_id = outsider.user["id"]
    assert manager.post(f"/api/meetings/{meeting_id}/tasks", json={
        "title": "Task", "assignee_user_id": outsider_id,
    }).status_code == 422
    assert manager.post(f"/api/meetings/{meeting_id}/decisions", json={
        "text": "Decision", "evidence_segment_id": 0, "owner_user_id": outsider_id,
    }).status_code == 422
    assert manager.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_00",
                         json={"member_user_id": outsider_id}).status_code == 422
    typed = manager.post(f"/api/meetings/{meeting_id}/tasks", json={"title": "Task", "assignee": "Vendor"})
    assert typed.json()["assignee"] == "Vendor" and typed.json()["assignee_user_id"] is None


def test_removed_member_loses_access_and_work_is_flagged_for_reassignment(team):
    manager, member, _, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    task = manager.post(f"/api/meetings/{meeting_id}/tasks", json={
        "title": "Update tests", "assignee_user_id": member.user["id"],
    }).json()
    decision = manager.post(f"/api/meetings/{meeting_id}/decisions", json={
        "text": "Ahmed owns the test plan", "evidence_segment_id": 1, "owner_user_id": member.user["id"],
    }).json()
    assert decision["owner"] == "Ahmed Member" and decision["needs_reassignment"] == 0

    removed = manager.delete(f"/api/projects/{project_id}/members/{member.user['id']}")
    assert removed.json() == {"flagged_tasks": 1, "flagged_decisions": 1}
    assert member.get(f"/api/meetings/{meeting_id}").status_code == 404
    assert member.patch(f"/api/tasks/{task['id']}", json={"status": "Completed"}).status_code == 404

    kept_task = manager.get(f"/api/meetings/{meeting_id}/tasks").json()[0]
    kept_decision = manager.get(f"/api/meetings/{meeting_id}/decisions").json()[0]
    assert kept_task["assignee"] == "Ahmed Member" and kept_task["needs_reassignment"] == 1
    assert kept_decision["needs_reassignment"] == 1

    # Unchanged assignee cannot be saved: the removed person is no longer a member.
    assert manager.patch(f"/api/tasks/{task['id']}", json={
        "assignee_user_id": member.user["id"],
    }).status_code == 422
    reassigned = manager.patch(f"/api/tasks/{task['id']}", json={"assignee_user_id": manager.user["id"]}).json()
    assert reassigned["assignee"] == "Sara Manager" and reassigned["needs_reassignment"] == 0
    owner = manager.patch(f"/api/decisions/{decision['id']}", json={"owner_user_id": manager.user["id"]}).json()
    assert owner["owner"] == "Sara Manager" and owner["needs_reassignment"] == 0


def test_re_adding_a_member_clears_their_reassignment_flags(team):
    manager, member, _, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    manager.post(f"/api/meetings/{meeting_id}/tasks", json={
        "title": "Update tests", "assignee_user_id": member.user["id"],
    })
    manager.delete(f"/api/projects/{project_id}/members/{member.user['id']}")
    manager.post(f"/api/projects/{project_id}/members", json={"email": "ahmed@example.com"})
    assert manager.get(f"/api/meetings/{meeting_id}/tasks").json()[0]["needs_reassignment"] == 0


def test_member_can_leave_and_decision_update_is_manager_only(team):
    manager, member, _, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    decision = manager.post(f"/api/meetings/{meeting_id}/decisions", json={
        "text": "Release Friday", "evidence_segment_id": 0,
    }).json()
    assert member.patch(f"/api/decisions/{decision['id']}", json={"owner": "Ahmed"}).status_code == 403
    assert member.delete(f"/api/projects/{project_id}/members/{member.user['id']}").status_code == 200
    assert project_id not in [p["id"] for p in member.get("/api/projects").json()]
    assert member.patch(f"/api/decisions/{decision['id']}", json={"owner": "Ahmed"}).status_code == 404


def test_user_without_projects_cannot_upload(app):
    client = account(app, "Owner", "owner@example.com")
    other = account(app, "Other", "other@example.com")
    project_id = client.get("/api/projects").json()[0]["id"]
    client.post(f"/api/projects/{project_id}/members", json={"email": "other@example.com", "role": "manager"})
    assert client.delete(f"/api/projects/{project_id}/members/{client.user['id']}").status_code == 200
    assert client.get("/api/projects").json() == []
    assert client.get("/api/meetings").json() == []
    assert client.post("/api/meetings", files={"file": ("a.wav", wav_bytes())}).status_code == 409
    assert other.get(f"/api/projects/{project_id}").json()["role"] == "manager"


def test_pre_project_meetings_are_migrated_into_a_managed_project(tmp_path):
    app = create_app(tmp_path)
    client = account(app, "Owner", "owner@example.com")
    meeting_id = client.post("/api/meetings", files={"file": ("a.wav", wav_bytes())}).json()["id"]
    with app.state.store.connection() as db:
        db.execute("UPDATE meetings SET project_id=NULL")
        db.execute("DELETE FROM project_members")
        db.execute("DELETE FROM projects")

    restarted = create_app(tmp_path)
    with TestClient(restarted, headers={"X-DecisionTrail-Request": "1"}) as again:
        assert again.post("/api/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).status_code == 200
        projects = again.get("/api/projects").json()
        assert [(p["name"], p["role"], p["meeting_count"]) for p in projects] == [("Personal workspace", "manager", 1)]
        assert again.get(f"/api/meetings/{meeting_id}").status_code == 200
