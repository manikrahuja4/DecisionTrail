import pytest

from scripts.evaluate_extraction import score_records


def test_evaluation_reports_span_and_field_scores_by_scenario_split():
    result = score_records([
        {
            "scenario_id": "scenario-a",
            "split": "test",
            "gold_decisions": [{"evidence_segment_ids": [1], "owner": "Mina", "deadline": "2026-12-11"}],
            "predicted_decisions": [{"evidence_segment_ids": [1], "owner": "Mina", "deadline": None}],
        },
        {
            "scenario_id": "scenario-b",
            "split": "train",
            "gold_decisions": [],
            "predicted_decisions": [{"evidence_segment_ids": [2], "owner": None, "deadline": None}],
        },
    ])

    assert result["test"]["decision_f1"] == 1.0
    assert result["test"]["owner_accuracy_on_matched_decisions"] == 1.0
    assert result["test"]["deadline_accuracy_on_matched_decisions"] == 0.0
    assert result["train"]["decision_precision"] == 0.0
    assert "all" in result


def test_evaluation_prevents_scenario_leakage_across_splits():
    with pytest.raises(ValueError, match="multiple splits"):
        score_records([
            {"scenario_id": "scenario-a", "split": "train", "gold_decisions": [], "predicted_decisions": []},
            {"scenario_id": "scenario-a", "split": "test", "gold_decisions": [], "predicted_decisions": []},
        ])