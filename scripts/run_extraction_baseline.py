"""Run the prompted local-LLM extraction baseline on the labelled datasets (Gantt rows 9 and 12).

Real local inference through Ollama on loopback; nothing is sent to a hosted
service. Each meeting is split into consecutive chunks (the extractor accepts
at most 250 segments per pass and small models have short contexts). Raw
predictions are cached per chunk in JSONL so an interrupted run resumes.

Scoring (see docs/EXTRACTION_BASELINE.md for the written-up results):
  * utterance level: is a decision cited on this utterance? AMI is scored only
    on the 2,066 selected windows (label_this=yes) because unselected rows were
    not labelled; mock meetings are scored on every utterance.
  * decision level: a gold decision is found when a predicted decision cites
    any of its evidence utterances; a prediction is correct when it cites any
    gold decision utterance.
  * owner / deadline accuracy on found decisions (Unassigned == null).

Usage:
  python scripts/run_extraction_baseline.py --model qwen2.5:1.5b [--dataset ami|mock|all]
      [--meetings ES2002a,S3-M1] [--chunk 40]
"""
import argparse
import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.extraction import extract_decisions  # noqa: E402

AMI_DIR = ROOT / "docs" / "dataset" / "ami-labels"
MOCK_DIR = ROOT / "docs" / "dataset" / "mock"
AMI_SERIES = ("ES2002", "ES2008", "IS1009", "TS3005")
ROLE_NAMES = {"PM": "Project Manager", "ID": "Industrial Designer",
              "UI": "User Interface Designer", "ME": "Marketing Expert"}


