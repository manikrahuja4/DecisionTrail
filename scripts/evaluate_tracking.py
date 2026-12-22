"""Evaluate cross-meeting status tracking on the team's 12 scripted meetings (P1-P3, meetings 2-4).

The earlier decisions given to the tracker are the answer files' decisions, so this measures
tracking alone, not errors passed on by extraction. Each method carries its own statuses from
meeting to meeting, as the app does. The app's own functions and status rules are used.

Methods:
  statement  the app's method until 19 December: every statement is retrieved against the open
             decisions (TF-IDF, 0.35) and checked by the verifier one statement at a time
  decision   one check per open decision, on the passages of the new meeting most like it

    python scripts/evaluate_tracking.py --method decision --model qwen2.5:1.5b
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.extraction import InvalidModelOutput  # noqa: E402
from backend.app.linking import (decision_excerpt, retrieve, tokens, verify_decision_with_model,  # noqa: E402
                                 verify_with_model)
from backend.app.pipeline import EXPLICIT  # noqa: E402
from backend.app.status_engine import OPEN_STATUSES, TransitionNotAllowed, transition  # noqa: E402
from scripts.score_recording import script_lines  # noqa: E402


def load(series):
    meetings = []
    for number in range(1, 5):
        answer = json.loads((ROOT / "recordings" / series / f"{series}-M{number}.answer.json").read_text(encoding="utf-8"))
        lines = script_lines(ROOT / "recordings" / series / f"{series}-M{number}.script.txt")
        meetings.append({"answer": answer, "lines": lines, "stem": f"{series}-M{number}"})
    return meetings


def decide(current, update_type, confidence, quote, threshold):
    """The app's apply_update rules without the database: ("applied", new status) or ("review", None)."""
    try:
        result = transition(current, update_type)
    except TransitionNotAllowed:
        return "review", None
    if result is None:
        return "ignored", None
    if update_type in EXPLICIT and not EXPLICIT[update_type].search(quote or ""):
        return "review", None
    if confidence is None or confidence < threshold:
        return "review", None
    return "applied", result[0]


def statement_method(candidates, lines, meeting_date, args, stats):
    statements = [{"index": i, "text": line["text"], "speaker": line["speaker"]}
                  for i, line in enumerate(lines) if len(tokens(line["text"])) >= 3]
    hits = retrieve(statements, candidates, args.similarity, 3, None)
    for statement, found in zip(statements, hits):
        if not found:
            continue
        options = [c for _, c in found]
        context = [{"speaker": x["speaker"], "text": x["text"]} for x in lines[max(0, statement["index"] - 2):statement["index"]]]
        stats["checks"] += 1
        try:
            verdict = verify_with_model({"speaker": statement["speaker"], "text": statement["text"]}, context, options,
                                        args.ollama, args.model, meeting_date)
        except InvalidModelOutput:
            stats["invalid"] += 1
            continue
        if verdict["candidate"] < 0 or verdict["update_type"] == "no_relation":
            continue
        yield options[verdict["candidate"]], verdict, statement["text"], statement["index"]


def decision_method(candidates, lines, meeting_date, args, stats):
    for candidate in candidates:
        shown, _ = decision_excerpt(candidate, lines, threshold=args.passage_threshold)
        if not shown:
            continue
        excerpt = [f"[{int(lines[j]['id'][1:])}] {lines[j]['speaker']}: {lines[j]['text']}" for j in shown]
        stats["checks"] += 1
        try:
            verdict = verify_decision_with_model(candidate, excerpt, args.ollama, args.model, meeting_date)
        except InvalidModelOutput:
            stats["invalid"] += 1
            continue
        if verdict["update_type"] == "no_relation":
            continue
        position = {int(lines[j]["id"][1:]): j for j in shown}
        j = position.get(verdict["line"])
        if j is None:
            stats["line_outside_excerpt"] += 1
            j = shown[len(shown) // 2]
        quote = " ".join(x["text"] for x in lines[max(0, j - 1):j + 2])
        yield candidate, verdict, quote, j


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--method", choices=("statement", "decision"), required=True)
    ap.add_argument("--model", default="qwen2.5:1.5b")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--similarity", type=float, default=0.35)
    ap.add_argument("--passage-threshold", type=float, default=0.12)
    ap.add_argument("--confidence", type=float, default=0.75)
    ap.add_argument("--series", nargs="*", default=["P1", "P2", "P3"])
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    method = statement_method if args.method == "statement" else decision_method
    stats, records = Counter(), []
    started = time.time()
    for series in args.series:
        meetings = load(series)
        status, decisions = {}, {}
        for number, meeting in enumerate(meetings):
            answer, lines = meeting["answer"], meeting["lines"]
            text_of = {x["id"]: x["text"] for x in lines}
            if number:
                candidates = [{"kind": "decision", "id": d["id"], "text": d["text"], "owner": d.get("owner"),
                               "deadline": d.get("deadline"), "status": status[d["id"]],
                               "evidence_text": d["evidence_text"]}
                              for d in decisions.values() if status[d["id"]] in OPEN_STATUSES]
                applied, linked = {}, set()
                for candidate, verdict, quote, j in method(candidates, lines, answer["meeting_date"], args, stats):
                    linked.add(candidate["id"])
                    outcome, new_status = decide(status[candidate["id"]], verdict["update_type"], verdict["confidence"],
                                                 quote, args.confidence)
                    stats[outcome] += 1
                    if outcome == "applied":
                        status[candidate["id"]] = new_status
                        candidate["status"] = new_status
                        applied[candidate["id"]] = {"status": new_status, "line": lines[j]["id"],
                                                    "type": verdict["update_type"]}
                gold = {u["decision_id"]: u["new_status"] for u in answer.get("updates", [])}
                records.append({"meeting": meeting["stem"], "gold": gold, "applied": applied, "linked": sorted(linked)})
            for d in answer["decisions"]:
                decisions[d["id"]] = {**d, "evidence_text": text_of.get(d["evidence_lines"][0], "")}
                status[d["id"]] = "Active"


    def score(changes_only):
        right = applied = gold_n = linked_right = linked_n = 0
        for r in records:
            gold = {k: v for k, v in r["gold"].items() if not changes_only or v != "Active"}
            got = {k: v["status"] for k, v in r["applied"].items() if not changes_only or v["status"] != "Active"}
            gold_n += len(gold)
            applied += len(got)
            right += sum(gold.get(k) == v for k, v in got.items())
            linked_n += len(r["linked"])
            linked_right += sum(k in r["gold"] for k in r["linked"])
        return {"applied": applied, "right": right, "precision": round(right / applied, 3) if applied else None,
                "gold": gold_n, "recall": round(right / gold_n, 3) if gold_n else None,
                "linked": linked_n, "linked_to_a_decision_with_an_update": linked_right}
    result = {"method": args.method, "model": args.model, "confidence": args.confidence,
              "similarity": args.similarity, "passage_threshold": args.passage_threshold,
              "seconds": round(time.time() - started), "stats": dict(stats),
              "all_updates": score(False), "status_changes_only": score(True), "records": records}
    print(json.dumps({k: v for k, v in result.items() if k != "records"}, indent=1))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
