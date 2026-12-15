"""Persistence boundary. SQLite now; replace this module for PostgreSQL later."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .graph import would_create_cycle
from .preprocessing import utterances as build_utterances
from .tracking_store import TrackingStore


def now():
    return datetime.now(timezone.utc).isoformat()


ROLES = ("manager", "member")
DEFAULT_PROJECT_NAME = "Personal workspace"


class MembershipError(ValueError):
    """A membership change that would break a project rule (for example, no manager left)."""


class DependencyError(ValueError):
    """A decision dependency that would break a graph rule (cycle, self-link, other project)."""


SCHEMA_VERSION = 11

# Decision-tracking tables from docs/ERD.md. Decisions and tasks reach their
# project through their meeting, so project_id is not duplicated on them.
DOMAIN_SCHEMA = """
    CREATE TABLE IF NOT EXISTS utterances (
        meeting_id TEXT NOT NULL, segment_id INTEGER NOT NULL, speaker_id TEXT, inline_speaker TEXT,
        start_seconds REAL, end_seconds REAL, text TEXT NOT NULL, clean_text TEXT NOT NULL,
        PRIMARY KEY(meeting_id, segment_id),
        FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS evidence (
        id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL, segment_id INTEGER NOT NULL,
        decision_id TEXT, task_id TEXT, evidence_type TEXT NOT NULL, quote TEXT NOT NULL,
        start_seconds REAL, end_seconds REAL, speaker_id TEXT, confidence REAL,
        created_by TEXT, created_at TEXT NOT NULL,
        FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS evidence_decision ON evidence(decision_id, created_at);
    CREATE TABLE IF NOT EXISTS decision_history (
        id TEXT PRIMARY KEY, decision_id TEXT NOT NULL, meeting_id TEXT, evidence_id TEXT,
        actor_id TEXT, change_type TEXT NOT NULL, previous_status TEXT, new_status TEXT,
        previous_owner TEXT, new_owner TEXT, previous_deadline TEXT, new_deadline TEXT,
        confidence REAL, reason TEXT, created_at TEXT NOT NULL,
        FOREIGN KEY(decision_id) REFERENCES decisions(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS decision_history_decision ON decision_history(decision_id, created_at);
    CREATE TABLE IF NOT EXISTS task_meetings (
        task_id TEXT NOT NULL, meeting_id TEXT NOT NULL, linked_at TEXT NOT NULL,
        PRIMARY KEY(task_id, meeting_id)
    );
    CREATE TABLE IF NOT EXISTS decision_dependencies (
        project_id TEXT NOT NULL, upstream_decision_id TEXT NOT NULL,
        downstream_decision_id TEXT NOT NULL, evidence_id TEXT,
        source_type TEXT NOT NULL DEFAULT 'manual', created_by TEXT, created_at TEXT NOT NULL,
        PRIMARY KEY(upstream_decision_id, downstream_decision_id),
        CHECK(upstream_decision_id <> downstream_decision_id)
    );
    CREATE INDEX IF NOT EXISTS decision_dependencies_project ON decision_dependencies(project_id);
    CREATE TABLE IF NOT EXISTS review_items (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL, decision_id TEXT, task_id TEXT,
        evidence_id TEXT, created_by TEXT, review_type TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','accepted','rejected')),
        reason TEXT, created_at TEXT NOT NULL, resolved_by TEXT, resolved_at TEXT
    );
    CREATE INDEX IF NOT EXISTS review_items_project ON review_items(project_id, status, created_at);
    CREATE TABLE IF NOT EXISTS audit_events (
        id TEXT PRIMARY KEY, project_id TEXT, meeting_id TEXT, actor_id TEXT,
        entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, action TEXT NOT NULL,
        previous_values_json TEXT, new_values_json TEXT, reason TEXT, created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS audit_events_entity ON audit_events(entity_type, entity_id, created_at);
    CREATE INDEX IF NOT EXISTS audit_events_project ON audit_events(project_id, created_at);
"""

DECISION_HISTORY_FIELDS = ("owner", "deadline", "status", "text", "reason")
TASK_AUDIT_FIELDS = ("title", "description", "assignee", "assignee_user_id", "due_date", "status",
                     "decision_id", "source")


class Store(TrackingStore):
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meetings (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, filename TEXT NOT NULL,
                    created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
                    stage TEXT NOT NULL DEFAULT 'Waiting for transcription',
                    progress REAL NOT NULL DEFAULT 0, size_bytes INTEGER NOT NULL,
                    duration REAL, processing_seconds REAL, error TEXT,
                    model TEXT NOT NULL, language TEXT NOT NULL DEFAULT 'en',
                    source_type TEXT NOT NULL DEFAULT 'audio',
                    segments TEXT NOT NULL DEFAULT '[]',
                    started_at TEXT, finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS service_state (
                    name TEXT PRIMARY KEY, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pending_deletions (id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    text TEXT NOT NULL, owner TEXT, deadline TEXT, reason TEXT,
                    evidence_segment_id INTEGER NOT NULL, evidence_text TEXT NOT NULL,
                    evidence_start REAL NOT NULL, evidence_end REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Active', source TEXT NOT NULL DEFAULT 'manual',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS decisions_meeting ON decisions(meeting_id, created_at);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                    decision_id TEXT, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                    assignee TEXT NOT NULL DEFAULT 'Unassigned', due_date TEXT,
                    status TEXT NOT NULL DEFAULT 'To Do', source TEXT NOT NULL DEFAULT 'Manual',
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS tasks_meeting ON tasks(meeting_id, created_at);
                CREATE TABLE IF NOT EXISTS speakers (
                    meeting_id TEXT NOT NULL, speaker_id TEXT NOT NULL, name TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(meeting_id, speaker_id),
                    FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_members (
                    project_id TEXT NOT NULL, user_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('manager','member')),
                    added_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, user_id),
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS project_members_user ON project_members(user_id, added_at);
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {r[1] for r in db.execute("PRAGMA table_info(meetings)")}
            if "owner_id" not in columns:
                db.execute("ALTER TABLE meetings ADD COLUMN owner_id TEXT")
            if "source_type" not in columns:
                db.execute("ALTER TABLE meetings ADD COLUMN source_type TEXT NOT NULL DEFAULT 'audio'")
            if "project_id" not in columns:
                db.execute("ALTER TABLE meetings ADD COLUMN project_id TEXT")
            # Speaker identification. speaker_job runs separately from transcription
            # (NULL, 'queued', 'processing' or 'failed') so a completed transcript
            # stays readable while speakers are identified again.
            for name, definition in (
                ("speaker_count", "INTEGER"), ("speaker_job", "TEXT"),
                ("speaker_progress", "REAL NOT NULL DEFAULT 0"), ("speaker_error", "TEXT"),
                ("diarization", "TEXT"), ("diarized_at", "TEXT"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")
            decision_columns = {r[1] for r in db.execute("PRAGMA table_info(decisions)")}
            if "status" not in decision_columns:
                db.execute("ALTER TABLE decisions ADD COLUMN status TEXT NOT NULL DEFAULT 'Active'")
            if "owner_user_id" not in decision_columns:
                db.execute("ALTER TABLE decisions ADD COLUMN owner_user_id TEXT")
            if "needs_reassignment" not in decision_columns:
                db.execute("ALTER TABLE decisions ADD COLUMN needs_reassignment INTEGER NOT NULL DEFAULT 0")
            task_columns = {r[1] for r in db.execute("PRAGMA table_info(tasks)")}
            if "assignee_user_id" not in task_columns:
                db.execute("ALTER TABLE tasks ADD COLUMN assignee_user_id TEXT")
            if "needs_reassignment" not in task_columns:
                db.execute("ALTER TABLE tasks ADD COLUMN needs_reassignment INTEGER NOT NULL DEFAULT 0")
            speaker_columns = {r[1] for r in db.execute("PRAGMA table_info(speakers)")}
            if "member_user_id" not in speaker_columns:
                db.execute("ALTER TABLE speakers ADD COLUMN member_user_id TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS meetings_owner ON meetings(owner_id)")
            db.execute("CREATE INDEX IF NOT EXISTS meetings_project ON meetings(project_id, created_at)")
            for statement in DOMAIN_SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            decision_columns = {r[1] for r in db.execute("PRAGMA table_info(decisions)")}
            if "replacement_id" not in decision_columns:
                db.execute("ALTER TABLE decisions ADD COLUMN replacement_id TEXT")
            utterance_columns = {r[1] for r in db.execute("PRAGMA table_info(utterances)")}
            if "inline_speaker" not in utterance_columns:
                db.execute("ALTER TABLE utterances ADD COLUMN inline_speaker TEXT")
                for row in db.execute("SELECT id,segments FROM meetings").fetchall():
                    self._sync_utterances(db, row["id"], json.loads(row["segments"]))
            task_columns = {r[1] for r in db.execute("PRAGMA table_info(tasks)")}
            if "archived_at" not in task_columns:
                db.execute("ALTER TABLE tasks ADD COLUMN archived_at TEXT")
            self._migrate_v11(db)
            if db.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                self._backfill_domain(db)
            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _backfill_domain(self, db):
        """Give records saved before schema 10 their utterances, evidence, history and links."""
        for row in db.execute("SELECT id,segments FROM meetings").fetchall():
            if not db.execute("SELECT 1 FROM utterances WHERE meeting_id=? LIMIT 1", (row["id"],)).fetchone():
                self._sync_utterances(db, row["id"], json.loads(row["segments"]))
        for decision in db.execute("SELECT * FROM decisions").fetchall():
            if db.execute("SELECT 1 FROM decision_history WHERE decision_id=?", (decision["id"],)).fetchone():
                continue
            evidence_id = self._add_decision_evidence(db, decision)
            db.execute(
                "INSERT INTO decision_history(id,decision_id,meeting_id,evidence_id,actor_id,change_type,"
                "new_status,new_owner,new_deadline,reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (str(uuid4()), decision["id"], decision["meeting_id"], evidence_id, decision["owner_id"],
                 "created", decision["status"], decision["owner"], decision["deadline"],
                 "Recorded when the decision schema was upgraded", decision["created_at"]),
            )
        db.execute(
            "INSERT OR IGNORE INTO task_meetings(task_id,meeting_id,linked_at) "
            "SELECT id,meeting_id,created_at FROM tasks WHERE meeting_id IS NOT NULL"
        )

    # ----- Preprocessed utterances (REQ-13) -----------------------------------------

    @staticmethod
    def _sync_utterances(db, meeting_id, segments):
        """Mirror transcript segments into the utterances table with cleaned text.

        Segment IDs never change, so evidence rows keep pointing at the same
        utterance after speakers are relabelled.
        """
        db.execute("DELETE FROM utterances WHERE meeting_id=?", (meeting_id,))
        db.executemany(
            "INSERT INTO utterances(meeting_id,segment_id,speaker_id,inline_speaker,start_seconds,end_seconds,"
            "text,clean_text) VALUES (?,?,?,?,?,?,?,?)",
            [(meeting_id, item["segment_id"], item["speaker_id"], item["inline_speaker"], item["start"], item["end"],
              item["text"], item["clean_text"]) for item in build_utterances(segments)],
        )

    def list_utterances(self, meeting_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT u.*, s.name AS speaker_name FROM utterances u LEFT JOIN speakers s "
                "ON s.meeting_id=u.meeting_id AND s.speaker_id=u.speaker_id "
                "WHERE u.meeting_id=? ORDER BY u.segment_id", (meeting_id,)
            ).fetchall()
        return [{
            "segment_id": row["segment_id"], "start": row["start_seconds"], "end": row["end_seconds"],
            "speaker_id": row["speaker_id"],
            "speaker_name": row["speaker_name"] or row["speaker_id"] or row["inline_speaker"],
            "text": row["text"], "clean_text": row["clean_text"], "filler_only": row["clean_text"] == "",
        } for row in rows]

    # ----- Audit, evidence and history -----------------------------------------------

    @staticmethod
    def _audit(db, project_id, meeting_id, actor_id, entity_type, entity_id, action,
               previous=None, new=None, reason=None):
        db.execute(
            "INSERT INTO audit_events(id,project_id,meeting_id,actor_id,entity_type,entity_id,action,"
            "previous_values_json,new_values_json,reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (str(uuid4()), project_id, meeting_id, actor_id, entity_type, entity_id, action,
             json.dumps(previous) if previous is not None else None,
             json.dumps(new) if new is not None else None, reason, now()),
        )

    @staticmethod
    def _project_of(db, meeting_id):
        row = db.execute("SELECT project_id FROM meetings WHERE id=?", (meeting_id,)).fetchone()
        return row["project_id"] if row else None

    @staticmethod
    def _add_decision_evidence(db, decision, evidence_type="decision_statement", confidence=None):
        utterance = db.execute(
            "SELECT COALESCE(speaker_id, inline_speaker) AS speaker_id FROM utterances "
            "WHERE meeting_id=? AND segment_id=?",
            (decision["meeting_id"], decision["evidence_segment_id"]),
        ).fetchone()
        evidence_id = str(uuid4())
        db.execute(
            "INSERT INTO evidence(id,meeting_id,segment_id,decision_id,evidence_type,quote,start_seconds,"
            "end_seconds,speaker_id,confidence,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (evidence_id, decision["meeting_id"], decision["evidence_segment_id"], decision["id"],
             evidence_type, decision["evidence_text"], decision["evidence_start"], decision["evidence_end"],
             utterance["speaker_id"] if utterance else None, confidence, decision["owner_id"],
             decision["created_at"]),
        )
        return evidence_id

    def decision_history(self, decision_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT h.*, u.name AS actor_name, e.quote, e.start_seconds AS evidence_start, "
                "e.end_seconds AS evidence_end, e.segment_id AS evidence_segment_id "
                "FROM decision_history h LEFT JOIN users u ON u.id=h.actor_id "
                "LEFT JOIN evidence e ON e.id=h.evidence_id "
                "WHERE h.decision_id=? ORDER BY h.created_at, h.rowid", (decision_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_evidence(self, decision_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM evidence WHERE decision_id=? ORDER BY created_at, rowid", (decision_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_audit(self, project_id, limit=200):
        with self.connection() as db:
            rows = db.execute(
                "SELECT a.*, u.name AS actor_name FROM audit_events a LEFT JOIN users u ON u.id=a.actor_id "
                "WHERE a.project_id=? ORDER BY a.created_at DESC, a.rowid DESC LIMIT ?", (project_id, limit)
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            for key, name in (("previous_values_json", "previous"), ("new_values_json", "new")):
                value = item.pop(key)
                item[name] = json.loads(value) if value else None
            result.append(item)
        return result

    # ----- Project-wide records for the graph -----------------------------------------

    def list_project_decisions(self, project_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT d.* FROM decisions d JOIN meetings m ON m.id=d.meeting_id "
                "WHERE m.project_id=? ORDER BY d.created_at, d.id", (project_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_project_tasks(self, project_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT t.*, d.text AS decision_text, d.status AS decision_status FROM tasks t "
                "LEFT JOIN decisions d ON d.id=t.decision_id "
                "WHERE t.project_id=? AND t.archived_at IS NULL ORDER BY t.created_at, t.id", (project_id,)
            ).fetchall()
            links = db.execute(
                "SELECT tm.task_id, tm.meeting_id FROM task_meetings tm JOIN tasks t ON t.id=tm.task_id "
                "WHERE t.project_id=? ORDER BY tm.linked_at", (project_id,)
            ).fetchall()
        meetings = {}
        for link in links:
            meetings.setdefault(link["task_id"], []).append(link["meeting_id"])
        return [{**dict(row), "meeting_ids": meetings.get(row["id"], [row["meeting_id"]] if row["meeting_id"] else [])}
                for row in rows]

    # ----- Decision dependencies -------------------------------------------------------

    def list_dependencies(self, project_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM decision_dependencies WHERE project_id=? ORDER BY created_at", (project_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def add_dependency(self, project_id, upstream_id, downstream_id, actor_id, source_type="manual"):
        """Record that ``downstream`` depends on ``upstream``; reject self-links and cycles."""
        if upstream_id == downstream_id:
            raise DependencyError("A decision cannot depend on itself.")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            found = db.execute(
                "SELECT d.id, d.meeting_id FROM decisions d JOIN meetings m ON m.id=d.meeting_id "
                "WHERE m.project_id=? AND d.id IN (?,?)", (project_id, upstream_id, downstream_id)
            ).fetchall()
            if len(found) != 2:
                raise DependencyError("Both decisions must belong to this project.")
            edges = [(row[0], row[1]) for row in db.execute(
                "SELECT upstream_decision_id, downstream_decision_id FROM decision_dependencies WHERE project_id=?",
                (project_id,),
            )]
            if (upstream_id, downstream_id) in edges:
                raise DependencyError("This dependency already exists.")
            if would_create_cycle(edges, upstream_id, downstream_id):
                raise DependencyError("This dependency would create a cycle between decisions.")
            created_at = now()
            db.execute(
                "INSERT INTO decision_dependencies(project_id,upstream_decision_id,downstream_decision_id,"
                "source_type,created_by,created_at) VALUES (?,?,?,?,?,?)",
                (project_id, upstream_id, downstream_id, source_type, actor_id, created_at),
            )
            meeting_id = next(row["meeting_id"] for row in found if row["id"] == downstream_id)
            self._audit(db, project_id, meeting_id, actor_id, "dependency", f"{upstream_id}>{downstream_id}",
                        "created", None, {"upstream_decision_id": upstream_id,
                                          "downstream_decision_id": downstream_id, "source_type": source_type})
            row = db.execute(
                "SELECT * FROM decision_dependencies WHERE upstream_decision_id=? AND downstream_decision_id=?",
                (upstream_id, downstream_id),
            ).fetchone()
        return dict(row)

    def remove_dependency(self, project_id, upstream_id, downstream_id, actor_id):
        with self.connection() as db:
            result = db.execute(
                "DELETE FROM decision_dependencies WHERE project_id=? AND upstream_decision_id=? "
                "AND downstream_decision_id=?", (project_id, upstream_id, downstream_id),
            )
            if result.rowcount:
                self._audit(db, project_id, None, actor_id, "dependency", f"{upstream_id}>{downstream_id}",
                            "removed", {"upstream_decision_id": upstream_id,
                                        "downstream_decision_id": downstream_id}, None)
        return result.rowcount == 1

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def record(row):
        if row is None:
            return None
        result = dict(row)
        result["segments"] = json.loads(result["segments"])
        if "participants" in result:
            result["participants"] = json.loads(result["participants"] or "[]")
        return result

    # ----- Projects and membership -------------------------------------------------

    @staticmethod
    def insert_project(db, project_id, name, description, user_id):
        """Create a project inside an open transaction and record its creator as manager."""
        created_at = now()
        db.execute(
            "INSERT INTO projects(id,name,description,created_by,created_at) VALUES (?,?,?,?,?)",
            (project_id, name, description, user_id, created_at),
        )
        db.execute(
            "INSERT INTO project_members(project_id,user_id,role,added_at) VALUES (?,?,?,?)",
            (project_id, user_id, "manager", created_at),
        )

    def assign_unscoped_meetings(self):
        """Migration: give every account a project and place pre-project meetings in it.

        Before projects existed each meeting belonged to one account. Each such
        account receives (or reuses) a project it manages, so access is unchanged.
        """
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
                return
            db.execute("BEGIN IMMEDIATE")
            users = db.execute(
                "SELECT id FROM users u WHERE NOT EXISTS (SELECT 1 FROM project_members p WHERE p.user_id=u.id) "
                "OR EXISTS (SELECT 1 FROM meetings m WHERE m.owner_id=u.id AND m.project_id IS NULL)"
            ).fetchall()
            for (user_id,) in users:
                row = db.execute(
                    "SELECT project_id FROM project_members WHERE user_id=? AND role='manager' "
                    "ORDER BY added_at, project_id LIMIT 1", (user_id,)
                ).fetchone()
                if row:
                    project_id = row[0]
                else:
                    project_id = str(uuid4())
                    self.insert_project(db, project_id, DEFAULT_PROJECT_NAME, "", user_id)
                db.execute("UPDATE meetings SET project_id=? WHERE owner_id=? AND project_id IS NULL",
                           (project_id, user_id))
            self._backfill_task_projects(db)

    @staticmethod
    def project_record(row):
        return dict(row) if row else None

    def create_project(self, project_id, name, description, user_id):
        with self.connection() as db:
            self.insert_project(db, project_id, name, description, user_id)
        return self.get_project(project_id, user_id)

    def get_project(self, project_id, user_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT p.*, pm.role, "
                "(SELECT COUNT(*) FROM project_members x WHERE x.project_id=p.id) AS member_count, "
                "(SELECT COUNT(*) FROM meetings m WHERE m.project_id=p.id) AS meeting_count "
                "FROM projects p JOIN project_members pm ON pm.project_id=p.id AND pm.user_id=? "
                "WHERE p.id=?", (user_id, project_id),
            ).fetchone()
        return self.project_record(row)

    def list_projects(self, user_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT p.*, pm.role, "
                "(SELECT COUNT(*) FROM project_members x WHERE x.project_id=p.id) AS member_count, "
                "(SELECT COUNT(*) FROM meetings m WHERE m.project_id=p.id) AS meeting_count "
                "FROM projects p JOIN project_members pm ON pm.project_id=p.id "
                "WHERE pm.user_id=? ORDER BY pm.added_at, p.name", (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def default_project_id(self, user_id):
        """The project used when a client does not name one: the earliest the user joined."""
        with self.connection() as db:
            row = db.execute(
                "SELECT project_id FROM project_members WHERE user_id=? ORDER BY added_at, project_id LIMIT 1",
                (user_id,),
            ).fetchone()
        return row[0] if row else None

    def update_project(self, project_id, fields):
        allowed = {"name", "description"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("Invalid project update fields")
        with self.connection() as db:
            db.execute(f"UPDATE projects SET {','.join(f'{key}=?' for key in fields)} WHERE id=?",
                       (*fields.values(), project_id))

    def role(self, project_id, user_id):
        if not project_id:
            return None
        with self.connection() as db:
            row = db.execute(
                "SELECT role FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id)
            ).fetchone()
        return row[0] if row else None

    def list_members(self, project_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT pm.user_id, u.name, u.email, pm.role, pm.added_at, "
                "(SELECT COUNT(*) FROM tasks t WHERE t.project_id=pm.project_id AND t.archived_at IS NULL "
                " AND t.assignee_user_id=pm.user_id) AS assigned_tasks "
                "FROM project_members pm JOIN users u ON u.id=pm.user_id "
                "WHERE pm.project_id=? ORDER BY CASE pm.role WHEN 'manager' THEN 0 ELSE 1 END, u.name, u.email",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_member(self, project_id, user_id):
        return next((m for m in self.list_members(project_id) if m["user_id"] == user_id), None)

    def find_user_by_email(self, email):
        with self.connection() as db:
            row = db.execute("SELECT id, name, email FROM users WHERE email=?", (email,)).fetchone()
        return dict(row) if row else None

    def add_member(self, project_id, user_id, role):
        if role not in ROLES:
            raise ValueError("Invalid role")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM project_members WHERE project_id=? AND user_id=?",
                          (project_id, user_id)).fetchone():
                raise MembershipError("This person is already a member of the project.")
            db.execute("INSERT INTO project_members(project_id,user_id,role,added_at) VALUES (?,?,?,?)",
                       (project_id, user_id, role, now()))
            # A returning member resumes responsibility for work still assigned to them.
            self._set_reassignment_flags(db, project_id, user_id, 0)
        return self.get_member(project_id, user_id)

    @staticmethod
    def _manager_count(db, project_id):
        return db.execute("SELECT COUNT(*) FROM project_members WHERE project_id=? AND role='manager'",
                          (project_id,)).fetchone()[0]

    def set_role(self, project_id, user_id, role):
        if role not in ROLES:
            raise ValueError("Invalid role")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT role FROM project_members WHERE project_id=? AND user_id=?",
                                 (project_id, user_id)).fetchone()
            if current is None:
                return None
            if current[0] == "manager" and role != "manager" and self._manager_count(db, project_id) <= 1:
                raise MembershipError("A project must have at least one Project Manager.")
            db.execute("UPDATE project_members SET role=? WHERE project_id=? AND user_id=?",
                       (role, project_id, user_id))
        return self.get_member(project_id, user_id)

    @staticmethod
    def _set_reassignment_flags(db, project_id, user_id, value):
        tasks = db.execute(
            "UPDATE tasks SET needs_reassignment=?, updated_at=? WHERE assignee_user_id=? AND project_id=?",
            (value, now(), user_id, project_id),
        ).rowcount
        decisions = db.execute(
            "UPDATE decisions SET needs_reassignment=? WHERE owner_user_id=? "
            "AND meeting_id IN (SELECT id FROM meetings WHERE project_id=?)",
            (value, user_id, project_id),
        ).rowcount
        return tasks, decisions

    def remove_member(self, project_id, user_id):
        """Remove a member, keep their records and flag them for reassignment (REQ-8)."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT role FROM project_members WHERE project_id=? AND user_id=?",
                                 (project_id, user_id)).fetchone()
            if current is None:
                return None
            if current[0] == "manager" and self._manager_count(db, project_id) <= 1:
                raise MembershipError("A project must have at least one Project Manager.")
            db.execute("DELETE FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id))
            tasks, decisions = self._set_reassignment_flags(db, project_id, user_id, 1)
        return {"flagged_tasks": tasks, "flagged_decisions": decisions}

    # ----- Meetings ------------------------------------------------------------------

    def create(self, meeting_id, title, filename, size, model, owner_id=None, project_id=None, speaker_count=None,
               meeting_date=None, participants=None):
        with self.connection() as db:
            db.execute("INSERT INTO meetings(id,title,filename,created_at,size_bytes,model,owner_id,project_id,speaker_count,"
                       "meeting_date,participants) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (meeting_id, title, filename, now(), size, model, owner_id, project_id, speaker_count,
                        meeting_date, json.dumps(participants or [])))
        return self.get(meeting_id)

    def create_imported_transcript(self, meeting_id, title, filename, size, segments, owner_id, project_id=None,
                                   meeting_date=None, participants=None, pipeline=None, speaker_names=None):
        """Save an imported transcript. ``speaker_names`` maps SPEAKER_nn labels to the names the
        transcript itself gave; a name that matches exactly one project member (by full name, or
        by first name when only one member has it) is linked to that member."""
        imported_at = now()
        with self.connection() as db:
            db.execute(
                "INSERT INTO meetings(id,title,filename,created_at,status,stage,progress,size_bytes,model,language,source_type,"
                "segments,finished_at,owner_id,project_id,meeting_date,participants,pipeline) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (meeting_id, title, filename, imported_at, "completed", "Transcript imported", 100,
                 size, "text-import", "en", "text", json.dumps(segments), imported_at, owner_id, project_id,
                 meeting_date, json.dumps(participants or []), pipeline),
            )
            self._sync_utterances(db, meeting_id, segments)
            if speaker_names:
                members = db.execute(
                    "SELECT u.id, u.name FROM project_members pm JOIN users u ON u.id=pm.user_id WHERE pm.project_id=?",
                    (project_id,),
                ).fetchall() if project_id else []
                for label, name in speaker_names.items():
                    # Full name first; a single first name ("Sara") links only if one member has it.
                    matches = [row["id"] for row in members if row["name"].strip().casefold() == name.casefold()]
                    if not matches and " " not in name:
                        matches = [row["id"] for row in members
                                   if row["name"].strip().split(" ")[0].casefold() == name.casefold()]
                    db.execute(
                        "INSERT INTO speakers(meeting_id,speaker_id,name,member_user_id,updated_at) VALUES (?,?,?,?,?)",
                        (meeting_id, label, name, matches[0] if len(matches) == 1 else None, imported_at),
                    )
        return self.get(meeting_id)

    def get(self, meeting_id):
        with self.connection() as db:
            return self.record(db.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone())

    def list(self, project_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT m.*, u.name AS uploaded_by_name FROM meetings m LEFT JOIN users u ON u.id=m.owner_id "
                "WHERE m.project_id=? ORDER BY m.created_at DESC", (project_id,)
            ).fetchall()
        return [{k: v for k, v in self.record(r).items() if k != "segments"} for r in rows]

    def update(self, meeting_id, **fields):
        allowed = {"status", "stage", "progress", "duration", "processing_seconds", "error",
                   "segments", "started_at", "finished_at", "speaker_job", "speaker_progress",
                   "speaker_error", "diarization", "diarized_at", "fallback_device", "pipeline", "pipeline_error"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("Invalid update fields")
        segments = fields.get("segments")
        if segments is not None:
            fields["segments"] = json.dumps(segments)
        with self.connection() as db:
            db.execute(f"UPDATE meetings SET {','.join(f'{key}=?' for key in fields)} WHERE id=?",
                       (*fields.values(), meeting_id))
            if segments is not None:
                self._sync_utterances(db, meeting_id, segments)

    def create_decision(self, decision_id, meeting_id, owner_id, text, owner, deadline, reason, segment,
                        owner_user_id=None, source="manual", confidence=None, owner_flag=None,
                        deadline_text=None, deadline_unclear=False, extraction_model=None):
        """Save a decision as Active (T1) with its source sentence as evidence (REQ-22)."""
        created_at = now()
        with self.connection() as db:
            db.execute(
                "INSERT INTO decisions(id,meeting_id,owner_id,text,owner,owner_user_id,deadline,reason,evidence_segment_id,"
                "evidence_text,evidence_start,evidence_end,created_at,updated_at,source,confidence,owner_flag,deadline_text,"
                "deadline_unclear,extraction_model) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (decision_id, meeting_id, owner_id, text, owner, owner_user_id, deadline, reason,
                 segment["id"], segment["text"], segment.get("start"), segment.get("end"), created_at, created_at,
                 source, confidence, owner_flag, deadline_text, int(bool(deadline_unclear)), extraction_model),
            )
            row = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
            evidence_id = self._add_decision_evidence(db, row, confidence=confidence)
            db.execute(
                "INSERT INTO decision_history(id,decision_id,meeting_id,evidence_id,actor_id,change_type,"
                "new_status,new_owner,new_deadline,confidence,reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(uuid4()), decision_id, meeting_id, evidence_id, owner_id, "created",
                 row["status"], owner, deadline, confidence,
                 reason if source == "manual" else f"T1 extracted by local model {extraction_model or ''}".strip(),
                 created_at),
            )
            self._audit(db, self._project_of(db, meeting_id), meeting_id, owner_id, "decision", decision_id,
                        "created", None, {"text": text, "owner": owner, "deadline": deadline, "source": source,
                                          "status": row["status"], "evidence_segment_id": segment["id"]})
        return dict(row)

    def get_decision(self, decision_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        return dict(row) if row else None

    def update_decision(self, decision_id, fields, actor_id=None, reason=None):
        """Apply a manual correction and keep the previous values (REQ-55, BR-7).

        Owner, deadline and status changes add a decision_history row; every
        change adds an audit event. Earlier values are never overwritten in history.
        """
        allowed = {"owner", "owner_user_id", "needs_reassignment", "deadline", "text", "reason", "status",
                   "replacement_id", "owner_flag", "deadline_unclear", "deadline_text"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("Invalid decision update fields")
        fields = {**fields, "updated_at": now()}
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
            if before is None:
                return None
            db.execute(f"UPDATE decisions SET {','.join(f'{key}=?' for key in fields)} WHERE id=?",
                       (*fields.values(), decision_id))
            changed = {key: value for key, value in fields.items() if key != "updated_at" and before[key] != value}
            tracked = [key for key in DECISION_HISTORY_FIELDS if key in changed]
            if tracked:
                db.execute(
                    "INSERT INTO decision_history(id,decision_id,meeting_id,actor_id,change_type,"
                    "previous_status,new_status,previous_owner,new_owner,previous_deadline,new_deadline,"
                    "reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid4()), decision_id, None, actor_id, "+".join(tracked),
                     before["status"], fields.get("status", before["status"]),
                     before["owner"], fields.get("owner", before["owner"]),
                     before["deadline"], fields.get("deadline", before["deadline"]), reason, now()),
                )
            if changed:
                self._audit(db, self._project_of(db, before["meeting_id"]), before["meeting_id"], actor_id,
                            "decision", decision_id, "updated",
                            {key: before[key] for key in changed}, changed, reason)
        return self.get_decision(decision_id)

    def list_decisions(self, meeting_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM decisions WHERE meeting_id=? ORDER BY created_at, id", (meeting_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def speaker_samples(segments, limit=3):
        """Pick utterances for a person to recognise a voice: 5–10 s clips first.

        Timed segments inside the 5–10 second band come first (longest first),
        then longer ones (shortest first, they are clipped to 10 s on playback),
        then shorter ones (longest first). Untimed segments come last. The
        result is returned in transcript order.
        """
        def rank(segment):
            start, end = segment.get("start"), segment.get("end")
            if start is None or end is None or end <= start:
                return (3, 0)
            length = end - start
            if 5 <= length <= 10:
                return (0, -length)
            if length > 10:
                return (1, length)
            return (2, -length)

        chosen = sorted(segments, key=lambda segment: (rank(segment), segment["id"]))[:limit]
        return sorted(chosen, key=lambda segment: segment["id"])

    def list_speakers(self, meeting_id):
        meeting = self.get(meeting_id)
        if meeting is None:
            return []
        grouped = {}
        for segment in meeting["segments"]:
            speaker_id = segment.get("speaker_id")
            if speaker_id:
                grouped.setdefault(speaker_id, []).append(segment)
        with self.connection() as db:
            rows = db.execute(
                "SELECT speaker_id,name,member_user_id FROM speakers WHERE meeting_id=?", (meeting_id,)
            ).fetchall()
        names = {row["speaker_id"]: row["name"] for row in rows}
        members = {row["speaker_id"]: row["member_user_id"] for row in rows}
        result = []
        for speaker_id, segments in grouped.items():
            samples = self.speaker_samples(segments)
            best = self.speaker_samples(segments, 1)[0]
            result.append({
                "speaker_id": speaker_id,
                "name": names.get(speaker_id),
                "member_user_id": members.get(speaker_id),
                "utterances": len(segments),
                "talk_seconds": round(sum(
                    max(0.0, item["end"] - item["start"]) for item in segments
                    if item.get("start") is not None and item.get("end") is not None
                ), 1),
                # The best single sample, kept for older clients.
                "sample_segment_id": best["id"],
                "sample_text": best["text"],
                "start": best.get("start"),
                "end": best.get("end"),
                "samples": [
                    {"segment_id": item["id"], "text": item["text"], "start": item.get("start"), "end": item.get("end")}
                    for item in samples
                ],
            })
        return result

    def set_segment_speaker(self, meeting_id, segment_id, speaker_id):
        """Move one utterance to another label, or to a new label when speaker_id is "new".

        Returns the label now on the utterance (None when cleared), or False when
        the utterance or label does not exist. Text, timing and IDs never change.
        """
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT segments FROM meetings WHERE id=?", (meeting_id,)).fetchone()
            if row is None:
                return False
            segments = json.loads(row["segments"])
            target = next((item for item in segments if item["id"] == segment_id), None)
            if target is None:
                return False
            labels = {item.get("speaker_id") for item in segments if item.get("speaker_id")}
            if speaker_id == "new":
                number = 0
                while f"SPEAKER_{number:02d}" in labels:
                    number += 1
                speaker_id = f"SPEAKER_{number:02d}"
            elif speaker_id is not None and speaker_id not in labels:
                return False
            previous = target.get("speaker_id")
            target["speaker_id"] = speaker_id
            db.execute("UPDATE meetings SET segments=? WHERE id=?", (json.dumps(segments), meeting_id))
            self._sync_utterances(db, meeting_id, segments)
            if previous and previous != speaker_id and not any(item.get("speaker_id") == previous for item in segments):
                db.execute("DELETE FROM speakers WHERE meeting_id=? AND speaker_id=?", (meeting_id, previous))
        return speaker_id

    def request_diarization(self, meeting_id, speaker_count=None):
        """Queue speaker identification for a completed audio meeting."""
        with self.connection() as db:
            result = db.execute(
                "UPDATE meetings SET speaker_job='queued',speaker_progress=0,speaker_error=NULL,speaker_count=? "
                "WHERE id=? AND status='completed' AND source_type='audio' "
                "AND (speaker_job IS NULL OR speaker_job='failed')",
                (speaker_count, meeting_id),
            )
        return result.rowcount == 1

    def claim_speaker_job(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id FROM meetings WHERE speaker_job='queued' AND status='completed' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if not row:
                return None
            db.execute("UPDATE meetings SET speaker_job='processing',speaker_progress=0,speaker_error=NULL WHERE id=?",
                       (row["id"],))
        return self.get(row["id"])

    def finish_diarization(self, meeting_id, segments, backend):
        """Replace speaker labels from a finished speaker job; earlier names no longer apply."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            result = db.execute(
                "UPDATE meetings SET segments=?,speaker_job=NULL,speaker_progress=100,speaker_error=NULL,"
                "diarization=?,diarized_at=? WHERE id=? AND speaker_job='processing'",
                (json.dumps(segments), backend, now(), meeting_id),
            )
            if result.rowcount != 1:
                return False
            self._sync_utterances(db, meeting_id, segments)
            db.execute("DELETE FROM speakers WHERE meeting_id=?", (meeting_id,))
        return True

    def fail_diarization(self, meeting_id, message):
        with self.connection() as db:
            db.execute("UPDATE meetings SET speaker_job='failed',speaker_error=? WHERE id=?", (message, meeting_id))

    def map_speaker(self, meeting_id, speaker_id, name, member_user_id=None):
        with self.connection() as db:
            db.execute(
                "INSERT INTO speakers(meeting_id,speaker_id,name,member_user_id,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(meeting_id,speaker_id) DO UPDATE SET name=excluded.name,"
                "member_user_id=excluded.member_user_id,updated_at=excluded.updated_at",
                (meeting_id, speaker_id, name, member_user_id, now()),
            )
        return next(item for item in self.list_speakers(meeting_id) if item["speaker_id"] == speaker_id)

    def merge_speakers(self, meeting_id, source_id, target_id):
        meeting = self.get(meeting_id)
        if meeting is None:
            return False
        segment_ids = {item.get("speaker_id") for item in meeting["segments"]}
        if source_id == target_id or source_id not in segment_ids or target_id not in segment_ids:
            return False
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            source = db.execute(
                "SELECT name,member_user_id FROM speakers WHERE meeting_id=? AND speaker_id=?", (meeting_id, source_id)
            ).fetchone()
            target = db.execute(
                "SELECT name,member_user_id FROM speakers WHERE meeting_id=? AND speaker_id=?", (meeting_id, target_id)
            ).fetchone()
            segments = [
                {**item, "speaker_id": target_id if item.get("speaker_id") == source_id else item.get("speaker_id")}
                for item in meeting["segments"]
            ]
            db.execute("UPDATE meetings SET segments=? WHERE id=?", (json.dumps(segments), meeting_id))
            self._sync_utterances(db, meeting_id, segments)
            if source and source["name"] and (not target or not target["name"]):
                db.execute(
                    "INSERT INTO speakers(meeting_id,speaker_id,name,member_user_id,updated_at) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(meeting_id,speaker_id) DO UPDATE SET name=excluded.name,"
                    "member_user_id=excluded.member_user_id,updated_at=excluded.updated_at",
                    (meeting_id, target_id, source["name"], source["member_user_id"], now()),
                )
            db.execute("DELETE FROM speakers WHERE meeting_id=? AND speaker_id=?", (meeting_id, source_id))
        return True

    def create_task(self, task_id, meeting_id, owner_id, decision_id, title, description, assignee, due_date, status,
                    assignee_user_id=None, project_id=None, source="Manual", extra_meeting_ids=(), evidence=None):
        """Create a task in a project, optionally linked to one or more meetings (REQ-52).

        ``meeting_id`` may be None for a standalone task that is linked later.
        """
        created_at = now()
        with self.connection() as db:
            if project_id is None and meeting_id:
                project_id = self._project_of(db, meeting_id)
            db.execute(
                "INSERT INTO tasks(id,project_id,meeting_id,owner_id,decision_id,title,description,assignee,assignee_user_id,"
                "due_date,status,source,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, project_id, meeting_id, owner_id, decision_id, title, description, assignee,
                 assignee_user_id, due_date, status, source, created_at, created_at),
            )
            for linked in dict.fromkeys([meeting_id, *extra_meeting_ids]):
                if linked:
                    db.execute("INSERT OR IGNORE INTO task_meetings(task_id,meeting_id,linked_at) VALUES (?,?,?)",
                               (task_id, linked, created_at))
            if evidence:
                db.execute(
                    "INSERT INTO evidence(id,meeting_id,segment_id,task_id,evidence_type,quote,start_seconds,"
                    "end_seconds,speaker_id,confidence,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid4()), evidence["meeting_id"], evidence["segment_id"], task_id, "task_statement",
                     evidence["quote"], evidence.get("start"), evidence.get("end"), evidence.get("speaker_id"),
                     None, owner_id, created_at))
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            self._audit(db, project_id, meeting_id, owner_id, "task", task_id, "created",
                        None, {key: row[key] for key in TASK_AUDIT_FIELDS})
        return {**dict(row), "meeting_ids": self.task_meeting_ids(task_id)}

    def list_tasks(self, meeting_id):
        """Active tasks linked to a meeting, including standalone tasks linked to it later."""
        with self.connection() as db:
            rows = db.execute(
                "SELECT t.* FROM tasks t WHERE t.archived_at IS NULL AND (t.meeting_id=? OR EXISTS "
                "(SELECT 1 FROM task_meetings tm WHERE tm.task_id=t.id AND tm.meeting_id=?)) "
                "ORDER BY t.created_at, t.id", (meeting_id, meeting_id)
            ).fetchall()
            links = {}
            for link in db.execute(
                "SELECT task_id, meeting_id FROM task_meetings WHERE task_id IN "
                "(SELECT task_id FROM task_meetings WHERE meeting_id=?) ORDER BY linked_at", (meeting_id,)
            ):
                links.setdefault(link[0], []).append(link[1])
        return [{**dict(row), "meeting_ids": links.get(row["id"], [meeting_id])} for row in rows]

    def get_task(self, task_id):
        """An active task; archived tasks are kept for history but no longer served."""
        with self.connection() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=? AND archived_at IS NULL", (task_id,)).fetchone()
        return dict(row) if row else None

    def update_task(self, task_id, fields, actor_id=None, reason=None):
        allowed = {"decision_id", "title", "description", "assignee", "assignee_user_id",
                   "needs_reassignment", "due_date", "status"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("Invalid task update fields")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT * FROM tasks WHERE id=? AND archived_at IS NULL", (task_id,)).fetchone()
            if before is None:
                return None
            changed = {key: value for key, value in fields.items() if before[key] != value}
            db.execute(
                f"UPDATE tasks SET {','.join(f'{key}=?' for key in {**fields, 'updated_at': None})} WHERE id=?",
                (*fields.values(), now(), task_id),
            )
            if changed:
                self._audit(db, before["project_id"], before["meeting_id"], actor_id,
                            "task", task_id, "updated", {key: before[key] for key in changed}, changed, reason)
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return {**dict(row), "meeting_ids": self.task_meeting_ids(task_id)}

    def delete_task(self, task_id, actor_id=None):
        """Delete a task with no history; archive one that has history or evidence (REQ-55).

        Returns "deleted", "archived" or None when the task does not exist.
        """
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            task = db.execute("SELECT * FROM tasks WHERE id=? AND archived_at IS NULL", (task_id,)).fetchone()
            if task is None:
                return None
            project_id = task["project_id"]
            has_history = task["source"] != "Manual" or db.execute(
                "SELECT 1 FROM audit_events WHERE entity_type='task' AND entity_id=? AND action<>'created' "
                "UNION SELECT 1 FROM evidence WHERE task_id=? LIMIT 1", (task_id, task_id),
            ).fetchone()
            snapshot = {key: task[key] for key in TASK_AUDIT_FIELDS}
            if has_history:
                db.execute("UPDATE tasks SET archived_at=?,updated_at=? WHERE id=?", (now(), now(), task_id))
                self._audit(db, project_id, task["meeting_id"], actor_id, "task", task_id, "archived", snapshot, None)
                return "archived"
            db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            db.execute("DELETE FROM task_meetings WHERE task_id=?", (task_id,))
            self._audit(db, project_id, task["meeting_id"], actor_id, "task", task_id, "deleted", snapshot, None)
            return "deleted"

    def claim(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM meetings WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE meetings SET status='processing',stage='Checking audio',started_at=?,error=NULL WHERE id=?",
                       (now(), row["id"]))
        return self.get(row["id"])

    def delete(self, meeting_id):
        """Serialize deletion against job claiming; retain only an ID for file cleanup.

        Authorization (project role) is checked by the API before calling this.
        """
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM meetings WHERE id=?", (meeting_id,)).fetchone()
            if row is None:
                return None
            db.execute("INSERT OR IGNORE INTO pending_deletions VALUES (?)", (meeting_id,))
            # Removing a meeting removes everything derived from its recording,
            # including the history and audit rows that quote it.
            decisions = "SELECT id FROM decisions WHERE meeting_id=:m"
            # Tasks created in this meeting and not linked to any other meeting are
            # removed with it; tasks linked elsewhere (or created standalone) are kept.
            doomed = [r[0] for r in db.execute(
                "SELECT t.id FROM tasks t WHERE (t.meeting_id=:m AND NOT EXISTS (SELECT 1 FROM task_meetings x "
                "WHERE x.task_id=t.id)) OR (EXISTS (SELECT 1 FROM task_meetings own WHERE own.task_id=t.id "
                "AND own.meeting_id=:m AND own.linked_at=t.created_at) AND NOT EXISTS (SELECT 1 FROM task_meetings o "
                "WHERE o.task_id=t.id AND o.meeting_id<>:m))", {"m": meeting_id})]
            tasks = "SELECT value FROM json_each(:t)"
            kept = db.execute("SELECT DISTINCT task_id FROM task_meetings WHERE meeting_id=:m "
                              f"AND task_id NOT IN ({tasks})", {"m": meeting_id, "t": json.dumps(doomed)}).fetchall()
            for statement in (
                f"DELETE FROM decision_dependencies WHERE upstream_decision_id IN ({decisions}) "
                f"OR downstream_decision_id IN ({decisions})",
                f"DELETE FROM review_items WHERE decision_id IN ({decisions}) OR task_id IN ({tasks}) OR meeting_id=:m",
                f"DELETE FROM alerts WHERE decision_id IN ({decisions}) OR task_id IN ({tasks})",
                f"DELETE FROM dependency_targets WHERE decision_id IN ({decisions}) OR meeting_id=:m",
                f"DELETE FROM decision_history WHERE decision_id IN ({decisions})",
                f"DELETE FROM evidence WHERE task_id IN ({tasks})",
                f"DELETE FROM task_meetings WHERE task_id IN ({tasks}) OR meeting_id=:m",
                f"DELETE FROM evidence WHERE meeting_id=:m OR decision_id IN ({decisions})",
                f"DELETE FROM audit_events WHERE meeting_id=:m OR entity_id IN ({decisions}) "
                f"OR entity_id IN ({tasks})",
                "DELETE FROM utterances WHERE meeting_id=:m",
                f"DELETE FROM tasks WHERE id IN ({tasks})",
            ):
                db.execute(statement, {"m": meeting_id, "t": json.dumps(doomed)})
            for (task_id,) in kept:
                other = db.execute("SELECT meeting_id FROM task_meetings WHERE task_id=? ORDER BY linked_at LIMIT 1",
                                   (task_id,)).fetchone()
                db.execute("UPDATE tasks SET meeting_id=?, decision_id=CASE WHEN decision_id IN "
                           "(SELECT id FROM decisions WHERE meeting_id=?) THEN NULL ELSE decision_id END WHERE id=?",
                           (other[0] if other else None, meeting_id, task_id))
            db.execute("DELETE FROM decisions WHERE meeting_id=?", (meeting_id,))
            db.execute("DELETE FROM speakers WHERE meeting_id=?", (meeting_id,))
            db.execute("DELETE FROM meetings WHERE id=?", (meeting_id,))
            return row["status"]

    def pending_deletions(self):
        with self.connection() as db:
            return [row[0] for row in db.execute("SELECT id FROM pending_deletions")]

    def finish_deletion(self, meeting_id):
        with self.connection() as db:
            db.execute("DELETE FROM pending_deletions WHERE id=?", (meeting_id,))

    def recover(self):
        with self.connection() as db:
            db.execute("DELETE FROM utterances WHERE meeting_id IN (SELECT id FROM meetings WHERE status='processing')")
            db.execute("UPDATE meetings SET status='queued',stage='Resuming after restart',progress=0,segments='[]' WHERE status='processing'")
            db.execute("UPDATE meetings SET speaker_job='queued',speaker_progress=0 WHERE speaker_job='processing'")
        self.recover_pipeline()

    def retry(self, meeting_id):
        with self.connection() as db:
            result = db.execute("UPDATE meetings SET status='queued',stage='Waiting for transcription',progress=0,error=NULL,segments='[]',started_at=NULL,finished_at=NULL,processing_seconds=NULL,speaker_job=NULL,speaker_error=NULL,speaker_progress=0 WHERE id=? AND status='failed'", (meeting_id,))
            if result.rowcount == 1:
                db.execute("DELETE FROM utterances WHERE meeting_id=?", (meeting_id,))
            return result.rowcount == 1

    def heartbeat(self):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO service_state VALUES ('worker',?)", (now(),))

    def worker_alive(self):
        with self.connection() as db:
            row = db.execute("SELECT updated_at FROM service_state WHERE name='worker'").fetchone()
        return bool(row and (datetime.now(timezone.utc) - datetime.fromisoformat(row[0])).total_seconds() < 20)
