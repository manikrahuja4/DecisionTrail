"""Create blank per-meeting label sheets for the double-annotation set (LABELLING_PLAN.md).

AMI sheets come from the unlabelled converter output and mock sheets from the labelled
mock files, so every label column is emptied here. Both annotators get identical rows.
Existing sheets are never overwritten, because they may contain finished labels.

Usage: python scripts/build_double_annotation.py
"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AMI = ROOT / "work/datasets/decisiontrail-ami-v0.1/labelling_subset"
MOCK = ROOT / "docs/dataset/mock"
OUT = ROOT / "docs/dataset/double-annotation"
ANNOTATORS = ("HA", "KKR")
AMI_MEETINGS = ("ES2002a", "ES2008a", "IS1009a", "TS3005a")
MOCK_MEETINGS = ("S2-M1", "S2-M2", "S2-M3", "S2-M4", "S6-M1", "S6-M2")
UTTERANCE_LABELS = ["is_decision", "decision_id", "linked_decision_id", "update_type", "status"]
LABELS = {*UTTERANCE_LABELS, "owner", "deadline", "reason", "dependencies", "annotator", "notes"}
MOCK_CONTEXT = ["utterance_key", "scenario", "meeting_id", "meeting_date", "segment_id", "start", "end",
                "speaker", "speaker_role", "text"]


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames, list(reader)


def sheets():
    """Yield (name, columns, rows) with every label column blank."""
    for meeting in AMI_MEETINGS:
        for kind in ("utterances", "decisions", "actions"):
            columns, rows = read(AMI / f"{meeting[:-1]}_{kind}.csv")
            # In a decisions sheet decision_id is AMI's fixed row key, not a label.
            blank = LABELS - {"decision_id"} if kind == "decisions" else LABELS
            rows = [{c: "" if c in blank else row[c] for c in columns} for row in rows if row["meeting_id"] == meeting]
            yield f"{meeting}_{kind}", columns, rows
    for meeting in MOCK_MEETINGS:
        _, rows = read(MOCK / f"{meeting.split('-')[0]}_utterances.csv")
        # Owner and deadline are labelled here: a list of mock decisions would reveal the answers.
        columns = MOCK_CONTEXT + UTTERANCE_LABELS + ["owner", "deadline", "annotator", "notes"]
        yield f"{meeting}_utterances", columns, [{c: row[c] if c in MOCK_CONTEXT else "" for c in columns}
                                                 for row in rows if row["meeting_id"] == meeting]


def main():
    for name, columns, rows in sheets():
        for annotator in ANNOTATORS:
            path = OUT / annotator / f"{name}.{annotator}.csv"
            if path.exists():
                print(f"kept existing {path.relative_to(ROOT)}")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=columns)
                writer.writeheader()
                for row in rows:
                    to_label = row.get("label_this", "yes") == "yes"
                    writer.writerow({**row, "annotator": annotator if to_label else ""})
            print(f"wrote {path.relative_to(ROOT)} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