def read(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_ami():
    meetings = {}
    for series in AMI_SERIES:
        decisions = read(AMI_DIR / f"{series}_decisions.csv")
        split = decisions[0]["split"] if decisions else "train"
        for row in read(AMI_DIR / f"{series}_utterances.csv"):
            meeting = meetings.setdefault(row["meeting_id"], {
                "dataset": "ami", "split": split, "segments": [], "scored": set(),
                "decision_segments": set(), "decisions": []})
            sid = int(row["segment_id"])
            meeting["segments"].append({"id": sid, "start": float(row["start"]), "end": float(row["end"]),
                                        "speaker_id": row["speaker"],
                                        "speaker_name": ROLE_NAMES.get(row["speaker_role"], row["speaker_role"]),
                                        "text": row["text"]})
            if row["label_this"] == "yes":
                meeting["scored"].add(sid)
            if row["is_decision"] == "yes":
                meeting["decision_segments"].add(sid)
        for item in decisions:
            if not item["evidence_segment_ids"]:
                continue  # Summary-only AMI decision: no utterance an extractor could cite.
            meetings[item["meeting_id"]]["decisions"].append({
                "id": item["decision_id"],
                "segments": {int(value) for value in item["evidence_segment_ids"].split(";") if value},
                "owner": ROLE_NAMES.get(item["owner"], item["owner"]),
                "deadline": item["deadline"] or None,
                "text": item["decision_text"], "reason": item["reason"] or None})
    return meetings


AMI_FULL = ROOT / "work" / "datasets" / "decisiontrail-ami-v0.1"


def load_ami_full(splits=("validation", "test")):
    """All AMI series of the given corpus splits (scripts/convert_ami.py output), every utterance scored."""
    meetings = {}
    with (AMI_FULL / "utterances.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["split"] not in splits:
                continue
            meeting = meetings.setdefault(row["meeting_id"], {
                "dataset": "ami-full", "split": row["split"], "segments": [], "scored": set(),
                "decision_segments": set(), "decisions": []})
            sid = int(row["segment_id"])
            meeting["segments"].append({"id": sid, "start": float(row["start"]), "end": float(row["end"]),
                                        "speaker_id": row["speaker"],
                                        "speaker_name": ROLE_NAMES.get(row["speaker_role"], row["speaker_role"]),
                                        "text": row["text"]})
            meeting["scored"].add(sid)
            if row["ami_decision_related"] == "yes":
                meeting["decision_segments"].add(sid)
    with (AMI_FULL / "decisions.csv").open(encoding="utf-8-sig", newline="") as handle:
        for item in csv.DictReader(handle):
            if item["meeting_id"] in meetings and item["evidence_segment_ids"]:
                meetings[item["meeting_id"]]["decisions"].append({
                    "id": item["decision_id"], "segments": {int(v) for v in item["evidence_segment_ids"].split(";") if v},
                    "owner": None, "deadline": None, "text": item["decision_text"], "reason": None})
    return meetings


def load_mock():
    meetings = {}
    for path in sorted(MOCK_DIR.glob("S*_utterances.csv")):
        keys = {}
        for row in read(path):
            meeting = meetings.setdefault(row["meeting_id"], {
                "dataset": "mock", "split": row["split"], "date": row["meeting_date"], "segments": [], "scored": set(),
                "decision_segments": set(), "decisions": []})
            sid = int(row["segment_id"])
            keys[row["utterance_key"]] = (row["meeting_id"], sid)
            meeting["segments"].append({"id": sid, "start": float(row["start"]), "end": float(row["end"]),
                                        "speaker_id": row["speaker"], "speaker_name": row["speaker"],
                                        "text": row["text"]})
            meeting["scored"].add(sid)
            # New decisions only: updates to earlier decisions are a FYP-II linking task.
            if row["is_decision"] == "yes" and not row["linked_decision_id"]:
                meeting["decision_segments"].add(sid)
        for item in read(path.with_name(path.name.replace("_utterances", "_decisions"))):
            evidence = [keys[key] for key in item["evidence_utterance_keys"].split(";") if key in keys]
            if not evidence:
                continue
            # A replacement decision is new as well as linked: its evidence counts for precision too.
            meetings[evidence[0][0]]["decision_segments"].update(sid for _, sid in evidence)
            meetings[evidence[0][0]]["decisions"].append({
                "id": item["decision_id"], "segments": {sid for _, sid in evidence},
                # The owner and deadline stated when the decision was made.
                "owner": item["initial_owner"] or item["owner"],
                "deadline": item["initial_deadline"] or item["deadline"] or None,
                "text": item["decision_text"], "reason": item["reason"] or None})
    return meetings


def chunks(segments, size):
    ordered = sorted(segments, key=lambda item: item["id"])
    for index in range(0, len(ordered), size):
        yield ordered[index:index + size]


def run(meetings, model, chunk, num_ctx, out_path, timeout, prompt_version=2, guard=True, verify=False, verify_model=None):
    done = set()
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            done.add((record["meeting_id"], record["chunk"]))
    with out_path.open("a", encoding="utf-8") as out:
        for meeting_id, meeting in meetings.items():
            for index, part in enumerate(chunks(meeting["segments"], chunk)):
                if (meeting_id, index) in done:
                    continue
                started = time.perf_counter()
                try:
                    result = extract_decisions(part, "http://127.0.0.1:11434", model, timeout, num_ctx,
                                               meeting.get("date"), prompt_version=prompt_version, guard=guard,
                                               verify=verify, verify_model=verify_model)
                    decisions, error = result["decisions"], None
                except (RuntimeError, ValueError) as exc:
                    decisions, error = [], str(exc)
                seconds = round(time.perf_counter() - started, 2)
                out.write(json.dumps({"meeting_id": meeting_id, "chunk": index, "segments": len(part),
                                      "seconds": seconds, "error": error, "decisions": decisions}) + "\n")
                out.flush()
                print(f"{meeting_id} chunk {index}: {len(decisions)} decisions, {seconds}s"
                      + (f" ERROR {error}" if error else ""), flush=True)


def norm(value):
    value = (value or "").strip().lower()
    return None if value in ("", "unassigned", "none", "null") else value


def score(meetings, out_path):
    predictions = defaultdict(list)
    stats = defaultdict(lambda: defaultdict(float))
    for line in out_path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["meeting_id"] not in meetings:
            continue
        predictions[record["meeting_id"]].extend(record["decisions"])
        group = meetings[record["meeting_id"]]
        for key in (group["dataset"], f"{group['dataset']}/{group['split']}"):
            stats[key]["chunks"] += 1
            stats[key]["errors"] += bool(record["error"])
            stats[key]["seconds"] += record["seconds"]

    totals = defaultdict(lambda: defaultdict(int))
    for meeting_id, meeting in meetings.items():
        if meeting_id not in {mid for mid in predictions} and not any(
                json.loads(line)["meeting_id"] == meeting_id
                for line in out_path.read_text(encoding="utf-8").splitlines()):
            continue
        predicted = predictions[meeting_id]
        cited = {sid for item in predicted for sid in item["evidence_segment_ids"]}
        gold = meeting["decision_segments"]
        counts = {
            "utt_tp": len(cited & gold & meeting["scored"]),
            "utt_fp": len((cited - gold) & meeting["scored"]),
            "utt_fn": len((gold - cited) & meeting["scored"]),
            "gold_decisions": len(meeting["decisions"]),
            "pred_decisions": len(predicted),
            "pred_correct": sum(1 for item in predicted
                                if set(item["evidence_segment_ids"]) & gold),
        }
        owner_total = owner_ok = deadline_ok = 0
        for decision in meeting["decisions"]:
            match = next((item for item in predicted
                          if set(item["evidence_segment_ids"]) & decision["segments"]), None)
            if match is None:
                continue
            counts["found_decisions"] = counts.get("found_decisions", 0) + 1
            owner_total += 1
            owner_ok += norm(match.get("owner")) == norm(decision["owner"])
            deadline_ok += norm(match.get("deadline")) == norm(decision["deadline"])
        counts.update(owner_total=owner_total, owner_ok=owner_ok, deadline_ok=deadline_ok)
        for key in (meeting["dataset"], f"{meeting['dataset']}/{meeting['split']}"):
            for name, value in counts.items():
                totals[key][name] += value

    def ratio(a, b):
        return round(a / b, 3) if b else None

    report = {}
    for key, value in sorted(totals.items()):
        p = ratio(value["utt_tp"], value["utt_tp"] + value["utt_fp"])
        r = ratio(value["utt_tp"], value["utt_tp"] + value["utt_fn"])
        report[key] = {
            "utterance_precision": p, "utterance_recall": r,
            "utterance_f1": round(2 * p * r / (p + r), 3) if p and r else 0.0,
            "decision_recall": ratio(value["found_decisions"], value["gold_decisions"]),
            "decision_precision": ratio(value["pred_correct"], value["pred_decisions"]),
            "owner_accuracy": ratio(value["owner_ok"], value["owner_total"]),
            "deadline_accuracy": ratio(value["deadline_ok"], value["owner_total"]),
            "gold_decisions": value["gold_decisions"], "predicted_decisions": value["pred_decisions"],
            "chunks": int(stats[key]["chunks"]), "failed_chunks": int(stats[key]["errors"]),
            "seconds_per_chunk": ratio(stats[key]["seconds"], stats[key]["chunks"]),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="qwen2.5:1.5b")
    parser.add_argument("--dataset", choices=("ami", "mock", "all", "ami-full"), default="all")
    parser.add_argument("--meetings", default="", help="Comma-separated meeting IDs to limit the run")
    parser.add_argument("--chunk", type=int, default=40)
    parser.add_argument("--num-ctx", type=int, default=8192)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--score-only", action="store_true")
    parser.add_argument("--split", default="", help="Comma-separated splits to run, e.g. validation,test")
    parser.add_argument("--prompt", type=int, default=2, choices=(1, 2), help="Prompt version (1 = original)")
    parser.add_argument("--verify", action="store_true", help="Re-check each suggestion with a second narrow pass")
    parser.add_argument("--verify-model", help="Model for the verification pass (default: --model)")
    parser.add_argument("--no-guard", action="store_true", help="Keep questions and fragments the guard drops")
    parser.add_argument("--tag", default="", help="Output folder suffix so earlier results are kept")
    args = parser.parse_args()

    meetings = {}
    if args.dataset == "ami-full":
        meetings.update(load_ami_full())
    if args.dataset in ("ami", "all"):
        meetings.update(load_ami())
    if args.dataset in ("mock", "all"):
        meetings.update(load_mock())
    if args.meetings:
        wanted = set(args.meetings.split(","))
        meetings = {key: value for key, value in meetings.items() if key in wanted}

    if args.split:
        wanted_splits = set(args.split.split(","))
        meetings = {key: value for key, value in meetings.items() if value["split"] in wanted_splits}
    out_dir = ROOT / "outputs" / "extraction" / (args.model.replace(":", "_") + (f"_{args.tag}" if args.tag else ""))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"predictions_chunk{args.chunk}.jsonl"
    if not args.score_only:
        run(meetings, args.model, args.chunk, args.num_ctx, out_path, args.timeout, args.prompt, not args.no_guard,
            args.verify, args.verify_model)
    report = score(meetings, out_path)
    (out_dir / f"scores_chunk{args.chunk}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
