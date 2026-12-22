"""Decision-tracking persistence (schema 11): pipeline state, review queue,
alerts, settings, dependency targets and status updates.

Mixed into ``Store`` so the persistence boundary stays one class for the later
PostgreSQL migration. Every status change is written in one transaction with
its evidence and history row (SR-1), so there is never a partial history.
"""
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .status_engine import FINAL_STATUSES, OPEN_STATUSES


def _now():
    return datetime.now(timezone.utc).isoformat()


DEFAULT_SETTINGS = {
    "whisper_model": None,          # filled from WHISPER_MODEL by the API
    "extraction_model": None,       # filled from DECISIONTRAIL_OLLAMA_MODEL
    "verifier_model": None,         # defaults to the extraction model
    "embedding_model": "",          # optional Ollama embedding model; BM25 when blank
    "tracking_model": "",           # model for the per-decision check; blank uses the verifier model
    "linking_method": "statement",  # "decision": one check per earlier decision (best with qwen2.5:7b as the
                                    # tracking model); "statement": per statement, the method before 19 December
    "similarity_threshold": 0.35,   # minimum retrieval score for a candidate link
    "confidence_threshold": 0.75,   # verifier confidence needed to apply a link automatically
    "verify_extraction": False,     # second local pass that re-checks each extracted decision
    "task_model": "",               # optional separate task pass (e.g. the focused fine-tuned model); off when blank
    "decision_line_model": "",      # optional per-line decision finder (the focused model); off when blank
    "decision_line_threshold": 0.5, # its cut-off on P(settled); 0.5 is the model's own yes/no
    "decision_line_review_threshold": 0.4,  # unsure lines from here up to the cut-off go to review; >= cut-off: off
    "use_detector": True,           # two-step extraction when the decision-line detector is installed
    "detector_threshold": None,     # override of the detector's validated threshold (0-1)
}

DECISIONS_V11 = """
    CREATE TABLE decisions (
        id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL, owner_id TEXT NOT NULL,
        text TEXT NOT NULL, owner TEXT, deadline TEXT, reason TEXT,
        evidence_segment_id INTEGER NOT NULL, evidence_text TEXT NOT NULL,
        evidence_start REAL, evidence_end REAL,
        status TEXT NOT NULL DEFAULT 'Active', source TEXT NOT NULL DEFAULT 'manual',
        created_at TEXT NOT NULL, owner_user_id TEXT,
        needs_reassignment INTEGER NOT NULL DEFAULT 0, replacement_id TEXT,
        updated_at TEXT, confidence REAL, owner_flag TEXT, deadline_text TEXT,
        deadline_unclear INTEGER NOT NULL DEFAULT 0, extraction_model TEXT,
        FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
    )"""

TASKS_V11 = """
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY, project_id TEXT, meeting_id TEXT, owner_id TEXT NOT NULL,
        decision_id TEXT, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        assignee TEXT NOT NULL DEFAULT 'Unassigned', due_date TEXT,
        status TEXT NOT NULL DEFAULT 'To Do', source TEXT NOT NULL DEFAULT 'Manual',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, assignee_user_id TEXT,
        needs_reassignment INTEGER NOT NULL DEFAULT 0, archived_at TEXT
    )"""

TRACKING_SCHEMA = """
    CREATE TABLE IF NOT EXISTS alerts (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL, user_id TEXT NOT NULL,
        decision_id TEXT, task_id TEXT, alert_type TEXT NOT NULL, reason TEXT NOT NULL,
        severity TEXT NOT NULL DEFAULT 'medium', evidence_id TEXT, derived INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, read_at TEXT
    );
    CREATE INDEX IF NOT EXISTS alerts_user ON alerts(user_id, project_id, updated_at);
    CREATE TABLE IF NOT EXISTS system_settings (
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT
    );
    CREATE TABLE IF NOT EXISTS dependency_targets (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL, decision_id TEXT NOT NULL, target TEXT NOT NULL,
        meeting_id TEXT, segment_id INTEGER, source_type TEXT NOT NULL DEFAULT 'extracted',
        created_by TEXT, created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS dependency_targets_project ON dependency_targets(project_id);
"""

