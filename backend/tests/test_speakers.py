"""Speaker identification (diarization) and speaker mapping.

Everything here uses stub engines or a fake sherpa_onnx module; no real model
inference runs. Real-model results come from scripts/evaluate_diarization.py.
"""
import sys
import types
import wave

import pytest

from backend.app.diarization import DiarizationEngine, DiarizationError, align_speakers, backend_for
from backend.app.diarization_metrics import attribution_accuracy, best_mapping, diarization_error_rate
from backend.app.store import Store
from backend.app.worker import process_job, process_speaker_job
from backend.tests.test_projects import account, app, completed_meeting, team  # noqa: F401  (fixtures)
from backend.tests.test_api import wav_bytes


SEGMENTS = [
    {"id": 0, "start": 0.0, "end": 2.0, "text": "Let's start with the budget."},
    {"id": 1, "start": 2.5, "end": 9.0, "text": "I can prepare the numbers by Friday."},
    {"id": 2, "start": 9.5, "end": 11.0, "text": "Great, thanks."},
]


class StubEngine:
    """Transcribes to SEGMENTS and labels them like a diarizer would."""

    diarization_enabled = True
    diarization_backend = "stub"

    def __init__(self, labels=("A", "B", "A"), fail=False):
        self.labels, self.fail, self.calls = labels, fail, []

    def transcribe(self, path, model, progress):
        return [dict(item) for item in SEGMENTS]

    def diarize(self, path, segments, num_speakers=None, progress=None):
        self.calls.append(num_speakers)
        if self.fail:
            raise DiarizationError("The local diarization model files are incomplete or invalid.")
        if progress:
            progress(0.5)
        turns = [{"start": s["start"], "end": s["end"], "label": label} for s, label in zip(segments, self.labels)]
        return align_speakers(segments, turns)


def run_transcription(client, engine, **form):
    store = client.app.state.store
    response = client.post("/api/meetings", data=form, files={"file": ("meeting.wav", wav_bytes(), "audio/wav")})
    assert response.status_code == 202, response.text
    process_job(store, store.claim(), store.path.parent, engine)
    return response.json()["id"]


# ----- Alignment, sample choice and metrics ---------------------------------------


def test_alignment_sums_overlaps_and_uses_nearest_turn_for_small_gaps():
    segments = [
        {"id": 0, "start": 0.0, "end": 4.0, "text": "a"},   # B 1.5 s + 1.0 s, A 1.5 s -> B
        {"id": 1, "start": 5.3, "end": 6.0, "text": "b"},   # in a gap, 0.3 s after A -> A
        {"id": 2, "start": 20.0, "end": 21.0, "text": "c"},  # far from any turn -> unlabelled
    ]
    turns = [
        {"start": 0.0, "end": 1.5, "label": 7},
        {"start": 1.5, "end": 2.5, "label": 3},
        {"start": 2.5, "end": 4.0, "label": 7},
        {"start": 4.0, "end": 5.0, "label": 3},
    ]
    result = align_speakers(segments, turns)
    assert [item["speaker_id"] for item in result] == ["SPEAKER_00", "SPEAKER_01", None]
    assert [item["text"] for item in result] == ["a", "b", "c"]


def test_speaker_samples_prefer_five_to_ten_second_utterances():
    segments = [
        {"id": 0, "start": 0, "end": 1, "text": "short"},
        {"id": 1, "start": 1, "end": 7, "text": "six"},
        {"id": 2, "start": 7, "end": 30, "text": "long"},
        {"id": 3, "start": 30, "end": 39, "text": "nine"},
        {"id": 4, "start": None, "end": None, "text": "untimed"},
    ]
    assert [item["id"] for item in Store.speaker_samples(segments)] == [1, 2, 3]
    assert Store.speaker_samples(segments, 1)[0]["id"] == 3


def test_best_mapping_and_der_handle_permuted_labels():
    assert best_mapping([[1, 9], [8, 2]]) == {0: 1, 1: 0}
    reference = [{"start": 0, "end": 10, "label": "A"}, {"start": 10, "end": 20, "label": "B"}]
    permuted = [{"start": 0, "end": 10, "label": 5}, {"start": 10, "end": 20, "label": 2}]
    assert diarization_error_rate(reference, permuted, collar=0)["der"] == pytest.approx(0.0, abs=1e-3)
    assert diarization_error_rate(reference, [], collar=0)["der"] == pytest.approx(1.0, abs=1e-3)
    merged = diarization_error_rate(reference, [{"start": 0, "end": 20, "label": 1}], collar=0)
    assert merged["der"] == pytest.approx(0.5, abs=1e-2)
    assert merged["confusion"] == pytest.approx(10.0, abs=0.1)


