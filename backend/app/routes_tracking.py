"""Project-wide decision tracking API: dashboard, search, review queue, alerts and
administration (SRS UC-07, UC-08, UC-10, UC-11, UC-14, UC-15).

Every project route checks membership (non-members get 404) and BR-1 roles.
"""
import json
from datetime import date
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, Field

from . import backup as backups
from . import status_engine
from .config import COMPUTE_TYPE, DEVICE
from .extraction import InvalidModelOutput, LocalModelUnavailable, ollama_load, ollama_models
from .graph import derived_risk
from .pipeline import commit_update, notify_status


class ReviewResolve(BaseModel):
    action: Literal["accept", "reject"]
    note: str | None = Field(default=None, max_length=1000)
    # Optional edits before accepting ("edit and accept", REQ-35).
    status: str | None = Field(default=None, max_length=20)
    new_deadline: date | None = None
    owner: str | None = Field(default=None, max_length=80)
    owner_user_id: str | None = Field(default=None, max_length=36)
    task_status: str | None = Field(default=None, max_length=20)
    text: str | None = Field(default=None, max_length=500)  # decision wording for a possible decision


class SettingsUpdate(BaseModel):
    whisper_model: str | None = Field(default=None, min_length=1, max_length=300)
    extraction_model: str | None = Field(default=None, min_length=1, max_length=200)
    verifier_model: str | None = Field(default=None, min_length=1, max_length=200)
    embedding_model: str | None = Field(default=None, max_length=200)
    task_model: str | None = Field(default=None, max_length=200)
    decision_line_model: str | None = Field(default=None, max_length=200)
    decision_line_threshold: float | None = None
    decision_line_review_threshold: float | None = None
    tracking_model: str | None = Field(default=None, max_length=200)
    linking_method: Literal["decision", "statement"] | None = None
    similarity_threshold: float | None = None
    confidence_threshold: float | None = None
    verify_extraction: bool | None = None
    use_detector: bool | None = None
    detector_threshold: float | None = None


class AdminFlag(BaseModel):
    is_admin: bool


class RestoreRequest(BaseModel):
    confirm: bool = False


def effective_status(decision, derived):
    """The status shown to users: direct status, or At Risk (derived) for an Active dependant (REQ-38)."""
    if decision["status"] == "Active" and derived:
        return "At Risk", True
    return decision["status"], False


def whisper_models(models_dir):
    """Faster-whisper models installed in the local cache (no network)."""
    found = []
    for folder in sorted(Path(models_dir).glob("models--*--faster-whisper-*")):
        if any(folder.glob("snapshots/*/model.bin")):
            found.append(folder.name.split("faster-whisper-", 1)[1])
    return found


def whisper_installed(name, models_dir):
    path = Path(name)
    if path.is_absolute():
        return (path / "model.bin").is_file()
    return name in whisper_models(models_dir)


def same_model(name, installed):
    candidates = {name, f"{name}:latest"} if ":" not in name else {name}
    return any(item in candidates for item in installed)


