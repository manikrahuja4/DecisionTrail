import io
import wave

import pytest
from fastapi.testclient import TestClient

from backend.app.diarization import align_speakers
from backend.app.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as test_client:
        test_client.headers["X-DecisionTrail-Request"] = "1"
        code = (tmp_path / "owner-setup-code.txt").read_text()
        response = test_client.post("/api/auth/register", json={
            "name": "Test owner",
            "email": "owner@example.com",
            "password": "a-long-test-passphrase",
            "setup_code": code,
        })
        assert response.status_code == 201
        yield test_client


def audio_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * 16000)
    return output.getvalue()


def create_diarized_meeting(client):
    response = client.post("/api/meetings", files={
        "file": ("meeting.wav", audio_bytes(), "audio/wav"),
    })
    meeting = response.json()
    client.app.state.store.update(
        meeting["id"],
        status="completed",
        segments=[
            {"id": 0, "start": 0.0, "end": 1.0, "text": "I will send the draft.", "speaker_id": "SPEAKER_00"},
            {"id": 1, "start": 1.0, "end": 2.0, "text": "I will review it.", "speaker_id": "SPEAKER_01"},
        ],
    )
    return meeting["id"]


def test_diarization_alignment_preserves_segments_and_assigns_stable_labels():
    source = [{"id": 0, "start": 1.0, "end": 2.0, "text": "First."},
              {"id": 1, "start": 3.0, "end": 4.0, "text": "Second."},
              {"id": 2, "start": None, "end": None, "text": "Untimed."}]
    turns = [
        {"start": 3.0, "end": 4.0, "label": "B"},
        {"start": 1.0, "end": 2.0, "label": "A"},
    ]

    result = align_speakers(source, turns)

    assert [item["speaker_id"] for item in result] == ["SPEAKER_00", "SPEAKER_01", None]
    assert [{key: item[key] for key in ("id", "start", "end", "text")} for item in result] == source


def test_speaker_mapping_persists_and_merge_preserves_evidence(client):
    meeting_id = create_diarized_meeting(client)
    speakers = client.get(f"/api/meetings/{meeting_id}/speakers").json()
    assert [speaker["speaker_id"] for speaker in speakers] == ["SPEAKER_00", "SPEAKER_01"]

    mapped = client.patch(
        f"/api/meetings/{meeting_id}/speakers/SPEAKER_00",
        json={"name": "Mina"},
    )
    assert mapped.status_code == 200
    assert mapped.json()["name"] == "Mina"
    assert client.app.state.store.get(meeting_id)["segments"][0]["speaker_id"] == "SPEAKER_00"

    merged = client.post(f"/api/meetings/{meeting_id}/speakers/merge", json={
        "source_id": "SPEAKER_01",
        "target_id": "SPEAKER_00",
    })
    assert merged.status_code == 200
    assert len(merged.json()) == 1
    saved_segments = client.app.state.store.get(meeting_id)["segments"]
    assert [item["speaker_id"] for item in saved_segments] == ["SPEAKER_00", "SPEAKER_00"]
    assert [item["id"] for item in saved_segments] == [0, 1]
    assert [item["start"] for item in saved_segments] == [0.0, 1.0]
    assert merged.json()[0]["name"] == "Mina"


def test_speaker_mapping_and_extraction_are_owner_scoped(client):
    meeting_id = create_diarized_meeting(client)
    result = client.post(f"/api/meetings/{meeting_id}/extract")
    assert result.status_code == 202
    assert result.json()["pipeline"] == "extraction_queued"
    assert result.json()["pipeline_label"] == "Processing Decisions"
    assert client.post(f"/api/meetings/{meeting_id}/extract").status_code == 409

    client.post("/api/auth/logout")
    response = client.post("/api/auth/register", json={
        "name": "Other owner",
        "email": "other@example.com",
        "password": "another-test-passphrase",
    })
    assert response.status_code == 201
    assert client.get(f"/api/meetings/{meeting_id}/speakers").status_code == 404
    assert client.post(f"/api/meetings/{meeting_id}/extract").status_code == 404


def test_speaker_mapping_rejects_unknown_labels_and_self_merge(client):
    meeting_id = create_diarized_meeting(client)
    assert client.patch(
        f"/api/meetings/{meeting_id}/speakers/UNKNOWN", json={"name": "Mina"},
    ).status_code == 404
    assert client.post(f"/api/meetings/{meeting_id}/speakers/merge", json={
        "source_id": "SPEAKER_00", "target_id": "SPEAKER_00",
    }).status_code == 422


def test_text_imports_queue_processing_and_missing_runtime_leaves_extraction_pending(client, monkeypatch):
    from backend.app import pipeline
    from backend.app.extraction import LocalModelUnavailable
    imported = client.post("/api/meetings/import", files={
        "file": ("notes.txt", b"Mina: We will ship Friday.", "text/plain"),
    }).json()
    # REQ-12: named text transcripts skip transcription and speaker mapping.
    assert imported["pipeline"] == "extraction_queued"
    assert client.post(f"/api/meetings/{imported['id']}/extract").status_code == 409

    store = client.app.state.store
    def unavailable(*args, **kwargs):
        raise LocalModelUnavailable("The local Ollama service is unavailable.")
    monkeypatch.setattr(pipeline, "extract_decisions", unavailable)
    job = store.claim_extraction_job()
    assert job["id"] == imported["id"]
    pipeline.process_meeting(store, job, store.get_settings({"extraction_model": "test-model"}), "http://127.0.0.1:9")
    meeting = client.get(f"/api/meetings/{imported['id']}").json()
    assert meeting["pipeline"] == "extraction_pending"
    assert meeting["pipeline_label"] == "Extraction Pending"
    assert "Ollama service is unavailable" in meeting["pipeline_error"]
    assert client.post(f"/api/meetings/{imported['id']}/extract").status_code == 202

