"""Evaluate a dedicated task-extraction pass on real AMI meetings (local Ollama only).

Tasks used to be extracted only as children of a decision in the same window. In AMI's human
annotation most action items have no such decision, so that design cannot find them. This pass asks
for tasks directly.

Gold: AMI's own human action items with linked utterances (actions.csv). A prediction is correct when
its cited line is gold evidence ("strict") or within --tolerance lines of it ("near"); a gold task is
found when any prediction is correct for it. AMI links only tasks that reached the summary, so some
predictions scored as wrong are real but minor tasks: precision here is a lower bound.

Develop on --split train; use validation to choose a setting and test once at the end.
  python scripts/run_task_extraction.py --model qwen2.5:3b --split train --series ES2008,IS1009,TS3005 --tail 0.25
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
from backend.app.extraction import InvalidModelOutput, LocalModelUnavailable, _transcript_lines, ollama_generate  # noqa: E402
from backend.app.task_extraction import CHECK_PROMPT, CHECK_SCHEMA, KINDS, PROMPT, SCHEMA  # noqa: E402,F401

CORPUS = ROOT / "work" / "datasets" / "decisiontrail-ami-v0.1"
ROLES = {"PM": "Project Manager", "ID": "Industrial Designer", "UI": "User Interface Designer", "ME": "Marketing Expert"}


def check(lines, segment_id, model):
    """Second narrow pass on one suggestion: is the cited line really work given out for later?"""
    i = [s["id"] for s in lines].index(segment_id)
    prompt = (CHECK_PROMPT + _transcript_lines(lines[max(0, i - 5):i]) + "\n>>> " + _transcript_lines([lines[i]])
              + "\n" + _transcript_lines(lines[i + 1:i + 4]))
    try:
        return json.loads(ollama_generate("http://127.0.0.1:11434", model, prompt, CHECK_SCHEMA, 120, 4096))["answer"]
    except (InvalidModelOutput, ValueError, KeyError):
        return "invalid"


def load(split, series):
    meetings, gold = defaultdict(list), defaultdict(list)
    keep = lambda r: r["split"] == split and (not series or r["series"] in series)  # noqa: E731
    with (CORPUS / "utterances.csv").open(encoding="utf-8-sig", newline="") as handle:
        for r in csv.DictReader(handle):
            if keep(r):
                meetings[r["meeting_id"]].append({"id": int(r["segment_id"]), "text": r["text"],
                                                  "speaker_name": ROLES.get(r["speaker_role"], r["speaker_role"])})
    with (CORPUS / "actions.csv").open(encoding="utf-8-sig", newline="") as handle:
        for r in csv.DictReader(handle):
            ids = {int(x) for x in r["evidence_segment_ids"].split(";") if x}
            if keep(r) and ids:
                gold[r["meeting_id"]].append({"ids": ids, "text": r["action_text"], "owner": r["draft_owner_name"]})
    return meetings, gold


def score(predictions, gold, tolerance):
    near = lambda p, g: any(abs(p["evidence_segment_id"] - i) <= tolerance for i in g["ids"])  # noqa: E731
    total = correct = owners = owner_ok = 0
    found = 0
    for meeting, items in predictions.items():
        total += len(items)
        correct += sum(any(near(p, g) for g in gold[meeting]) for p in items)
    for meeting, tasks in gold.items():
        for g in tasks:
            hits = [p for p in predictions.get(meeting, []) if near(p, g)]
            found += bool(hits)
            if hits and g["owner"]:
                owners += 1
                owner_ok += any((p["assignee"] or "").lower() == g["owner"].lower() for p in hits)
    count = sum(map(len, gold.values()))
    return {"precision": round(correct / total, 3) if total else None, "recall": round(found / count, 3),
            "predicted": total, "correct": correct, "gold": count, "found": found,
            "assignee_accuracy_on_found": f"{owner_ok}/{owners}"}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--split", default="train", choices=("train", "validation", "test"))
    ap.add_argument("--series", default="")
    ap.add_argument("--tail", type=float, default=1.0, help="Read only the last share of each meeting")
    ap.add_argument("--window", type=int, default=20)
    ap.add_argument("--tolerance", type=int, default=2)
    ap.add_argument("--check", action="store_true", help="Re-check each suggestion with a second narrow pass")
    ap.add_argument("--check-model", default="", help="Model for the second pass (default: --model)")
    ap.add_argument("--tag", default="v1")
    args = ap.parse_args()
    meetings, gold = load(args.split, set(filter(None, args.series.split(","))))
    out = ROOT / "outputs" / "tasks" / f"{args.model.replace(':', '_')}_{args.tag}_{args.split}_tail{args.tail}"
    out.mkdir(parents=True, exist_ok=True)
    cache = out / "predictions.jsonl"
    done = {}
    if cache.exists():
        done = {(r["meeting_id"], r["start"]): r for r in map(json.loads, cache.open(encoding="utf-8"))}
    predictions, seconds, failed = defaultdict(list), [], 0
    with cache.open("a", encoding="utf-8") as handle:
        for meeting, lines in sorted(meetings.items()):
            lines = lines[int(len(lines) * (1 - args.tail)):]
            for start in range(0, len(lines), args.window):
                part = lines[start:start + args.window]
                row = done.get((meeting, start))
                if row is None:
                    began, error, tasks = time.perf_counter(), None, []
                    try:
                        raw = ollama_generate("http://127.0.0.1:11434", args.model, PROMPT + _transcript_lines(part),
                                              SCHEMA, 120, 4096)
                        ids = {s["id"] for s in part}
                        tasks = [t for t in json.loads(raw)["tasks"] if t["evidence_segment_id"] in ids]
                    except LocalModelUnavailable as exc:
                        if not isinstance(exc.__cause__, TimeoutError):
                            raise  # Ollama is down or the model is missing: stop instead of scoring empty windows
                        error = "timed out: the model did not stop generating"
                    except (InvalidModelOutput, ValueError, KeyError) as exc:
                        error = str(exc)
                    row = {"meeting_id": meeting, "start": start, "seconds": round(time.perf_counter() - began, 2),
                           "error": error, "tasks": tasks}
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    handle.flush()
                seconds.append(row["seconds"])
                failed += bool(row["error"])
                seen = {p["evidence_segment_id"] for p in predictions[meeting]}
                predictions[meeting] += [t for t in row["tasks"] if t["kind"] in ("assigned", "volunteered")
                                         and t["evidence_segment_id"] not in seen]
    result = {"args": vars(args), "meetings": len(meetings), "windows": len(seconds), "failed": failed,
              "seconds_per_window": round(sum(seconds) / len(seconds), 2),
              "strict": score(predictions, gold, 0), "near": score(predictions, gold, args.tolerance)}
    if args.check:
        kept = defaultdict(list)
        checked = "checked.jsonl" if not args.check_model else f"checked_{args.check_model.replace(':', '_')}.jsonl"
        with (out / checked).open("w", encoding="utf-8") as handle:
            for meeting, items in predictions.items():
                for item in items:
                    verdict = check(meetings[meeting], item["evidence_segment_id"], args.check_model or args.model)
                    handle.write(json.dumps({"meeting_id": meeting, **item, "verdict": verdict}, ensure_ascii=False) + "\n")
                    if verdict == "work_after_meeting":
                        kept[meeting].append(item)
        result["checked_strict"], result["checked_near"] = score(kept, gold, 0), score(kept, gold, args.tolerance)
    (out / ("scores.json" if not args.check_model else f"scores_check_{args.check_model.replace(':', '_')}.json")).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
