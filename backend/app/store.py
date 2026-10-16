"""Persistence boundary. SQLite now; replace this module for PostgreSQL later."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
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
                    segments TEXT NOT NULL DEFAULT '[]',
                    started_at TEXT, finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS service_state (
                    name TEXT PRIMARY KEY, updated_at TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {r[1] for r in db.execute("PRAGMA table_info(meetings)")}
            if "owner_id" not in columns:
                db.execute("ALTER TABLE meetings ADD COLUMN owner_id TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS meetings_owner ON meetings(owner_id)")
            db.execute("PRAGMA user_version=2")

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
        return result

    def create(self, meeting_id, title, filename, size, model, owner_id=None):
        with self.connection() as db:
            db.execute("INSERT INTO meetings(id,title,filename,created_at,size_bytes,model,owner_id) VALUES (?,?,?,?,?,?,?)",
                       (meeting_id, title, filename, now(), size, model, owner_id))
        return self.get(meeting_id)

    def get(self, meeting_id):
        with self.connection() as db:
            return self.record(db.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone())

    def list(self, owner_id):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM meetings WHERE owner_id=? ORDER BY created_at DESC", (owner_id,)).fetchall()
        return [{k: v for k, v in self.record(r).items() if k != "segments"} for r in rows]

    def update(self, meeting_id, **fields):
        allowed = {"status", "stage", "progress", "duration", "processing_seconds", "error",
                   "segments", "started_at", "finished_at"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("Invalid update fields")
        if "segments" in fields:
            fields["segments"] = json.dumps(fields["segments"])
        with self.connection() as db:
            db.execute(f"UPDATE meetings SET {','.join(f'{key}=?' for key in fields)} WHERE id=?",
                       (*fields.values(), meeting_id))

    def claim(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM meetings WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE meetings SET status='processing',stage='Checking audio',started_at=?,error=NULL WHERE id=?",
                       (now(), row["id"]))
        return self.get(row["id"])

    def recover(self):
        with self.connection() as db:
            db.execute("UPDATE meetings SET status='queued',stage='Resuming after restart',progress=0,segments='[]' WHERE status='processing'")

    def retry(self, meeting_id):
        with self.connection() as db:
            result = db.execute("UPDATE meetings SET status='queued',stage='Waiting for transcription',progress=0,error=NULL,segments='[]',started_at=NULL,finished_at=NULL,processing_seconds=NULL WHERE id=? AND status='failed'", (meeting_id,))
            return result.rowcount == 1

    def heartbeat(self):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO service_state VALUES ('worker',?)", (now(),))

    def worker_alive(self):
        with self.connection() as db:
            row = db.execute("SELECT updated_at FROM service_state WHERE name='worker'").fetchone()
        return bool(row and (datetime.now(timezone.utc) - datetime.fromisoformat(row[0])).total_seconds() < 20)
