"""Build line-level training data for the decision-line detector (step 1 of two-step extraction).

Each example is one transcript line (utterance) with its neighbours as context; the label says whether
the line is evidence of a decision. Sources and labels (all human-labelled, none model output):
  * AMI (work/datasets/decisiontrail-ami-v0.1, all 138 meetings): AMI annotators linked the line to a
    sentence in the "decisions" section of the meeting summary (ami_decision_related).
  * Mock meetings (docs/dataset/mock): the line is cited as evidence of a decision in S*_decisions.csv.
    Lines that only update an earlier decision (status changes, a FYP-II linking task) are left out.
  * ICSI Bed (docs/team-dataset, team labels): evidence of APPROVED decisions is positive; evidence of
    proposals, rejected ideas and NOT_A_DECISION is negative; revisions/reaffirmations are left out.

Splits never leak: AMI keeps the corpus split by series, mock keeps its scenario split (S6 validation,
S3/S8 test), ICSI Bed is training only. Training negatives are subsampled (all near-miss lines within
--near lines of a positive, plus random others up to --neg-ratio x positives); validation and test keep
every line so precision is measured on real meetings.

Usage: python scripts/build_line_data.py [--out work/linecls]
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.app.detector import pair_for  # noqa: E402  (the app formats lines the same way)
from build_finetune_data import load_icsi  # noqa: E402
from run_extraction_baseline import MOCK_DIR, ROLE_NAMES, read  # noqa: E402

AMI_FULL = ROOT / "work" / "datasets" / "decisiontrail-ami-v0.1"


def ami_meetings():
    meetings = {}
    with (AMI_FULL / "utterances.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            meeting = meetings.setdefault(row["meeting_id"], {"dataset": "ami", "split": row["split"],
                                                              "lines": [], "decisions": []})
            meeting["lines"].append({"id": int(row["segment_id"]),
                                     "speaker": ROLE_NAMES.get(row["speaker_role"], row["speaker_role"]),
                                     "text": row["text"], "label": int(row["ami_decision_related"] == "yes")})
    with (AMI_FULL / "decisions.csv").open(encoding="utf-8-sig", newline="") as handle:
        for item in csv.DictReader(handle):
            ids = [int(v) for v in item["evidence_segment_ids"].split(";") if v]
            if ids and item["meeting_id"] in meetings:
                meetings[item["meeting_id"]]["decisions"].append(ids)
    return meetings


def mock_meetings():
    meetings = {}
    for path in sorted(MOCK_DIR.glob("S*_utterances.csv")):
        keys, rows = {}, read(path)
        for row in rows:
            keys[row["utterance_key"]] = (row["meeting_id"], int(row["segment_id"]))
            meetings.setdefault(row["meeting_id"], {"dataset": "mock", "split": row["split"], "lines": [],
                                                    "decisions": [], "_update": set()})
        evidence = set()
        for item in read(path.with_name(path.name.replace("_utterances", "_decisions"))):
            ids = [keys[key] for key in item["evidence_utterance_keys"].split(";") if key in keys]
            if ids:
                meetings[ids[0][0]]["decisions"].append([sid for _, sid in ids])
                evidence.update(ids)
        for row in rows:
            key = (row["meeting_id"], int(row["segment_id"]))
            label = 1 if key in evidence else (None if row["is_decision"] == "yes" else 0)
            meetings[row["meeting_id"]]["lines"].append({"id": key[1], "speaker": row["speaker"],
                                                         "text": row["text"], "label": label})
    for meeting in meetings.values():
        meeting.pop("_update")
    return meetings


def icsi_meetings():
    meetings = {}
    for meeting_id, meeting in load_icsi().items():
        positive = set().union(*(d["segments"] for d in meeting["decisions"])) if meeting["decisions"] else set()
        lines = []
        for item in meeting["segments"]:
            sid = item["id"]
            label = 1 if sid in positive else None if sid in meeting["update_segments"] else 0
            lines.append({"id": sid, "speaker": item["speaker_name"], "text": item["text"], "label": label,
                          "hard": sid in meeting["hard_negative_segments"]})
        meetings[meeting_id] = {"dataset": "icsi", "split": "train", "lines": lines,
                                "decisions": [sorted(d["segments"]) for d in meeting["decisions"]]}
    return meetings


def examples(meeting_id, meeting):
    lines = sorted(meeting["lines"], key=lambda item: item["id"])
    plain = [(line["speaker"], line["text"]) for line in lines]
    for index, line in enumerate(lines):
        if line["label"] is None:
            continue
        target, ctx = pair_for(plain, index)
        yield {"meeting_id": meeting_id, "dataset": meeting["dataset"], "split": meeting["split"],
               "segment_id": line["id"], "label": line["label"], "hard": bool(line.get("hard")),
               "target": target, "context": ctx, "position": index}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "work" / "linecls")
    parser.add_argument("--near", type=int, default=4, help="Keep every negative this close to a positive")
    parser.add_argument("--neg-ratio", type=float, default=8.0, help="Training negatives per positive")
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    meetings = {**ami_meetings(), **mock_meetings(), **icsi_meetings()}
    rows = {"train": [], "validation": [], "test": []}
    for meeting_id, meeting in meetings.items():
        items = list(examples(meeting_id, meeting))
        if meeting["split"] != "train":
            rows[meeting["split"]].extend(items)
            continue
        positions = [item["position"] for item in items if item["label"] == 1]
        keep, rest = [], []
        for item in items:
            near = any(abs(item["position"] - p) <= args.near for p in positions)
            (keep if item["label"] == 1 or item["hard"] or near or meeting["dataset"] == "mock" else rest).append(item)
        rows["train"].extend(keep)
        rows["_rest"] = rows.get("_rest", []) + rest
    positives = sum(item["label"] for item in rows["train"])
    wanted = max(0, int(positives * args.neg_ratio) - (len(rows["train"]) - positives))
    rng.shuffle(rows["_rest"])
    rows["train"].extend(rows.pop("_rest")[:wanted])
    rng.shuffle(rows["train"])

    args.out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for split, items in rows.items():
        with (args.out / f"{split}.jsonl").open("w", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        summary[split] = {"lines": len(items), "positive": sum(item["label"] for item in items),
                          "by_dataset": dict(Counter(item["dataset"] for item in items))}
    # Decision groups per evaluation meeting, for decision-level (span) scoring.
    groups = {meeting_id: {"dataset": m["dataset"], "split": m["split"], "decisions": m["decisions"],
                           "lines": [line["id"] for line in sorted(m["lines"], key=lambda x: x["id"])],
                           "excluded": [line["id"] for line in m["lines"] if line["label"] is None]}
              for meeting_id, m in meetings.items() if m["split"] != "train"}
    (args.out / "eval_meetings.json").write_text(json.dumps(groups), encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