REVIEW_COLUMNS = (
    ("meeting_id", "TEXT"), ("segment_id", "INTEGER"), ("suggestion_json", "TEXT"),
    ("confidence", "REAL"), ("current_status", "TEXT"), ("suggested_status", "TEXT"),
    ("outdated", "INTEGER NOT NULL DEFAULT 0"), ("decision_version", "TEXT"), ("resolution_note", "TEXT"),
)
MEETING_COLUMNS = (
    ("meeting_date", "TEXT"), ("participants", "TEXT NOT NULL DEFAULT '[]'"), ("pipeline", "TEXT"),
    ("pipeline_error", "TEXT"), ("extraction_model", "TEXT"), ("extracted_at", "TEXT"),
    ("fallback_device", "TEXT"), ("mapping_saved_at", "TEXT"), ("linking_summary", "TEXT"),
)

# Pipeline values while transcription is complete (REQ-14 display names).
PIPELINE_LABELS = {
    "awaiting_mapping": "Awaiting Speaker Mapping",
    "extraction_queued": "Processing Decisions",
    "extracting": "Processing Decisions",
    "linking": "Processing Decisions",
    "extraction_pending": "Extraction Pending",
    "processed": "Processed",
}
BUSY_PIPELINE = ("extraction_queued", "extracting", "linking")

ALERT_STATUSES = ("At Risk", "Blocked", "Delayed")
SEVERITY = {"Blocked": "high", "At Risk": "medium", "Delayed": "medium", "Overdue": "high",
            "Task assigned": "low", "Review": "low"}


def pipeline_label(meeting):
    """The single processing status shown to users (REQ-14)."""
    status = meeting.get("status")
    if status == "queued":
        return "Queued"
    if status == "processing":
        return "Transcribing"
    if status == "failed":
        return "Failed"
    return PIPELINE_LABELS.get(meeting.get("pipeline") or "", "Transcribed")


