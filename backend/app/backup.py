"""Backup and restore (SRS 4.15, UC-15, REQ-61..REQ-64, SR-4).

A backup is one ZIP in ``data/backups``: a consistent SQLite snapshot made with
the online backup API (safe while the API and worker are running), the original
uploads and the normalized audio, plus a manifest with counts and a SHA-256 of
the database. Each backup is verified after it is written.

A restore puts the application in maintenance mode, takes a snapshot of the
current data, replaces the database contents through the backup API (so open
connections in other processes stay valid) and the uploaded files, and rolls
back to the snapshot if anything fails. The graph is a projection of the
database, so it is re-synchronised by the restore itself.
"""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

FOLDERS = ("uploads", "audio")
NAME_FORMAT = "decisiontrail-%Y%m%d-%H%M%S"
# Sessions are kept across a restore so the administrator stays signed in.
PRESERVED_TABLES = ("sessions",)


class BackupError(RuntimeError):
    """A backup or restore could not be completed; the message is shown to the administrator."""


def backup_dir(data_dir):
    path = Path(data_dir) / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _folder_size(path):
    return sum(item.stat().st_size for item in Path(path).rglob("*") if item.is_file()) if Path(path).is_dir() else 0


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _snapshot_database(db_path, target):
    source = sqlite3.connect(db_path, timeout=30)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()