def test_attribution_accuracy_maps_labels_and_counts_unlabelled_as_wrong():
    pairs = [("A", "SPEAKER_01"), ("A", "SPEAKER_01"), ("B", "SPEAKER_00"), ("B", None), ("C", "SPEAKER_01")]
    result = attribution_accuracy(pairs)
    assert result["correct"] == 3
    assert result["accuracy"] == pytest.approx(0.6)
    assert result["unlabelled"] == 1


# ----- sherpa-onnx back end with a fake module ------------------------------------


def fake_sherpa(results):
    module = types.ModuleType("sherpa_onnx")

    class Config:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

        def validate(self):
            return True

    for name in ("OfflineSpeakerDiarizationConfig", "OfflineSpeakerSegmentationModelConfig",
                 "OfflineSpeakerSegmentationPyannoteModelConfig", "SpeakerEmbeddingExtractorConfig",
                 "FastClusteringConfig"):
        setattr(module, name, type(name, (Config,), {}))

    class Result(list):
        def sort_by_start_time(self):
            return sorted(self, key=lambda item: item.start)

    class Diarization:
        sample_rate = 16000

        def __init__(self, config):
            module.last_config = config

        def process(self, samples, callback=None):
            module.samples = len(samples)
            if callback:
                callback(1, 2)
            return Result(types.SimpleNamespace(start=s, end=e, speaker=k) for s, e, k in results)

    module.OfflineSpeakerDiarization = Diarization

    class Stream:
        def accept_waveform(self, rate, clip):
            self.seconds = len(clip) / rate

        def input_finished(self):
            pass

    class Extractor:
        def __init__(self, config):
            module.extractor_config = config
            module.clips = []

        def create_stream(self):
            return Stream()

        def compute(self, stream):
            module.clips.append(stream.seconds)
            return [stream.seconds, 1.0]

    class Clustering:
        def __init__(self, config):
            module.cluster_config = config

        def __call__(self, features):
            module.features = features.shape
            return module.cluster_labels[:len(features)]

    module.SpeakerEmbeddingExtractor = Extractor
    module.FastClustering = Clustering
    module.cluster_labels = [5, 3, 5, 3]
    return module


def test_sherpa_backend_is_selected_from_model_files_and_labels_segments(tmp_path, monkeypatch):
    models = tmp_path / "diarization"
    models.mkdir()
    assert backend_for(models) is None
    with pytest.raises(DiarizationError):
        DiarizationEngine(models)
    (models / "segmentation.onnx").write_bytes(b"x")
    (models / "embedding.onnx").write_bytes(b"x")
    assert backend_for(models) == "sherpa-onnx"

    module = fake_sherpa([(2.5, 9.0, 1), (0.0, 2.0, 0), (9.5, 11.0, 0)])
    monkeypatch.setitem(sys.modules, "sherpa_onnx", module)
    audio = tmp_path / "audio.wav"
    with wave.open(str(audio), "wb") as output:
        output.setnchannels(1), output.setsampwidth(2), output.setframerate(16000)
        output.writeframes(b"\x00\x00" * 16000 * 11)

    engine = DiarizationEngine(models, threshold=0.6)
    progress = []
    # Without a speaker count, turns are detected and aligned to segments.
    result = engine.attach(audio, [dict(item) for item in SEGMENTS], progress=progress.append)
    assert [item["speaker_id"] for item in result] == ["SPEAKER_00", "SPEAKER_01", "SPEAKER_00"]
    assert module.last_config.clustering.num_clusters == -1
    assert module.last_config.clustering.threshold == 0.6
    assert module.samples == 16000 * 11
    assert progress == [0.5]