def register_tracking_routes(app, ctx):
    store, auth = ctx.store, ctx.auth
    require_user, require_admin = ctx.require_user, ctx.require_admin

    # ----- Decisions: project list, filters, detail ---------------------------------

    def project_decisions(project_id):
        decisions = store.list_project_decisions_view(project_id)
        pairs = [(item["upstream_decision_id"], item["downstream_decision_id"])
                 for item in store.list_dependencies(project_id)]
        derived = {item["decision_id"]: item["causes"] for item in derived_risk(decisions, pairs)}
        texts = {item["id"]: item["text"] for item in decisions}
        today = date.today()
        result = []
        for item in decisions:
            causes = [{**cause, "upstream_text": texts.get(cause["upstream_decision_id"])}
                      for cause in derived.get(item["id"], [])]
            shown, is_derived = effective_status(item, causes)
            result.append({**item, "derived_causes": causes, "effective_status": shown, "derived": is_derived,
                           "overdue": status_engine.is_overdue(item["deadline"], item["status"], today),
                           "unassigned": (item["owner"] or "Unassigned") == "Unassigned"})
        return result

    def matches(item, q, owner, statuses, date_from, date_to, date_field):
        if q:
            haystack = " ".join(filter(None, [item["text"], item.get("reason"), item.get("evidence_quotes"),
                                              item.get("evidence_text"), item.get("owner")])).lower()
            if not all(word in haystack for word in q.lower().split()):
                return False
        if owner:
            if owner == "Unassigned":
                if not item["unassigned"]:
                    return False
            elif owner not in (item.get("owner_user_id"), item.get("owner")):
                return False
        if statuses:
            ok = False
            for status in statuses:
                if status == "Overdue" and item["overdue"]:
                    ok = True
                elif status == "Unassigned" and item["unassigned"]:
                    ok = True
                elif status == "Derived" and item["derived_causes"]:
                    ok = True
                elif status in (item["status"], item["effective_status"]):
                    ok = True
            if not ok:
                return False
        value = {"deadline": item.get("deadline"), "meeting": item.get("meeting_date"),
                 "updated": (item.get("last_update") or "")[:10]}.get(date_field, item.get("deadline"))
        if (date_from or date_to) and not value:
            return False
        if date_from and value[:10] < date_from.isoformat():
            return False
        if date_to and value[:10] > date_to.isoformat():
            return False
        return True

    @app.get("/api/projects/{project_id}/decisions")
    def list_decisions(project_id: str, q: str = "", owner: str = "", status: str = "",
                       date_from: date | None = None, date_to: date | None = None,
                       date_field: Literal["deadline", "meeting", "updated"] = "deadline",
                       user=Depends(require_user)):
        """Keyword search over text, reason and evidence; owner/status/date filters, combinable (REQ-46, REQ-47)."""
        ctx.project_role(project_id, user)
        statuses = [item.strip() for item in status.split(",") if item.strip()]
        return [item for item in project_decisions(project_id)
                if matches(item, q.strip(), owner.strip(), statuses, date_from, date_to, date_field)]

    @app.get("/api/projects/{project_id}/dashboard")
    def dashboard(project_id: str, user=Depends(require_user)):
        """Status tiles, Overdue, Unassigned, open review items and alerts (REQ-45)."""
        ctx.project_role(project_id, user)
        decisions = project_decisions(project_id)
        counts = {status: 0 for status in status_engine.STATUSES}
        for item in decisions:
            counts[item["effective_status"]] += 1
        meetings = store.list(project_id)
        tasks = store.list_project_tasks(project_id)
        today = date.today().isoformat()
        return {
            "total": len(decisions), "counts": counts,
            "overdue": sum(item["overdue"] for item in decisions),
            "unassigned": sum(item["unassigned"] and item["status"] in status_engine.OPEN_STATUSES for item in decisions),
            "derived_at_risk": sum(item["derived"] for item in decisions),
            "open_review_items": store.open_review_count(project_id),
            "unread_alerts": store.unread_alerts(user["id"], project_id),
            "recent_alerts": store.list_alerts(project_id, user["id"], 6),
            "attention": [item for item in decisions if item["overdue"] or item["effective_status"] in
                          ("At Risk", "Blocked", "Delayed")][:8],
            "recent_decisions": decisions[:8],
            "meetings": {"total": len(meetings),
                         "processing": sum(item["status"] in ("queued", "processing") or
                                           (item.get("pipeline") or "") in ("extraction_queued", "extracting", "linking")
                                           for item in meetings),
                         "awaiting_mapping": sum(item.get("pipeline") == "awaiting_mapping" for item in meetings),
                         "extraction_pending": sum(item.get("pipeline") == "extraction_pending" for item in meetings)},
            "tasks": {"total": len(tasks),
                      "open": sum(task["status"] not in ("Completed", "Cancelled") for task in tasks),
                      "overdue": sum(bool(task["due_date"]) and task["due_date"] < today and
                                     task["status"] not in ("Completed", "Cancelled") for task in tasks),
                      "mine": sum(task["assignee_user_id"] == user["id"] and
                                  task["status"] not in ("Completed", "Cancelled") for task in tasks)},
        }

    @app.get("/api/decisions/{decision_id}")
    def decision_detail(decision_id: str, user=Depends(require_user)):
        """Decision Detail (UC-07): attributes, direct/derived status, timeline, tasks, dependencies."""
        decision, meeting, role = ctx.decision_access(decision_id, user)
        project_id = meeting["project_id"]
        view = next(item for item in project_decisions(project_id) if item["id"] == decision_id)
        texts = {item["id"]: item for item in store.list_project_decisions(project_id)}
        dependencies = store.list_dependencies(project_id)
        meetings = {item["id"]: item for item in store.list(project_id)}
        history = store.decision_history(decision_id)
        for row in history:
            source = meetings.get(row.get("meeting_id")) if row.get("meeting_id") else None
            row["meeting_title"] = source["title"] if source else None
            row["source_type"] = source.get("source_type") if source else None
        return {
            "decision": view, "viewer_role": role, "meeting": {"id": meeting["id"], "title": meeting["title"],
                                                               "source_type": meeting["source_type"]},
            "history": history, "evidence": store.list_evidence(decision_id),
            "tasks": [task for task in store.list_project_tasks(project_id) if task.get("decision_id") == decision_id],
            "upstream": [{"id": item["upstream_decision_id"], "text": texts[item["upstream_decision_id"]]["text"],
                          "status": texts[item["upstream_decision_id"]]["status"], "source_type": item["source_type"]}
                         for item in dependencies if item["downstream_decision_id"] == decision_id
                         and item["upstream_decision_id"] in texts],
            "downstream": [{"id": item["downstream_decision_id"], "text": texts[item["downstream_decision_id"]]["text"],
                            "status": texts[item["downstream_decision_id"]]["status"], "source_type": item["source_type"]}
                           for item in dependencies if item["upstream_decision_id"] == decision_id
                           and item["downstream_decision_id"] in texts],
            "dependency_targets": [item for item in store.list_dependency_targets(project_id)
                                   if item["decision_id"] == decision_id],
            "replacement": texts.get(decision.get("replacement_id")),
            "replaces": [item for item in texts.values() if item.get("replacement_id") == decision_id],
            "review_items": [item for item in store.list_review_items(project_id) if item["decision_id"] == decision_id],
        }

    # ----- Review queue (UC-08) -----------------------------------------------------

    @app.get("/api/projects/{project_id}/review")
    def review_items(project_id: str, status: Literal["open", "accepted", "rejected", "all"] = "open",
                     user=Depends(require_user)):
        ctx.project_role(project_id, user)
        return store.list_review_items(project_id, status)

    def review_access(item_id, user):
        item = store.get_review_item(item_id) if ctx.valid_id(item_id) else None
        if item is None or store.role(item["project_id"], user["id"]) is None:
            raise HTTPException(404, "Review item not found")
        return item, store.role(item["project_id"], user["id"])

    @app.get("/api/review/{item_id}")
    def review_detail(item_id: str, user=Depends(require_user)):
        """The statement in context, the current state and the suggested state (REQ-34)."""
        item, role = review_access(item_id, user)
        context = store.review_context(item["meeting_id"], item["segment_id"]) \
            if item.get("meeting_id") is not None and item.get("segment_id") is not None else []
        decision = store.get_decision(item["decision_id"]) if item.get("decision_id") else None
        return {"item": item, "context": context, "decision": decision, "viewer_role": role,
                "members": store.list_members(item["project_id"])}

    @app.post("/api/review/{item_id}/resolve")
    def resolve_review(item_id: str, data: ReviewResolve, user=Depends(require_user)):
        """Accept (optionally edited) or reject; first resolution wins (REQ-35)."""
        item, role = review_access(item_id, user)
        if role != "manager":
            raise HTTPException(403, "Only a Project Manager can resolve review items.")
        if item["status"] != "open":
            raise HTTPException(409, "This item has already been resolved.")
        note = (data.note or "").strip() or None
        project_id = item["project_id"]
        if data.action == "accept":
            apply_review(item, data, user, note)
        if not store.resolve_review_item(item_id, "accepted" if data.action == "accept" else "rejected", user["id"], note):
            raise HTTPException(409, "This item has already been resolved.")
        if data.action == "reject" and item["review_type"] == "uncertain_owner" and item.get("decision_id"):
            decision = store.get_decision(item["decision_id"])
            if decision and decision.get("owner_flag") in ("low_confidence", "unmatched"):
                store.update_decision(decision["id"], {"owner": "Unassigned", "owner_user_id": None,
                                                       "owner_flag": "vague"}, user["id"],
                                      "Owner suggestion rejected in review")
        return store.get_review_item(item_id) | {"project_id": project_id}

    def apply_review(item, data, user, note):
        project_id = item["project_id"]
        suggestion = item.get("suggestion") or {}
        review_type = item["review_type"]
        reason = f"Accepted in review{': ' + note if note else ''}"
        if review_type in ("low_confidence_link", "disallowed_transition", "manual_conflict"):
            decision = store.get_decision(item["decision_id"]) if item.get("decision_id") else None
            if decision is None:
                raise HTTPException(409, "The decision for this item no longer exists. Reject the item instead.")
            new_status = data.status or item.get("suggested_status") or decision["status"]
            if new_status not in status_engine.STATUSES:
                raise HTTPException(422, "Choose one of the seven decision statuses.")
            context = store.review_context(item["meeting_id"], item["segment_id"], 0, 0) \
                if item.get("meeting_id") is not None else []
            evidence = {"meeting_id": item["meeting_id"], "segment_id": item["segment_id"],
                        "quote": context[0]["text"] if context else item.get("statement") or "",
                        "start": context[0]["start"] if context else None, "end": item.get("statement_end"),
                        "speaker_id": context[0]["speaker"] if context else None} if context else None
            update_type = suggestion.get("update_type") or "change"
            deadline = data.new_deadline.isoformat() if data.new_deadline else suggestion.get("new_deadline")
            if update_type == "replacement" and new_status == "Superseded" and evidence:
                commit_update(store, project_id, decision, "Superseded", "T15", "replacement", evidence=evidence,
                              confidence=item.get("confidence"), actor_id=user["id"], source="review",
                              reason=reason, replacement_text=suggestion.get("replacement_text"))
                return
            try:
                rule = status_engine.transition(decision["status"], update_type)
            except status_engine.TransitionNotAllowed:
                rule = None
            # A Project Manager may confirm a change the automatic rules would not apply.
            transition_id = rule[1] if rule and rule[0] == new_status else "manual review"
            updated = store.apply_status_update(
                decision["id"], new_status, transition_id=transition_id, update_type=update_type,
                actor_id=user["id"], evidence=evidence, confidence=item.get("confidence"), reason=reason,
                new_deadline=deadline if new_status in ("Delayed", decision["status"]) else None, source="review")
            notify_status(store, project_id, updated, None, f"{new_status} (confirmed in review)")
        elif review_type == "uncertain_owner":
            decision = store.get_decision(item["decision_id"]) if item.get("decision_id") else None
            if decision is None:
                raise HTTPException(409, "The decision for this item no longer exists.")
            if data.owner_user_id:
                member = ctx.project_member(project_id, data.owner_user_id)
                owner, owner_user_id = member["name"], member["user_id"]
            else:
                owner = (data.owner or suggestion.get("owner") or decision["owner"] or "Unassigned").strip()
                member = next((m for m in store.list_members(project_id) if m["name"].lower() == owner.lower()), None)
                owner_user_id = member["user_id"] if member else None
            store.update_decision(decision["id"], {"owner": owner, "owner_user_id": owner_user_id,
                                                   "owner_flag": None, "needs_reassignment": 0}, user["id"], reason)
        elif review_type == "possible_decision":
            meeting = store.get(item["meeting_id"]) if item.get("meeting_id") else None
            segment = next((s for s in (meeting or {}).get("segments", []) if s["id"] == item.get("segment_id")), None)
            if segment is None:
                raise HTTPException(409, "The meeting for this item no longer exists. Reject the item instead.")
            text = (data.text or suggestion.get("text") or "").strip()
            if not text:
                raise HTTPException(422, "Write the decision before accepting.")
            owner, owner_user_id = "Unassigned", None
            if data.owner_user_id:
                member = ctx.project_member(project_id, data.owner_user_id)
                owner, owner_user_id = member["name"], member["user_id"]
            elif (data.owner or "").strip():
                owner = data.owner.strip()
            store.create_decision(
                str(uuid4()), meeting["id"], meeting["owner_id"], text[:500], owner,
                data.new_deadline.isoformat() if data.new_deadline else None, None, segment, owner_user_id,
                source="review")
        elif review_type == "invalid_model_output":
            if item.get("meeting_id") and not store.request_extraction(item["meeting_id"]):
                raise HTTPException(409, "Decisions are already being processed for this meeting.")
        elif review_type == "relink_dependants":
            replacement_id = suggestion.get("replacement_id")
            for downstream in suggestion.get("dependants", []):
                store.remove_dependency(project_id, item["decision_id"], downstream, user["id"])
                try:
                    store.add_dependency(project_id, replacement_id, downstream, user["id"], "review")
                except ValueError:
                    pass
        elif review_type == "task_update":
            task = store.get_task(item["task_id"]) if item.get("task_id") else None
            if task is None:
                raise HTTPException(409, "The task for this item no longer exists.")
            status = data.task_status or suggestion.get("task_status")
            if status not in ("To Do", "In Progress", "Blocked", "Completed", "Cancelled"):
                raise HTTPException(422, "Choose a valid task status.")
            store.update_task(task["id"], {"status": status}, user["id"], reason)

    # ----- Alerts (UC-10) -----------------------------------------------------------

    @app.get("/api/projects/{project_id}/alerts")
    def alerts(project_id: str, user=Depends(require_user)):
        ctx.project_role(project_id, user)
        today = date.today()
        return [{**item, "overdue": status_engine.is_overdue(item.get("decision_deadline"), item.get("decision_status") or "", today)
                 if item.get("decision_id") else False} for item in store.list_alerts(project_id, user["id"])]

    @app.get("/api/alerts/unread")
    def unread(project_id: str | None = None, user=Depends(require_user)):
        if project_id:
            ctx.project_role(project_id, user)
        return {"unread": store.unread_alerts(user["id"], project_id)}

    @app.post("/api/alerts/{alert_id}/read")
    def read_alert(alert_id: str, user=Depends(require_user)):
        if not ctx.valid_id(alert_id) or not store.mark_alert_read(alert_id, user["id"]):
            raise HTTPException(404, "Alert not found")
        return {"ok": True}

    @app.post("/api/projects/{project_id}/alerts/read-all")
    def read_all(project_id: str, user=Depends(require_user)):
        ctx.project_role(project_id, user)
        return {"marked": store.mark_all_alerts_read(project_id, user["id"])}

    # ----- System settings (UC-14) --------------------------------------------------

    def installed_models():
        try:
            llm = ollama_models(ctx.ollama_url)
            available = True
        except (LocalModelUnavailable, InvalidModelOutput, ValueError):
            llm, available = [], False
        return {"whisper": whisper_models(ctx.directory / "models"), "ollama": llm, "ollama_available": available}

    def detector_info():
        """Whether the decision-line detector is installed, with the scores measured when it was trained."""
        configured = ctx.effective_settings().get("detector_dir")
        folder = Path(configured) if configured else None
        if folder is None or not (folder / "model.onnx").exists() or not (folder / "detector.json").exists():
            return {"installed": False, "folder": str(folder) if folder else None}
        try:
            config = json.loads((folder / "detector.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"installed": False, "folder": str(folder), "error": "detector.json is unreadable"}
        test = config.get("test", {})
        return {"installed": True, "folder": str(folder), "threshold": config.get("threshold"),
                "base_model": config.get("base_model"),
                "test": {name: {k: test.get(name, {}).get(k) for k in ("precision", "recall", "gold_decisions")}
                         for name in ("ami", "mock")}}

    @app.get("/api/admin/settings")
    def get_settings(user=Depends(require_admin)):
        return {"settings": store.get_settings(ctx.effective_settings()), "installed": installed_models(),
                "detector": detector_info(),
                "device": DEVICE, "compute_type": COMPUTE_TYPE,
                "device_note": "GPU/CPU mode is set when the worker starts (WHISPER_DEVICE). "
                               "A failed GPU transcription is retried once on the CPU."}

    @app.put("/api/admin/settings")
    def put_settings(data: SettingsUpdate, user=Depends(require_admin)):
        changes = {key: value for key, value in data.model_dump(exclude_unset=True).items() if value is not None
                   or key in ("embedding_model", "task_model", "decision_line_model", "tracking_model")}
        if not changes:
            raise HTTPException(422, "Change at least one setting.")
        for key in ("similarity_threshold", "confidence_threshold", "detector_threshold", "decision_line_threshold",
                    "decision_line_review_threshold"):
            if key in changes and not 0 <= changes[key] <= 1:
                raise HTTPException(422, "Threshold must be between 0 and 1.")
        if "whisper_model" in changes:
            changes["whisper_model"] = changes["whisper_model"].strip()
            if not whisper_installed(changes["whisper_model"], ctx.directory / "models"):
                raise HTTPException(422, "Model not found on the server.")
        llm_keys = [key for key in ("extraction_model", "verifier_model", "embedding_model", "task_model",
                                         "decision_line_model", "tracking_model")
                    if changes.get(key)]
        if llm_keys:
            installed = installed_models()
            if not installed["ollama_available"]:
                raise HTTPException(503, "The local Ollama service is unavailable, so the model cannot be checked.")
            for key in llm_keys:
                changes[key] = changes[key].strip()
                if not same_model(changes[key], installed["ollama"]):
                    raise HTTPException(422, "Model not found on the server.")
            current = store.get_settings(ctx.effective_settings())
            for key in ("extraction_model", "verifier_model"):
                if changes.get(key) and changes[key] != current.get(key):
                    try:
                        ollama_load(ctx.ollama_url, changes[key])
                    except (LocalModelUnavailable, InvalidModelOutput):
                        # UC-14 exception flow: nothing was saved, so the previous configuration stays active.
                        raise HTTPException(422, "Could not load the selected model; previous settings restored.")
        for key in ("embedding_model", "task_model", "decision_line_model", "tracking_model"):
            if key in changes:
                changes[key] = (changes[key] or "").strip()
        store.save_settings(changes, user["id"])
        return get_settings(user)

    @app.get("/api/admin/users")
    def users(user=Depends(require_admin)):
        return auth.list_users()

    @app.patch("/api/admin/users/{user_id}")
    def set_admin(user_id: str, data: AdminFlag, user=Depends(require_admin)):
        if not ctx.valid_id(user_id) or not auth.set_admin(user_id, data.is_admin):
            raise HTTPException(404, "User not found")
        store.system_audit(user["id"], "user", user_id, "admin_granted" if data.is_admin else "admin_revoked")
        return auth.list_users()

    @app.get("/api/admin/audit")
    def system_audit(user=Depends(require_admin)):
        return store.list_system_audit()

    # ----- Backups (UC-15) ----------------------------------------------------------

    @app.get("/api/admin/status")
    def admin_status(user=Depends(require_user)):
        return {"maintenance": bool(store.get_flag("maintenance", False))}

    @app.get("/api/admin/backups")
    def list_backups(user=Depends(require_admin)):
        return {"backups": backups.list_backups(ctx.directory), "maintenance": bool(store.get_flag("maintenance", False)),
                "last_automatic": store.get_flag("last_automatic_backup")}

    @app.post("/api/admin/backups", status_code=201)
    def create_backup(user=Depends(require_admin)):
        if store.get_flag("maintenance", False):
            raise HTTPException(409, "A restore is in progress.")
        try:
            entry = backups.create_backup(ctx.directory, store.path, "manual", user["email"])
        except backups.BackupError as exc:
            raise HTTPException(507 if "space" in str(exc) else 500, str(exc)) from exc
        store.system_audit(user["id"], "backup", entry["name"], "created", {"size_bytes": entry["size_bytes"]})
        return entry

    @app.post("/api/admin/backups/{name}/restore")
    def restore(name: str, data: RestoreRequest, user=Depends(require_admin)):
        """Restore after confirmation: maintenance mode, snapshot, restore, rollback on failure (REQ-62, REQ-63)."""
        if not data.confirm:
            raise HTTPException(422, "Confirm the restore. Current data is replaced by the backup.")
        if store.get_flag("maintenance", False):
            raise HTTPException(409, "A restore is already in progress.")
        try:
            backups.resolve(ctx.directory, name)
        except backups.BackupError as exc:
            raise HTTPException(404, str(exc)) from exc
        store.set_flag("maintenance", True)
        try:
            result = backups.restore_backup(ctx.directory, store.path, name, user["email"])
        except backups.BackupError as exc:
            store.set_flag("maintenance", False)
            store.system_audit(user["id"], "backup", name, "restore_failed", None, str(exc))
            raise HTTPException(500, str(exc)) from exc
        # The restored database may come from an older schema; bring it up to date in place.
        type(store)(store.path)
        type(auth)(store)
        store.set_flag("maintenance", False)
        store.system_audit(user["id"], "backup", name, "restored", result)
        return result

    @app.delete("/api/admin/backups/{name}", status_code=204)
    def delete_backup(name: str, user=Depends(require_admin)):
        try:
            path = backups.resolve(ctx.directory, name)
        except backups.BackupError as exc:
            raise HTTPException(404, str(exc)) from exc
        path.unlink()
        store.system_audit(user["id"], "backup", name, "deleted")
        return Response(status_code=204)