def _counts(db_file):
    db = sqlite3.connect(db_file)
    try:
        counts = {}
        for table in ("users", "projects", "meetings", "decisions", "tasks", "evidence", "decision_history"):
            try:
                counts[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.Error:
                counts[table] = 0
        return counts
    finally:
        db.close()


def create_backup(data_dir, db_path, kind="manual", actor=None):
    """Write and verify one backup; return its listing entry."""
    data_dir = Path(data_dir)
    folder = backup_dir(data_dir)
    needed = Path(db_path).stat().st_size + sum(_folder_size(data_dir / name) for name in FOLDERS)
    if shutil.disk_usage(folder).free < needed * 1.1 + 50 * 1024 * 1024:
        raise BackupError("Not enough disk space for the backup.")
    stamp = datetime.now(timezone.utc)
    name = stamp.strftime(NAME_FORMAT) + ("" if kind == "manual" else f"-{kind}")
    path = folder / f"{name}.zip"
    suffix = 1
    while path.exists():
        path = folder / f"{name}-{suffix}.zip"
        suffix += 1
    with tempfile.TemporaryDirectory(dir=folder) as work:
        snapshot = Path(work) / "decisiontrail.db"
        _snapshot_database(db_path, snapshot)
        db = sqlite3.connect(snapshot)
        try:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("The database snapshot failed its integrity check.")
        finally:
            db.close()
        manifest = {"created_at": stamp.isoformat(), "kind": kind, "created_by": actor,
                    "database_sha256": _sha256(snapshot), "counts": _counts(snapshot), "files": 0}
        partial = path.with_suffix(".partial")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            archive.write(snapshot, "decisiontrail.db")
            for folder_name in FOLDERS:
                source = data_dir / folder_name
                if not source.is_dir():
                    continue
                for item in sorted(source.rglob("*")):
                    if item.is_file():
                        try:
                            archive.write(item, f"{folder_name}/{item.relative_to(source).as_posix()}",
                                          compress_type=zipfile.ZIP_STORED)
                            manifest["files"] += 1
                        except (PermissionError, FileNotFoundError):
                            # A file being written or deleted by the worker; it is not yet final.
                            continue
            archive.writestr("manifest.json", json.dumps(manifest, indent=2))
        verify_backup(partial)
        partial.replace(path)
    return describe(path)


def verify_backup(path):
    """Check archive CRCs, the manifest and the database hash. Returns the manifest."""
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad:
                raise BackupError(f"The backup is damaged ({bad}).")
            manifest = json.loads(archive.read("manifest.json"))
            digest = hashlib.sha256(archive.read("decisiontrail.db")).hexdigest()
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise BackupError("The backup file is not a valid DecisionTrail backup.") from exc
    if digest != manifest.get("database_sha256"):
        raise BackupError("The backup database does not match its recorded checksum.")
    return manifest


def describe(path):
    path = Path(path)
    entry = {"name": path.name, "size_bytes": path.stat().st_size,
             "modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()}
    try:
        manifest = verify_backup(path)
        entry.update(status="verified", created_at=manifest.get("created_at"), kind=manifest.get("kind"),
                     counts=manifest.get("counts"), files=manifest.get("files"))
    except BackupError as exc:
        entry.update(status="damaged", error=str(exc))
    return entry


def list_backups(data_dir):
    return [describe(path) for path in sorted(backup_dir(data_dir).glob("*.zip"), reverse=True)]


def resolve(data_dir, name):
    folder = backup_dir(data_dir)
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or path.suffix != ".zip" or not path.is_file():
        raise BackupError("Backup not found.")
    return path


def latest_age_hours(data_dir):
    backups = sorted(backup_dir(data_dir).glob("*.zip"), key=lambda item: item.stat().st_mtime)
    if not backups:
        return None
    return (datetime.now(timezone.utc).timestamp() - backups[-1].stat().st_mtime) / 3600


def _preserved_rows(db_path):
    db = sqlite3.connect(db_path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        rows = {}
        for table in PRESERVED_TABLES:
            try:
                rows[table] = [dict(row) for row in db.execute(f"SELECT * FROM {table}")]
            except sqlite3.Error:
                rows[table] = []
        return rows
    finally:
        db.close()


def _load_database(source_file, db_path, preserved=None):
    """Replace the live database's contents with ``source_file`` through the backup API."""
    source = sqlite3.connect(source_file)
    destination = sqlite3.connect(db_path, timeout=60)
    try:
        source.backup(destination)
        for table, rows in (preserved or {}).items():
            try:
                columns = {row[1] for row in destination.execute(f"PRAGMA table_info({table})")}
                for row in rows:
                    names = [name for name in row if name in columns]
                    if names:
                        destination.execute(
                            f"INSERT OR REPLACE INTO {table}({','.join(names)}) VALUES ({','.join('?' * len(names))})",
                            [row[name] for name in names])
                destination.commit()
            except sqlite3.Error:
                destination.rollback()  # keeping sessions is a convenience; never fail a restore for it
    finally:
        destination.close()
        source.close()


def _replace_folders(extracted_root, data_dir, holding):
    for name in FOLDERS:
        live = Path(data_dir) / name
        if live.exists():
            shutil.move(str(live), str(Path(holding) / name))
        restored = Path(extracted_root) / name
        if restored.is_dir():
            shutil.move(str(restored), str(live))
        else:
            live.mkdir(parents=True, exist_ok=True)


def restore_backup(data_dir, db_path, name, actor=None, on_snapshot=None):
    """Restore one backup with snapshot-and-rollback. Returns {"restored", "snapshot"}."""
    data_dir = Path(data_dir)
    path = resolve(data_dir, name)
    verify_backup(path)
    snapshot = create_backup(data_dir, db_path, kind="pre-restore", actor=actor)
    if on_snapshot:
        on_snapshot(snapshot)
    preserved = _preserved_rows(db_path)
    folder = backup_dir(data_dir)
    with tempfile.TemporaryDirectory(dir=folder) as work:
        extracted = Path(work) / "restore"
        holding = Path(work) / "previous"
        holding.mkdir()
        try:
            with zipfile.ZipFile(path) as archive:
                archive.extractall(extracted)
            db = sqlite3.connect(extracted / "decisiontrail.db")
            try:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError("The backup database failed its integrity check.")
            finally:
                db.close()
            _load_database(extracted / "decisiontrail.db", db_path, preserved)
            _replace_folders(extracted, data_dir, holding)
        except Exception as exc:
            _rollback(data_dir, db_path, resolve(data_dir, snapshot["name"]), holding, preserved)
            raise BackupError("Restore failed; the system has been returned to its previous state.") from exc
    return {"restored": path.name, "snapshot": snapshot["name"]}


def _rollback(data_dir, db_path, snapshot_path, holding, preserved):
    with tempfile.TemporaryDirectory(dir=backup_dir(data_dir)) as work:
        with zipfile.ZipFile(snapshot_path) as archive:
            archive.extractall(work)
        _load_database(Path(work) / "decisiontrail.db", db_path, preserved)
        for name in FOLDERS:
            live = Path(data_dir) / name
            kept = Path(holding) / name
            if kept.exists():
                if live.exists():
                    shutil.rmtree(live, ignore_errors=True)
                shutil.move(str(kept), str(live))
            elif (Path(work) / name).is_dir():
                if live.exists():
                    shutil.rmtree(live, ignore_errors=True)
                shutil.move(str(Path(work) / name), str(live))