def test_sherpa_backend_clusters_each_segment_when_the_speaker_count_is_known(tmp_path, monkeypatch):
    models = tmp_path / "diarization"
    models.mkdir()
    (models / "segmentation.onnx").write_bytes(b"x")
    (models / "embedding.onnx").write_bytes(b"x")
    module = fake_sherpa([(0.0, 11.0, 0)])  # turn detection would merge everything
    monkeypatch.setitem(sys.modules, "sherpa_onnx", module)
    audio = tmp_path / "audio.wav"
    with wave.open(str(audio), "wb") as output:
        output.setnchannels(1), output.setsampwidth(2), output.setframerate(16000)
        output.writeframes(b"\x00\x00" * 16000 * 12)
    segments = [dict(item) for item in SEGMENTS] + [
        {"id": 3, "start": 11.0, "end": 11.1, "text": "Mm."},  # too short to embed
        {"id": 4, "start": 11.2, "end": 12.0, "text": "Agreed."},
    ]

    engine = DiarizationEngine(models, threshold=0.6)
    progress = []
    result = engine.attach(audio, segments, num_speakers=2, progress=progress.append)
    assert [item["speaker_id"] for item in result] == ["SPEAKER_00", "SPEAKER_01", "SPEAKER_00", None, "SPEAKER_01"]
    assert [item["text"] for item in result] == [item["text"] for item in segments]
    assert module.clips == pytest.approx([2.0, 6.5, 1.5, 0.8])
    assert module.features == (4, 2)
    assert module.cluster_config.num_clusters == 2
    assert module.cluster_config.threshold == 0.6
    assert str(module.extractor_config.model).endswith("embedding.onnx")
    assert not hasattr(module, "samples")  # the turn pipeline did not run
    assert progress[-1] == pytest.approx(4 / 5)

    # Fewer usable segments than speakers: fall back to turn detection.
    result = engine.attach(audio, segments[:2], num_speakers=2)
    assert [item["speaker_id"] for item in result] == ["SPEAKER_00", "SPEAKER_00"]
    assert module.last_config.clustering.num_clusters == 2


def test_sherpa_backend_reports_missing_package(tmp_path, monkeypatch):
    models = tmp_path / "diarization"
    models.mkdir()
    (models / "segmentation.onnx").write_bytes(b"x")
    (models / "embedding.onnx").write_bytes(b"x")
    monkeypatch.setitem(sys.modules, "sherpa_onnx", None)
    with pytest.raises(DiarizationError, match="sherpa-onnx"):
        DiarizationEngine(models)


# ----- Worker ---------------------------------------------------------------------


def test_transcription_job_labels_speakers_with_the_count_hint(app):
    client = account(app, "Owner", "owner@example.com")
    engine = StubEngine()
    meeting_id = run_transcription(client, engine, speaker_count="2")
    meeting = client.get(f"/api/meetings/{meeting_id}").json()
    assert engine.calls == [2]
    assert meeting["speaker_count"] == 2
    assert meeting["diarization"] == "stub" and meeting["diarized_at"]
    assert [item["speaker_id"] for item in meeting["segments"]] == ["SPEAKER_00", "SPEAKER_01", "SPEAKER_00"]
    speakers = client.get(f"/api/meetings/{meeting_id}/speakers").json()
    assert [(item["speaker_id"], item["utterances"], item["talk_seconds"]) for item in speakers] == [
        ("SPEAKER_00", 2, 3.5), ("SPEAKER_01", 1, 6.5),
    ]
    assert speakers[1]["samples"][0]["segment_id"] == 1


def test_failed_speaker_identification_keeps_the_transcript(app):
    client = account(app, "Owner", "owner@example.com")
    meeting_id = run_transcription(client, StubEngine(fail=True))
    meeting = client.get(f"/api/meetings/{meeting_id}").json()
    assert meeting["status"] == "completed"
    assert [item["text"] for item in meeting["segments"]] == [item["text"] for item in SEGMENTS]
    assert meeting["speaker_job"] == "failed"
    assert "incomplete or invalid" in meeting["speaker_error"]


def test_upload_validates_the_speaker_count(app):
    client = account(app, "Owner", "owner@example.com")
    for value in ("0", "21", "two", "-1"):
        response = client.post("/api/meetings", data={"speaker_count": value},
                               files={"file": ("meeting.wav", wav_bytes(), "audio/wav")})
        assert response.status_code == 422
    assert not list((app.state.store.path.parent / "uploads").iterdir())


