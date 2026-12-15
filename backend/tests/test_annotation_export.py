import csv

import pytest

from backend.app.store import Store
from scripts.export_annotation_template import LABEL_FIELDS, export_annotation_template


def completed_meeting(store, meeting_id, segments):
    store.create(meeting_id, meeting_id, "meeting.wav", 100, "base.en", "owner")
    store.update(meeting_id, status="completed", segments=segments)


def test_export_contains_only_selected_segments_and_blank_labels(tmp_path):
    database = tmp_path / "meetings.db"
    store = Store(database)
    completed_meeting(store, "meeting-a", [
        {"id": 0, "start": 1.25, "end": 2.5, "text": "We should ship the release."},
        {"id": 1, "start": 2.6, "end": 3.2, "text": "I can own that."},
    ])
    completed_meeting(store, "meeting-b", [
        {"id": 0, "start": 0, "end": 1, "text": "This should not be exported."},
    ])
    output = tmp_path / "annotations.csv"

    count = export_annotation_template(database, ["meeting-a", "meeting-a"], output)

    with output.open(encoding="utf-8-sig", newline="") as csv_file:
        rows = list(csv.DictReader(csv_file))
    assert count == 2
    assert [row["utterance_key"] for row in rows] == ["meeting-a:0", "meeting-a:1"]
    assert rows[0]["start_seconds"] == "1.25"
    assert rows[0]["text"] == "We should ship the release."
    assert all(row[field] == "" for row in rows for field in LABEL_FIELDS)


def test_export_rejects_unknown_or_incomplete_meetings_without_output(tmp_path):
    database = tmp_path / "meetings.db"
    store = Store(database)
    store.create("queued", "Queued", "meeting.wav", 100, "base.en", "owner")
    output = tmp_path / "annotations.csv"

    with pytest.raises(ValueError, match="Meeting not found"):
        export_annotation_template(database, ["missing"], output)
    with pytest.raises(ValueError, match="not completed"):
        export_annotation_template(database, ["queued"], output)
    assert not output.exists()


def test_export_does_not_overwrite_without_force(tmp_path):
    database = tmp_path / "meetings.db"
    store = Store(database)
    completed_meeting(store, "meeting-a", [{"id": 0, "start": 0, "end": 1, "text": "Source words."}])
    output = tmp_path / "annotations.csv"
    output.write_text("keep this file", encoding="utf-8")

    with pytest.raises(FileExistsError, match="--force"):
        export_annotation_template(database, ["meeting-a"], output)
    assert output.read_text(encoding="utf-8") == "keep this file"