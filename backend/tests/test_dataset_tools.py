"""Dataset tooling tests. Fixtures are tiny hand-written files, not research data."""
import csv

import pytest

from scripts.annotation_agreement import agreement, cohen_kappa
from scripts.export_annotation_template import LABEL_FIELDS


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def test_cohen_kappa_matches_textbook_values():
    assert cohen_kappa(["yes", "no", "yes", "no"], ["yes", "no", "yes", "no"]) == 1
    # Observed 0.5, expected 0.5 -> chance-level agreement.
    assert cohen_kappa(["yes", "yes", "no", "no"], ["yes", "no", "yes", "no"]) == 0
    assert cohen_kappa(["no", "no"], ["no", "no"]) is None
    assert round(cohen_kappa(list("aaabbbbbbb"), list("aabbbbbbba")), 4) == round((0.8 - 0.58) / 0.42, 4)


def test_agreement_reports_fields_and_lists_disagreements(tmp_path):
    base = {"text": "We will ship Friday.", "decision_id": "", "owner": "", "deadline": "", "linked_decision_id": "",
            "update_type": "", "status": ""}
    first = [{**base, "utterance_key": "m:0", "is_decision": "yes", "owner": "Sara", "status": "Active"},
             {**base, "utterance_key": "m:1", "is_decision": "no"},
             {**base, "utterance_key": "m:2", "is_decision": "yes", "owner": "Ahmed"}]
    second = [{**base, "utterance_key": "m:0", "is_decision": "yes", "owner": "sara ", "status": "Active"},
              {**base, "utterance_key": "m:1", "is_decision": "no"},
              {**base, "utterance_key": "m:2", "is_decision": "no", "owner": ""}]
    write(tmp_path / "a.csv", first)
    write(tmp_path / "b.csv", second)

    report, disagreements = agreement(tmp_path / "a.csv", tmp_path / "b.csv", "utterance_key")

    assert report["rows"] == 3
    assert report["fields"]["is_decision"]["exact_agreement"] == round(2 / 3, 4)
    assert report["fields"]["owner"] == {"labelled_rows": 2, "exact_agreement": 0.5}
    assert report["fields"]["deadline"] == {"labelled_rows": 0}
    assert {(d["key"], d["field"]) for d in disagreements} == {("m:2", "is_decision"), ("m:2", "owner")}


def test_agreement_rejects_mismatched_rows(tmp_path):
    write(tmp_path / "a.csv", [{"utterance_key": "m:0", "is_decision": "yes"}])
    write(tmp_path / "b.csv", [{"utterance_key": "m:9", "is_decision": "yes"}])
    with pytest.raises(ValueError, match="same rows"):
        agreement(tmp_path / "a.csv", tmp_path / "b.csv", "utterance_key")


def test_export_template_has_decision_and_link_columns():
    assert {"decision_id", "linked_decision_id", "update_type", "status"} <= set(LABEL_FIELDS)
