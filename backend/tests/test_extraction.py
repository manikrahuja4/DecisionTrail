import json
import pytest

from backend.app import extraction


class LocalResponse:
    def __init__(self, value):
        self.content = json.dumps({"response": json.dumps(value)}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self):
        return self.content


def test_extraction_uses_loopback_schema_and_validates_evidence(monkeypatch):
    captured = {}
    suggestion = {
        "decisions": [{
            "text": "Ship the report Friday",
            "evidence_segment_ids": [4],
            "owner": "Mina",
            "deadline": "2026-12-11",
            "reason": None,
            "tasks": [{
                "title": "Prepare report",
                "evidence_segment_id": 4,
                "assignee": "Mina",
                "due_date": None,
            }],
        }],
    }

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        captured["timeout"] = timeout
        return LocalResponse(suggestion)

    class FakeOpener:
        def open(self, request, timeout):
            return fake_urlopen(request, timeout)

    def fake_build_opener(handler):
        assert handler.proxies == {}
        return FakeOpener()

    monkeypatch.setattr(extraction, "build_opener", fake_build_opener)
    result = extraction.extract_decisions(
        [{"id": 4, "start": 1.0, "end": 2.0, "text": "We will ship the report Friday."}],
        "http://127.0.0.1:11434",
        "qwen2.5:3b",
    )

    assert captured["url"] == "http://127.0.0.1:11434/api/generate"
    assert captured["body"]["format"] == extraction.EXTRACTION_SCHEMA
    assert "untrusted evidence" in captured["body"]["prompt"]
    assert result["decisions"][0]["evidence_segment_ids"] == [4]
    assert result["model"] == "qwen2.5:3b"
    assert result["source"] == "local-llm"


@pytest.mark.parametrize("endpoint", [
    "https://example.com",
    "http://example.com",
    "http://127.0.0.1.evil.example",
    "http://user:pass@127.0.0.1:11434",
])
def test_extraction_rejects_non_loopback_endpoint(endpoint):
    with pytest.raises(ValueError, match="loopback"):
        extraction.extract_decisions([], endpoint, "qwen2.5:3b")


def test_extraction_rejects_unknown_evidence_ids(monkeypatch):
    monkeypatch.setattr(
        extraction,
        "build_opener",
        lambda *args, **kwargs: type("FakeOpener", (), {"open": lambda self, *a, **k: LocalResponse({"decisions": [{
            "text": "Invented",
            "evidence_segment_ids": [99],
            "tasks": [],
        }]})})(),
    )
    with pytest.raises(RuntimeError, match="segments that do not exist"):
        extraction.extract_decisions(
            [{"id": 0, "text": "A real transcript sentence."}],
            "http://localhost:11434",
            "qwen2.5:3b",
        )


def test_extraction_rejects_malformed_model_json(monkeypatch):
    monkeypatch.setattr(extraction, "build_opener", lambda *args, **kwargs: type(
        "FakeOpener", (), {"open": lambda self, *a, **k: LocalResponse({"decisions": [{"text": "No evidence"}]})}
    )())
    with pytest.raises(RuntimeError, match="did not match"):
        extraction.extract_decisions(
            [{"id": 0, "text": "A real transcript sentence."}],
            "http://127.0.0.1:11434",
            "qwen2.5:3b",
        )

def test_guard_drops_questions_and_fragments():
    assert not extraction.plausible_decision({"text": "The whole month?"})
    assert not extraction.plausible_decision({"text": "Should we use Postgres? Maybe"})
    assert not extraction.plausible_decision({"text": "Agreed"})
    assert extraction.plausible_decision({"text": "Use PostgreSQL for the reporting service"})


def test_verification_pass_drops_rejected_suggestions(monkeypatch):
    segments = [{"id": 1, "text": "Should we move to Postgres?", "speaker_name": "Ali"},
                {"id": 2, "text": "Yes, we move to Postgres this sprint.", "speaker_name": "Sara"},
                {"id": 3, "text": "Maybe add Redis later.", "speaker_name": "Ali"}]
    calls = []

    def fake_generate(base_url, model, prompt, schema, timeout=180, num_ctx=None):
        calls.append((model, prompt))
        if schema is extraction.EXTRACTION_SCHEMA:
            return json.dumps({"decisions": [
                {"text": "Move to Postgres this sprint", "evidence_segment_ids": [1, 2]},
                {"text": "Add Redis later", "evidence_segment_ids": [3]}]})
        assert schema is extraction.VERDICT_SCHEMA
        assert "untrusted" in prompt
        return json.dumps({"agreed": "Redis" not in prompt.split("Proposed decision:")[1].splitlines()[0],
                           "reason": "checked"})

    monkeypatch.setattr(extraction, "ollama_generate", fake_generate)
    result = extraction.extract_decisions(segments, "http://127.0.0.1:11434", "m", verify=True, verify_model="v")
    assert [item["text"] for item in result["decisions"]] == ["Move to Postgres this sprint"]
    assert [model for model, _ in calls] == ["m", "v", "v"]
    # Without verify, both suggestions are returned and no verdict calls are made.
    calls.clear()
    result = extraction.extract_decisions(segments, "http://127.0.0.1:11434", "m")
    assert len(result["decisions"]) == 2 and len(calls) == 1


def test_unreadable_verdict_keeps_the_suggestion(monkeypatch):
    monkeypatch.setattr(extraction, "ollama_generate", lambda *args, **kwargs: "not json")
    assert extraction.verify_decision({"text": "Use X for Y", "evidence_segment_ids": [1]},
                                      [{"id": 1, "text": "We use X for Y."}], "http://127.0.0.1:11434", "m")


def test_detector_formats_lines_and_groups_spans():
    from backend.app import detector
    lines = [("Ali", "a"), ("Sara", "b  c"), (None, "d"), ("Ali", "e"), ("Sara", "f")]
    target, context = detector.pair_for(lines, 3)
    assert target == "Ali: e"
    assert context == "Ali: a | Sara: b c | d [TARGET] Sara: f"
    assert detector.pair_for(lines, 0) == ("Ali: a", " [TARGET] Sara: b c | d")
    assert detector.group_spans([9, 1, 2, 4, 20]) == [(1, 4), (9, 9), (20, 20)]
    assert detector.group_spans([]) == []


def test_missing_detector_is_reported_not_raised(tmp_path):
    from backend.app import detector, pipeline
    with pytest.raises(detector.DetectorUnavailable):
        detector.DecisionDetector(tmp_path)
    assert pipeline.load_detector(str(tmp_path)) is None and pipeline.load_detector("") is None
