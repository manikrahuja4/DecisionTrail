"""Score local extraction outputs against human-labelled JSONL records."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


SPLITS = {"train", "validation", "test"}


def _decision_key(item):
    evidence = item.get("evidence_segment_ids")
    if not isinstance(evidence, list) or not evidence or any(type(value) is not int for value in evidence):
        raise ValueError("Every decision needs a non-empty evidence_segment_ids list of integers.")
    return tuple(sorted(set(evidence)))


def score_records(records):
    scenario_splits = {}
    grouped = defaultdict(list)
    for row_number, record in enumerate(records, 1):
        scenario = record.get("scenario_id")
        split = record.get("split")
        if not scenario or split not in SPLITS:
            raise ValueError(f"Record {row_number} needs scenario_id and split=train|validation|test.")
        if scenario in scenario_splits and scenario_splits[scenario] != split:
            raise ValueError(f"Scenario {scenario!r} appears in multiple splits.")
        scenario_splits[scenario] = split
        grouped[split].append(record)

    reports = {}
    for split in (*sorted(SPLITS), "all"):
        rows = [row for current_split, values in grouped.items() if split == "all" or current_split == split for row in values]
        if not rows:
            continue
        gold_keys, predicted_keys = [], []
        for row in rows:
            gold_keys.extend(_decision_key(item) for item in row.get("gold_decisions", []))
            predicted_keys.extend(_decision_key(item) for item in row.get("predicted_decisions", []))
        gold, predicted = Counter(gold_keys), Counter(predicted_keys)
        matched = gold & predicted
        true_positive = sum(matched.values())
        precision = true_positive / len(predicted_keys) if predicted_keys else 0.0
        recall = true_positive / len(gold_keys) if gold_keys else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

        owner_total = owner_correct = deadline_total = deadline_correct = 0
        for row in rows:
            references = defaultdict(list)
            predictions = defaultdict(list)
            for item in row.get("gold_decisions", []):
                references[_decision_key(item)].append(item)
            for item in row.get("predicted_decisions", []):
                predictions[_decision_key(item)].append(item)
            for key, reference_items in references.items():
                for reference, prediction in zip(reference_items, predictions.get(key, [])):
                    owner_total += 1
                    deadline_total += 1
                    owner_correct += reference.get("owner") == prediction.get("owner")
                    deadline_correct += reference.get("deadline") == prediction.get("deadline")

        reports[split] = {
            "decision_precision": round(precision, 4),
            "decision_recall": round(recall, 4),
            "decision_f1": round(f1, 4),
            "owner_accuracy_on_matched_decisions": round(owner_correct / owner_total, 4) if owner_total else None,
            "deadline_accuracy_on_matched_decisions": round(deadline_correct / deadline_total, 4) if deadline_total else None,
            "gold_decisions": len(gold_keys),
            "predicted_decisions": len(predicted_keys),
            "matched_decisions": true_positive,
            "scenarios": len({row["scenario_id"] for row in rows}),
        }
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="JSONL with scenario_id, split, gold_decisions, predicted_decisions")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(score_records(records), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()