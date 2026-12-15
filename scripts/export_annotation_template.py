"""Export selected completed meeting segments as an unlabeled annotation CSV."""
import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path


SOURCE_FIELDS = (
    "utterance_key",
    "meeting_id",
    "segment_id",
    "start_seconds",
    "end_seconds",
    "text",
)
LABEL_FIELDS = (
    "speaker_label",
    "speaker_name",
    "is_decision",
    "decision_id",
    "decision_text",
    "owner",
    "deadline",
    "reason",
    "tasks",
    "dependencies",
    "linked_decision_id",
    "update_type",
    "status",
    "annotator",
    "notes",
)
FIELDNAMES = (*SOURCE_FIELDS, *LABEL_FIELDS)


def export_annotation_template(database: Path, meeting_ids: list[str], output: Path, force: bool = False) -> int:
    database = database.resolve()
    output = output.resolve()
    if not database.is_file():
        raise FileNotFoundError(f"Database does not exist: {database}")
    if output.exists() and not force:
        raise FileExistsError(f"Output already exists; choose a new path or pass --force: {output}")
    if not meeting_ids:
        raise ValueError("Select at least one meeting ID.")

    rows = []
    database_uri = f"{database.as_uri()}?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        for meeting_id in dict.fromkeys(meeting_ids):
            meeting = connection.execute(
                "SELECT id, status, segments FROM meetings WHERE id=?", (meeting_id,)
            ).fetchone()
            if meeting is None:
                raise ValueError(f"Meeting not found: {meeting_id}")
            if meeting["status"] != "completed":
                raise ValueError(f"Meeting is not completed: {meeting_id}")
            segments = json.loads(meeting["segments"])
            if not segments:
                raise ValueError(f"Meeting has no transcript segments: {meeting_id}")
            for segment in segments:
                rows.append({
                    "utterance_key": f"{meeting_id}:{segment['id']}",
                    "meeting_id": meeting_id,
                    "segment_id": segment["id"],
                    "start_seconds": segment["start"],
                    "end_seconds": segment["end"],
                    "text": segment["text"],
                    **{field: "" for field in LABEL_FIELDS},
                })

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path, help="Existing local DecisionTrail SQLite database")
    parser.add_argument("--meeting-id", required=True, action="append", help="Meeting ID to include; repeat for multiple meetings")
    parser.add_argument("--output", required=True, type=Path, help="New CSV path for the annotation template")
    parser.add_argument("--force", action="store_true", help="Replace an existing output file")
    args = parser.parse_args()
    try:
        count = export_annotation_template(args.database, args.meeting_id, args.output, args.force)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"Could not export annotation template: {error}", file=sys.stderr)
        return 1
    print(f"Exported {count} unlabeled utterances to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())