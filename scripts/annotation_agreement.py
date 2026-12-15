"""Inter-annotator agreement for double-annotated DecisionTrail label files.

Compares two CSV files labelled independently by two annotators (same rows, same
key column). Reports Cohen's kappa for categorical fields and exact-match rates
for free-text fields, and writes every disagreement for adjudication.

Usage:
  python scripts/annotation_agreement.py first.csv second.csv --key utterance_key \
      --disagreements work/labelling/ES2002_disagreements.csv
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

CATEGORICAL = ("is_decision", "update_type", "status")
EXACT = ("decision_id", "owner", "deadline", "linked_decision_id")


def normalise(value):
    return " ".join((value or "").strip().lower().split())


def cohen_kappa(first, second):
    """Cohen's kappa for two equal-length label lists. Returns None when undefined."""
    if len(first) != len(second) or not first:
        raise ValueError("Label lists must be non-empty and equal in length")
    total = len(first)
    observed = sum(a == b for a, b in zip(first, second)) / total
    counts_a, counts_b = Counter(first), Counter(second)
    expected = sum(counts_a[label] * counts_b[label] for label in counts_a.keys() | counts_b.keys()) / total ** 2
    if expected == 1:
        return None  # Both annotators used a single identical label; kappa is undefined.
    return (observed - expected) / (1 - expected)


def read(path, key):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or key not in rows[0]:
        raise ValueError(f"{path} has no {key!r} column")
    keyed = {row[key]: row for row in rows}
    if len(keyed) != len(rows):
        raise ValueError(f"{path} contains duplicate {key} values")
    return keyed


def agreement(first_path, second_path, key, categorical=CATEGORICAL, exact=EXACT):
    first, second = read(first_path, key), read(second_path, key)
    if first.keys() != second.keys():
        missing = sorted(first.keys() ^ second.keys())[:5]
        raise ValueError(f"The files do not contain the same rows, for example: {missing}")
    keys = sorted(first)
    columns = set(next(iter(first.values()))) & set(next(iter(second.values())))
    report, disagreements = {"rows": len(keys), "fields": {}}, []
    for field in [f for f in (*categorical, *exact) if f in columns]:
        # Rows that neither annotator labelled for this field are not evidence of agreement.
        pairs = [(k, normalise(first[k][field]), normalise(second[k][field])) for k in keys]
        labelled = [(k, a, b) for k, a, b in pairs if a or b]
        if not labelled:
            report["fields"][field] = {"labelled_rows": 0}
            continue
        matches = sum(a == b for _, a, b in labelled)
        result = {"labelled_rows": len(labelled), "exact_agreement": round(matches / len(labelled), 4)}
        if field in categorical:
            kappa = cohen_kappa([a or "(blank)" for _, a, _ in labelled], [b or "(blank)" for _, _, b in labelled])
            result["cohen_kappa"] = None if kappa is None else round(kappa, 4)
        report["fields"][field] = result
        disagreements += [{"key": k, "field": field, "annotator_1": first[k][field], "annotator_2": second[k][field],
                           "text": first[k].get("text", first[k].get("decision_text", "")), "final": ""}
                          for k, a, b in labelled if a != b]
    return report, disagreements


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--key", default="utterance_key")
    parser.add_argument("--disagreements", type=Path, help="CSV to write for adjudication")
    args = parser.parse_args()
    report, disagreements = agreement(args.first, args.second, args.key)
    if args.disagreements:
        args.disagreements.parent.mkdir(parents=True, exist_ok=True)
        with args.disagreements.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["key", "field", "annotator_1", "annotator_2", "text", "final"])
            writer.writeheader()
            writer.writerows(disagreements)
    report["disagreements"] = len(disagreements)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