def test_identify_again_replaces_labels_and_blocks_edits_while_running(app, monkeypatch):
    client = account(app, "Owner", "owner@example.com")
    store = app.state.store
    meeting_id = run_transcription(client, StubEngine())
    assert client.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_00", json={"name": "Mina"}).status_code == 200

    monkeypatch.setattr("backend.app.main.DIARIZATION_MODEL_DIR", "")
    response = client.post(f"/api/meetings/{meeting_id}/speakers/identify", json={})
    assert response.status_code == 409 and "not set up" in response.json()["detail"]

    monkeypatch.setattr("backend.app.main.DIARIZATION_MODEL_DIR", "configured")
    assert client.post(f"/api/meetings/{meeting_id}/speakers/identify", json={"speaker_count": 0}).status_code == 422
    queued = client.post(f"/api/meetings/{meeting_id}/speakers/identify", json={"speaker_count": 3})
    assert queued.status_code == 202
    assert queued.json()["speaker_job"] == "queued" and queued.json()["diarization_available"] is True
    assert client.post(f"/api/meetings/{meeting_id}/speakers/identify", json={}).status_code == 409
    assert client.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_00", json={"name": "X"}).status_code == 409
    assert client.patch(f"/api/meetings/{meeting_id}/segments/0/speaker", json={"speaker_id": "new"}).status_code == 409
    assert client.post(f"/api/meetings/{meeting_id}/speakers/merge",
                       json={"source_id": "SPEAKER_01", "target_id": "SPEAKER_00"}).status_code == 409
    # The transcript stays readable while speakers are identified again.
    assert client.get(f"/api/meetings/{meeting_id}").json()["status"] == "completed"

    job = store.claim_speaker_job()
    assert job["id"] == meeting_id and store.claim_speaker_job() is None
    store.recover()
    job = store.claim_speaker_job()
    engine = StubEngine(labels=("B", "B", "A"))
    process_speaker_job(store, job, store.path.parent, engine)

    meeting = client.get(f"/api/meetings/{meeting_id}").json()
    assert engine.calls == [3]
    assert meeting["speaker_job"] is None and meeting["speaker_progress"] == 100
    assert [item["speaker_id"] for item in meeting["segments"]] == ["SPEAKER_00", "SPEAKER_00", "SPEAKER_01"]
    assert [(item["id"], item["text"], item["start"]) for item in meeting["segments"]] == [
        (item["id"], item["text"], item["start"]) for item in SEGMENTS
    ]
    # Labels were recomputed, so names given to the old labels no longer apply.
    assert all(item["name"] is None for item in client.get(f"/api/meetings/{meeting_id}/speakers").json())


def test_failed_speaker_job_is_reported_and_can_be_retried(app, monkeypatch):
    client = account(app, "Owner", "owner@example.com")
    store = app.state.store
    meeting_id = run_transcription(client, StubEngine())
    monkeypatch.setattr("backend.app.main.DIARIZATION_MODEL_DIR", "configured")
    assert client.post(f"/api/meetings/{meeting_id}/speakers/identify", json={}).status_code == 202
    process_speaker_job(store, store.claim_speaker_job(), store.path.parent, StubEngine(fail=True))
    meeting = client.get(f"/api/meetings/{meeting_id}").json()
    assert meeting["speaker_job"] == "failed" and meeting["speaker_error"]
    assert [item["speaker_id"] for item in meeting["segments"]] == ["SPEAKER_00", "SPEAKER_01", "SPEAKER_00"]
    assert client.post(f"/api/meetings/{meeting_id}/speakers/identify", json={}).status_code == 202


def test_identify_rejects_text_imports_and_non_uploader_members(team, monkeypatch):
    manager, member, outsider, project_id = team
    monkeypatch.setattr("backend.app.main.DIARIZATION_MODEL_DIR", "configured")
    imported = manager.post("/api/meetings/import", data={"project_id": project_id},
                            files={"file": ("notes.txt", b"We will ship Friday.", "text/plain")}).json()
    assert manager.post(f"/api/meetings/{imported['id']}/speakers/identify", json={}).status_code == 409
    meeting_id = completed_meeting(manager, project_id)
    assert member.post(f"/api/meetings/{meeting_id}/speakers/identify", json={}).status_code == 403
    assert member.patch(f"/api/meetings/{meeting_id}/segments/0/speaker", json={"speaker_id": "SPEAKER_01"}).status_code == 403
    assert outsider.post(f"/api/meetings/{meeting_id}/speakers/identify", json={}).status_code == 404
    assert outsider.patch(f"/api/meetings/{meeting_id}/segments/0/speaker", json={"speaker_id": None}).status_code == 404


# ----- Per-utterance corrections and exports ----------------------------------------