class TrackingStore:
    """Methods for schema 11. ``self.connection``, ``self._audit`` come from Store."""

    # ----- Migration ---------------------------------------------------------------

    @staticmethod
    def _columns(db, table):
        return {row[1]: row for row in db.execute(f"PRAGMA table_info({table})")}

    @classmethod
    def _rebuild(cls, db, table, create_sql):
        """Recreate a table with a new definition, copying every shared column."""
        old = cls._columns(db, table)
        # Legacy rename keeps other tables' REFERENCES pointing at the final name.
        db.execute("PRAGMA legacy_alter_table=ON")
        db.execute(f"ALTER TABLE {table} RENAME TO {table}_v10")
        db.execute("PRAGMA legacy_alter_table=OFF")
        db.execute(create_sql)
        new = cls._columns(db, table)
        shared = ",".join(name for name in new if name in old)
        db.execute(f"INSERT INTO {table}({shared}) SELECT {shared} FROM {table}_v10")
        db.execute(f"DROP TABLE {table}_v10")

    def _migrate_v11(self, db):
        decisions = self._columns(db, "decisions")
        if decisions["evidence_start"][3] or "deadline_unclear" not in decisions:
            self._rebuild(db, "decisions", DECISIONS_V11)
            db.execute("CREATE INDEX IF NOT EXISTS decisions_meeting ON decisions(meeting_id, created_at)")
        tasks = self._columns(db, "tasks")
        if "project_id" not in tasks or tasks["meeting_id"][3]:
            self._rebuild(db, "tasks", TASKS_V11)
        db.execute("CREATE INDEX IF NOT EXISTS tasks_meeting ON tasks(meeting_id, created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS tasks_project ON tasks(project_id, created_at)")
        meetings = self._columns(db, "meetings")
        for name, definition in MEETING_COLUMNS:
            if name not in meetings:
                db.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")
        review = self._columns(db, "review_items")
        for name, definition in REVIEW_COLUMNS:
            if name not in review:
                db.execute(f"ALTER TABLE review_items ADD COLUMN {name} {definition}")
        for statement in TRACKING_SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        self._backfill_task_projects(db)
        db.execute("UPDATE decisions SET updated_at=created_at WHERE updated_at IS NULL")
        # Meetings finished before the pipeline existed are ready for extraction.
        db.execute("UPDATE meetings SET pipeline='processed' WHERE pipeline IS NULL AND status='completed' "
                   "AND EXISTS (SELECT 1 FROM decisions d WHERE d.meeting_id=meetings.id)")

    @staticmethod
    def _backfill_task_projects(db):
        db.execute("UPDATE tasks SET project_id=(SELECT m.project_id FROM meetings m WHERE m.id=tasks.meeting_id) "
                   "WHERE project_id IS NULL AND meeting_id IS NOT NULL")

    # ----- System settings (UC-14) -------------------------------------------------

    def get_settings(self, defaults=None):
        values = {**DEFAULT_SETTINGS, **(defaults or {})}
        with self.connection() as db:
            rows = db.execute("SELECT key,value FROM system_settings").fetchall()
        for row in rows:
            if row["key"] in values or row["key"].startswith("flag:"):
                values[row["key"]] = json.loads(row["value"])
        if not values.get("verifier_model"):
            values["verifier_model"] = values.get("extraction_model")
        return {key: value for key, value in values.items() if not key.startswith("flag:")}

    def save_settings(self, changes, actor_id, reason=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            before = {row["key"]: json.loads(row["value"]) for row in
                      db.execute("SELECT key,value FROM system_settings").fetchall()}
            for key, value in changes.items():
                db.execute("INSERT INTO system_settings(key,value,updated_at,updated_by) VALUES (?,?,?,?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at,"
                           "updated_by=excluded.updated_by", (key, json.dumps(value), _now(), actor_id))
            self._audit(db, None, None, actor_id, "settings", "system", "updated",
                        {key: before.get(key) for key in changes}, changes, reason)

    def get_flag(self, name, default=None):
        with self.connection() as db:
            row = db.execute("SELECT value FROM system_settings WHERE key=?", (f"flag:{name}",)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_flag(self, name, value):
        with self.connection() as db:
            db.execute("INSERT INTO system_settings(key,value,updated_at) VALUES (?,?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                       (f"flag:{name}", json.dumps(value), _now()))

    def system_audit(self, actor_id, entity_type, entity_id, action, new=None, reason=None):
        with self.connection() as db:
            self._audit(db, None, None, actor_id, entity_type, entity_id, action, None, new, reason)

    def list_system_audit(self, limit=100):
        with self.connection() as db:
            rows = db.execute(
                "SELECT a.*, u.name AS actor_name FROM audit_events a LEFT JOIN users u ON u.id=a.actor_id "
                "WHERE a.project_id IS NULL ORDER BY a.created_at DESC, a.rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            for key, name in (("previous_values_json", "previous"), ("new_values_json", "new")):
                value = item.pop(key)
                item[name] = json.loads(value) if value else None
            result.append(item)
        return result

    # ----- Meeting pipeline (REQ-14, REQ-17, REQ-18) -------------------------------

    def set_pipeline(self, meeting_id, pipeline, error=None, **extra):
        allowed = {"extraction_model", "extracted_at", "linking_summary", "mapping_saved_at"}
        if not set(extra) <= allowed:
            raise ValueError("Invalid pipeline fields")
        fields = {"pipeline": pipeline, "pipeline_error": error, **extra}
        with self.connection() as db:
            db.execute(f"UPDATE meetings SET {','.join(f'{key}=?' for key in fields)} WHERE id=?",
                       (*fields.values(), meeting_id))

    def request_extraction(self, meeting_id, mapping_saved=False):
        """Queue extraction (and then linking) for a completed meeting."""
        with self.connection() as db:
            extra = ",mapping_saved_at=:at" if mapping_saved else ""
            result = db.execute(
                f"UPDATE meetings SET pipeline='extraction_queued',pipeline_error=NULL{extra} "
                "WHERE id=:id AND status='completed' AND (pipeline IS NULL OR pipeline NOT IN "
                "('extraction_queued','extracting','linking'))", {"id": meeting_id, "at": _now()})
        return result.rowcount == 1

    def claim_extraction_job(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id FROM meetings WHERE pipeline='extraction_queued' AND status='completed' "
                "AND (speaker_job IS NULL OR speaker_job='failed') ORDER BY COALESCE(meeting_date, created_at), created_at LIMIT 1"
            ).fetchone()
            if not row:
                return None
            db.execute("UPDATE meetings SET pipeline='extracting',pipeline_error=NULL WHERE id=?", (row["id"],))
        return self.get(row["id"])

    def list_all_pending(self):
        """Meetings whose decision processing waits for the local model service."""
        with self.connection() as db:
            return [row[0] for row in db.execute("SELECT id FROM meetings WHERE pipeline='extraction_pending'")]

    def recover_pipeline(self):
        with self.connection() as db:
            db.execute("UPDATE meetings SET pipeline='extraction_queued' WHERE pipeline IN ('extracting','linking')")

    # ----- Decisions -----------------------------------------------------------------

    def list_project_decisions_view(self, project_id):
        """Decisions with meeting title, last update, task count and evidence text for search."""
        with self.connection() as db:
            rows = db.execute(
                "SELECT d.*, m.title AS meeting_title, COALESCE(m.meeting_date, substr(m.created_at,1,10)) AS meeting_date, "
                "(SELECT MAX(h.created_at) FROM decision_history h WHERE h.decision_id=d.id) AS last_update, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.decision_id=d.id AND t.archived_at IS NULL) AS task_count, "
                "(SELECT group_concat(e.quote, ' ') FROM evidence e WHERE e.decision_id=d.id) AS evidence_quotes "
                "FROM decisions d JOIN meetings m ON m.id=d.meeting_id WHERE m.project_id=? "
                "ORDER BY d.created_at DESC, d.id", (project_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def apply_status_update(self, decision_id, new_status, *, transition_id, update_type, actor_id=None,
                            evidence=None, confidence=None, reason=None, new_deadline=None,
                            source="automatic", replacement_id=None):
        """Change a decision's status (or deadline) with evidence and history, atomically.

        ``evidence`` is a dict with meeting_id, segment_id, quote, start, end, speaker_id.
        Returns the updated decision, or None if it no longer exists.
        """
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
            if before is None:
                return None
            evidence_id = None
            if evidence:
                evidence_id = str(uuid4())
                db.execute(
                    "INSERT INTO evidence(id,meeting_id,segment_id,decision_id,evidence_type,quote,start_seconds,"
                    "end_seconds,speaker_id,confidence,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (evidence_id, evidence["meeting_id"], evidence["segment_id"], decision_id, update_type,
                     evidence["quote"], evidence.get("start"), evidence.get("end"), evidence.get("speaker_id"),
                     confidence, actor_id, _now()))
            deadline = new_deadline if new_deadline else before["deadline"]
            changes = []
            if new_status != before["status"]:
                changes.append("status")
            if deadline != before["deadline"]:
                changes.append("deadline")
            stamp = _now()
            db.execute("UPDATE decisions SET status=?, deadline=?, updated_at=?, "
                       "replacement_id=COALESCE(?, replacement_id) WHERE id=?",
                       (new_status, deadline, stamp, replacement_id, decision_id))
            change_type = "+".join(changes) or "evidence"
            label = f"{transition_id} " if transition_id else ""
            db.execute(
                "INSERT INTO decision_history(id,decision_id,meeting_id,evidence_id,actor_id,change_type,"
                "previous_status,new_status,previous_owner,new_owner,previous_deadline,new_deadline,confidence,"
                "reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(uuid4()), decision_id, evidence["meeting_id"] if evidence else None, evidence_id, actor_id,
                 change_type, before["status"], new_status, before["owner"], before["owner"],
                 before["deadline"], deadline, confidence,
                 (f"{label}{source} {update_type}: {reason}" if reason else f"{label}{source} {update_type}").strip(),
                 stamp))
            self._audit(db, self._project_of(db, before["meeting_id"]), before["meeting_id"], actor_id,
                        "decision", decision_id, "status_update",
                        {"status": before["status"], "deadline": before["deadline"]},
                        {"status": new_status, "deadline": deadline, "update_type": update_type,
                         "transition": transition_id, "confidence": confidence, "source": source}, reason)
            row = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        return dict(row)

    def record_link_evidence(self, *, decision_id=None, task_id=None, meeting_id, segment_id, quote, start, end,
                             speaker_id, update_type, confidence, actor_id=None):
        """Store a verified statement as evidence without changing status (e.g. T13 or a task mention)."""
        evidence_id = str(uuid4())
        with self.connection() as db:
            db.execute(
                "INSERT INTO evidence(id,meeting_id,segment_id,decision_id,task_id,evidence_type,quote,start_seconds,"
                "end_seconds,speaker_id,confidence,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (evidence_id, meeting_id, segment_id, decision_id, task_id, update_type, quote, start, end,
                 speaker_id, confidence, actor_id, _now()))
            if task_id:
                db.execute("INSERT OR IGNORE INTO task_meetings(task_id,meeting_id,linked_at) VALUES (?,?,?)",
                           (task_id, meeting_id, _now()))
        return evidence_id

    def has_evidence_for(self, meeting_id, segment_id, decision_id=None, task_id=None):
        with self.connection() as db:
            return db.execute(
                "SELECT 1 FROM evidence WHERE meeting_id=? AND segment_id=? AND "
                "(decision_id=? OR task_id=?) LIMIT 1", (meeting_id, segment_id, decision_id, task_id)
            ).fetchone() is not None

    def task_evidence_segments(self, meeting_id):
        """Lines of this meeting that already back a task, so a second task pass does not repeat them."""
        with self.connection() as db:
            return {row["segment_id"] for row in db.execute(
                "SELECT e.segment_id FROM evidence e JOIN tasks t ON t.id=e.task_id "
                "WHERE e.meeting_id=? AND t.archived_at IS NULL", (meeting_id,))}

    def last_manual_change(self, decision_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT h.created_at FROM decision_history h WHERE h.decision_id=? AND h.change_type<>'created' "
                "AND (h.reason IS NULL OR (h.reason NOT LIKE '%automatic%' AND h.reason NOT LIKE '%review%')) "
                "ORDER BY h.created_at DESC LIMIT 1", (decision_id,)
            ).fetchone()
        return row["created_at"] if row else None

    def delete_decision(self, decision_id, actor_id, reason=None):
        """Manual deletion by a Project Manager (REQ-23). The audit log keeps a snapshot."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
            if row is None:
                return False
            snapshot = {key: row[key] for key in ("text", "owner", "deadline", "status", "reason",
                                                  "evidence_text", "source")}
            for statement in (
                "DELETE FROM decision_dependencies WHERE upstream_decision_id=:d OR downstream_decision_id=:d",
                "DELETE FROM dependency_targets WHERE decision_id=:d",
                "DELETE FROM review_items WHERE decision_id=:d AND status='open'",
                "DELETE FROM decision_history WHERE decision_id=:d",
                "DELETE FROM evidence WHERE decision_id=:d",
                "DELETE FROM alerts WHERE decision_id=:d",
                "UPDATE tasks SET decision_id=NULL WHERE decision_id=:d",
                "UPDATE decisions SET replacement_id=NULL WHERE replacement_id=:d",
                "DELETE FROM decisions WHERE id=:d",
            ):
                db.execute(statement, {"d": decision_id})
            self._audit(db, self._project_of(db, row["meeting_id"]), row["meeting_id"], actor_id,
                        "decision", decision_id, "deleted", snapshot, None, reason)
        return True

    # ----- Dependency targets (non-decision dependencies) ----------------------------

    def add_dependency_target(self, project_id, decision_id, target, meeting_id=None, segment_id=None,
                              actor_id=None, source_type="extracted"):
        item_id = str(uuid4())
        with self.connection() as db:
            db.execute("INSERT INTO dependency_targets(id,project_id,decision_id,target,meeting_id,segment_id,"
                       "source_type,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (item_id, project_id, decision_id, target.strip()[:200], meeting_id, segment_id,
                        source_type, actor_id, _now()))
        return item_id

    def list_dependency_targets(self, project_id):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM dependency_targets WHERE project_id=? ORDER BY created_at",
                              (project_id,)).fetchall()
        return [dict(row) for row in rows]

    # ----- Review queue (UC-08) ------------------------------------------------------

    def create_review_item(self, project_id, review_type, reason, *, decision_id=None, task_id=None,
                           meeting_id=None, segment_id=None, suggestion=None, confidence=None,
                           current_status=None, suggested_status=None, created_by=None):
        item_id = str(uuid4())
        with self.connection() as db:
            version = None
            if decision_id:
                row = db.execute("SELECT updated_at FROM decisions WHERE id=?", (decision_id,)).fetchone()
                version = row["updated_at"] if row else None
            db.execute(
                "INSERT INTO review_items(id,project_id,decision_id,task_id,meeting_id,segment_id,created_by,"
                "review_type,reason,suggestion_json,confidence,current_status,suggested_status,decision_version,"
                "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (item_id, project_id, decision_id, task_id, meeting_id, segment_id, created_by, review_type,
                 reason, json.dumps(suggestion) if suggestion is not None else None, confidence,
                 current_status, suggested_status, version, _now()))
        return item_id

    def _review_rows(self, db, where, params):
        rows = db.execute(
            "SELECT r.*, d.text AS decision_text, d.status AS decision_status, d.updated_at AS decision_updated_at, "
            "t.title AS task_title, m.title AS meeting_title, u.name AS resolved_by_name, "
            "ut.text AS statement, ut.start_seconds AS statement_start, ut.end_seconds AS statement_end, "
            "COALESCE(sp.name, ut.speaker_id, ut.inline_speaker) AS statement_speaker "
            "FROM review_items r LEFT JOIN decisions d ON d.id=r.decision_id LEFT JOIN tasks t ON t.id=r.task_id "
            "LEFT JOIN meetings m ON m.id=r.meeting_id LEFT JOIN users u ON u.id=r.resolved_by "
            "LEFT JOIN utterances ut ON ut.meeting_id=r.meeting_id AND ut.segment_id=r.segment_id "
            "LEFT JOIN speakers sp ON sp.meeting_id=r.meeting_id AND sp.speaker_id=ut.speaker_id "
            f"WHERE {where} ORDER BY r.created_at, r.rowid", params
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["suggestion"] = json.loads(item.pop("suggestion_json")) if item.get("suggestion_json") else None
            # REQ-36: an item is outdated when its decision changed after the item was created.
            item["outdated"] = bool(item["outdated"]) or bool(
                item["status"] == "open" and item["decision_id"] and item["decision_version"]
                and item["decision_updated_at"] and item["decision_updated_at"] != item["decision_version"])
            result.append(item)
        return result

    def list_review_items(self, project_id, status="open"):
        with self.connection() as db:
            if status == "all":
                return self._review_rows(db, "r.project_id=?", (project_id,))
            return self._review_rows(db, "r.project_id=? AND r.status=?", (project_id, status))

    def get_review_item(self, item_id):
        with self.connection() as db:
            rows = self._review_rows(db, "r.id=?", (item_id,))
        return rows[0] if rows else None

    def review_context(self, meeting_id, segment_id, before=2, after=2):
        with self.connection() as db:
            rows = db.execute(
                "SELECT u.segment_id, u.text, u.start_seconds AS start, COALESCE(s.name, u.speaker_id, u.inline_speaker) AS speaker "
                "FROM utterances u LEFT JOIN speakers s ON s.meeting_id=u.meeting_id AND s.speaker_id=u.speaker_id "
                "WHERE u.meeting_id=? AND u.segment_id BETWEEN ? AND ? ORDER BY u.segment_id",
                (meeting_id, segment_id - before, segment_id + after)).fetchall()
        return [dict(row) for row in rows]

    def resolve_review_item(self, item_id, outcome, actor_id, note=None):
        """First resolution wins (UC-08 concurrent review). Returns False if already resolved."""
        with self.connection() as db:
            result = db.execute(
                "UPDATE review_items SET status=?, resolved_by=?, resolved_at=?, resolution_note=? "
                "WHERE id=? AND status='open'", (outcome, actor_id, _now(), note, item_id))
            if result.rowcount == 1:
                row = db.execute("SELECT project_id, decision_id, meeting_id, review_type FROM review_items WHERE id=?",
                                 (item_id,)).fetchone()
                self._audit(db, row["project_id"], row["meeting_id"], actor_id, "review_item", item_id, outcome,
                            None, {"review_type": row["review_type"], "decision_id": row["decision_id"]}, note)
        return result.rowcount == 1

    def open_review_count(self, project_id):
        with self.connection() as db:
            return db.execute("SELECT COUNT(*) FROM review_items WHERE project_id=? AND status='open'",
                              (project_id,)).fetchone()[0]

    # ----- Alerts (UC-10) ------------------------------------------------------------

    def alert_recipients(self, project_id, owner_user_id=None):
        with self.connection() as db:
            managers = [row[0] for row in db.execute(
                "SELECT user_id FROM project_members WHERE project_id=? AND role='manager'", (project_id,))]
            owner_is_member = owner_user_id and db.execute(
                "SELECT 1 FROM project_members WHERE project_id=? AND user_id=?", (project_id, owner_user_id)).fetchone()
        return list(dict.fromkeys(([owner_user_id] if owner_is_member else []) + managers))

    def raise_alert(self, project_id, alert_type, reason, recipients, *, decision_id=None, task_id=None,
                    evidence_id=None, derived=False, severity=None):
        """Create one alert per recipient; the same alert within 24 hours only refreshes its time (REQ-44)."""
        stamp = _now()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        created = 0
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for user_id in recipients:
                # Same decision/task and condition: one alert per day whatever the wording of the reason.
                same_reason = "" if (decision_id or task_id) else "AND reason=? "
                params = [user_id, project_id, alert_type] + ([] if same_reason == "" else [reason])
                existing = db.execute(
                    "SELECT id FROM alerts WHERE user_id=? AND project_id=? AND alert_type=? " + same_reason +
                    "AND COALESCE(decision_id,'')=COALESCE(?,'') AND COALESCE(task_id,'')=COALESCE(?,'') "
                    "AND derived=? AND created_at>=?", (*params, decision_id, task_id, int(derived), cutoff)
                ).fetchone()
                if existing:
                    db.execute("UPDATE alerts SET updated_at=? WHERE id=?", (stamp, existing["id"]))
                    continue
                db.execute(
                    "INSERT INTO alerts(id,project_id,user_id,decision_id,task_id,alert_type,reason,severity,"
                    "evidence_id,derived,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid4()), project_id, user_id, decision_id, task_id, alert_type, reason,
                     severity or SEVERITY.get(alert_type, "medium"), evidence_id, int(derived), stamp, stamp))
                created += 1
        return created

    def list_alerts(self, project_id, user_id, limit=200):
        with self.connection() as db:
            rows = db.execute(
                "SELECT a.*, d.text AS decision_text, d.status AS decision_status, d.deadline AS decision_deadline, "
                "t.title AS task_title, e.quote AS evidence_quote, e.start_seconds AS evidence_start, "
                "e.meeting_id AS evidence_meeting_id FROM alerts a LEFT JOIN decisions d ON d.id=a.decision_id "
                "LEFT JOIN tasks t ON t.id=a.task_id LEFT JOIN evidence e ON e.id=a.evidence_id "
                "WHERE a.project_id=? AND a.user_id=? ORDER BY a.updated_at DESC, a.rowid DESC LIMIT ?",
                (project_id, user_id, limit)).fetchall()
        return [dict(row) for row in rows]

    def unread_alerts(self, user_id, project_id=None):
        with self.connection() as db:
            if project_id:
                return db.execute("SELECT COUNT(*) FROM alerts WHERE user_id=? AND project_id=? AND read_at IS NULL",
                                  (user_id, project_id)).fetchone()[0]
            return db.execute("SELECT COUNT(*) FROM alerts WHERE user_id=? AND read_at IS NULL",
                              (user_id,)).fetchone()[0]

    def mark_alert_read(self, alert_id, user_id):
        with self.connection() as db:
            result = db.execute("UPDATE alerts SET read_at=COALESCE(read_at, ?) WHERE id=? AND user_id=?",
                                (_now(), alert_id, user_id))
        return result.rowcount == 1

    def mark_all_alerts_read(self, project_id, user_id):
        with self.connection() as db:
            return db.execute("UPDATE alerts SET read_at=? WHERE project_id=? AND user_id=? AND read_at IS NULL",
                              (_now(), project_id, user_id)).rowcount

    def overdue_candidates(self, today_iso):
        """Open decisions whose deadline has passed, across all projects (REQ-42)."""
        with self.connection() as db:
            rows = db.execute(
                "SELECT d.*, m.project_id FROM decisions d JOIN meetings m ON m.id=d.meeting_id "
                "WHERE d.deadline IS NOT NULL AND substr(d.deadline,1,10) < ? AND d.status IN "
                f"({','.join('?' * len(OPEN_STATUSES))})", (today_iso, *sorted(OPEN_STATUSES))).fetchall()
        return [dict(row) for row in rows]

    # ----- Tasks (UC-13) -------------------------------------------------------------

    def task_history(self, task_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT a.*, u.name AS actor_name FROM audit_events a LEFT JOIN users u ON u.id=a.actor_id "
                "WHERE a.entity_type='task' AND a.entity_id=? ORDER BY a.created_at, a.rowid", (task_id,)).fetchall()
            evidence = db.execute(
                "SELECT e.*, m.title AS meeting_title FROM evidence e LEFT JOIN meetings m ON m.id=e.meeting_id "
                "WHERE e.task_id=? ORDER BY e.created_at", (task_id,)).fetchall()
        history = []
        for row in rows:
            item = dict(row)
            for key, name in (("previous_values_json", "previous"), ("new_values_json", "new")):
                value = item.pop(key)
                item[name] = json.loads(value) if value else None
            history.append(item)
        return {"history": history, "evidence": [dict(row) for row in evidence]}

    def link_task_meeting(self, task_id, meeting_id, actor_id=None):
        with self.connection() as db:
            task = db.execute("SELECT project_id FROM tasks WHERE id=?", (task_id,)).fetchone()
            result = db.execute("INSERT OR IGNORE INTO task_meetings(task_id,meeting_id,linked_at) VALUES (?,?,?)",
                                (task_id, meeting_id, _now()))
            if result.rowcount:
                db.execute("UPDATE tasks SET meeting_id=COALESCE(meeting_id, ?), updated_at=? WHERE id=?",
                           (meeting_id, _now(), task_id))
                self._audit(db, task["project_id"] if task else None, meeting_id, actor_id, "task", task_id,
                            "linked_meeting", None, {"meeting_id": meeting_id})
        return result.rowcount == 1

    def unlink_task_meeting(self, task_id, meeting_id, actor_id=None):
        with self.connection() as db:
            task = db.execute("SELECT project_id, meeting_id FROM tasks WHERE id=?", (task_id,)).fetchone()
            result = db.execute("DELETE FROM task_meetings WHERE task_id=? AND meeting_id=?", (task_id, meeting_id))
            if result.rowcount:
                if task and task["meeting_id"] == meeting_id:
                    other = db.execute("SELECT meeting_id FROM task_meetings WHERE task_id=? ORDER BY linked_at LIMIT 1",
                                       (task_id,)).fetchone()
                    db.execute("UPDATE tasks SET meeting_id=?, updated_at=? WHERE id=?",
                               (other["meeting_id"] if other else None, _now(), task_id))
                self._audit(db, task["project_id"] if task else None, meeting_id, actor_id, "task", task_id,
                            "unlinked_meeting", {"meeting_id": meeting_id}, None)
        return result.rowcount == 1

    def task_meeting_ids(self, task_id):
        with self.connection() as db:
            return [row[0] for row in db.execute(
                "SELECT meeting_id FROM task_meetings WHERE task_id=? ORDER BY linked_at", (task_id,))]


def decision_is_final(status):
    return status in FINAL_STATUSES