def test_utterance_corrections_move_create_and_clear_labels(team):
    manager, member, outsider, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    store = manager.app.state.store
    assert manager.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_01", json={"name": "Ahmed"}).status_code == 200

    moved = manager.patch(f"/api/meetings/{meeting_id}/segments/1/speaker", json={"speaker_id": "SPEAKER_00"})
    assert moved.status_code == 200 and moved.json()["speaker_id"] == "SPEAKER_00"
    # SPEAKER_01 has no utterances left, so its stored name is removed too.
    assert [item["speaker_id"] for item in moved.json()["speakers"]] == ["SPEAKER_00"]

    created = manager.patch(f"/api/meetings/{meeting_id}/segments/1/speaker", json={"speaker_id": "new"})
    assert created.json()["speaker_id"] == "SPEAKER_01"
    assert {item["speaker_id"]: item["name"] for item in created.json()["speakers"]} == {
        "SPEAKER_00": None, "SPEAKER_01": None,
    }

    cleared = manager.patch(f"/api/meetings/{meeting_id}/segments/0/speaker", json={"speaker_id": None})
    assert cleared.json()["speaker_id"] is None
    segments = store.get(meeting_id)["segments"]
    assert [item.get("speaker_id") for item in segments] == [None, "SPEAKER_01"]
    assert [item["text"] for item in segments] == ["We will release on Friday.", "I will update the tests."]

    assert manager.patch(f"/api/meetings/{meeting_id}/segments/9/speaker", json={"speaker_id": "new"}).status_code == 404
    assert manager.patch(f"/api/meetings/{meeting_id}/segments/0/speaker", json={"speaker_id": "SPEAKER_77"}).status_code == 404


def test_utterances_without_diarization_can_be_labelled_by_hand(app):
    client = account(app, "Owner", "owner@example.com")
    imported = client.post("/api/meetings/import",
                           files={"file": ("notes.txt", b"We will ship Friday.\nI will test it.", "text/plain")}).json()
    first = client.patch(f"/api/meetings/{imported['id']}/segments/0/speaker", json={"speaker_id": "new"})
    assert first.status_code == 200 and first.json()["speaker_id"] == "SPEAKER_00"
    assert client.patch(f"/api/meetings/{imported['id']}/speakers/SPEAKER_00", json={"name": "Mina"}).status_code == 200
    assert client.get(f"/api/meetings/{imported['id']}/export").text.splitlines()[2] == "Mina: We will ship Friday."


def test_exports_prefix_mapped_names_or_labels(team):
    manager, member, outsider, project_id = team
    meeting_id = completed_meeting(manager, project_id)
    member_id = member.user["id"]
    assert manager.patch(f"/api/meetings/{meeting_id}/speakers/SPEAKER_01",
                         json={"member_user_id": member_id}).status_code == 200
    text = manager.get(f"/api/meetings/{meeting_id}/export").text
    assert "[00:00:00] SPEAKER_00: We will release on Friday." in text
    assert "[00:00:01] Ahmed Member: I will update the tests." in text
    srt = manager.get(f"/api/meetings/{meeting_id}/export?format=srt").text
    assert "Ahmed Member: I will update the tests." in srt


def test_imported_speaker_names_are_labelled_and_linked_to_members(team):
    manager, member, outsider, project_id = team
    content = b"[00:00:01.000] Ahmed: I will update the release tests.\n[00:00:05.000] Omar: Fine by me.\n"
    imported = manager.post("/api/meetings/import", data={"project_id": project_id},
                            files={"file": ("planning.txt", content, "text/plain")}).json()
    speakers = {item["speaker_id"]: item for item in manager.get(f"/api/meetings/{imported['id']}/speakers").json()}
    # "Ahmed" is the first name of exactly one member; Omar is not in the project, so he stays a name only.
    assert speakers["SPEAKER_00"]["name"] == "Ahmed" and speakers["SPEAKER_00"]["member_user_id"] == member.user["id"]
    assert speakers["SPEAKER_01"]["name"] == "Omar" and speakers["SPEAKER_01"]["member_user_id"] is None
    segments = manager.app.state.store.get(imported["id"])["segments"]
    assert [item["text"] for item in segments] == ["I will update the release tests.", "Fine by me."]
    assert manager.get(f"/api/meetings/{imported['id']}/export").text.splitlines()[2] == "[00:00:01] Ahmed: I will update the release tests."
