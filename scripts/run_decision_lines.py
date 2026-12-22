"""Find decisions in full AMI meetings by asking a focused model about every line (local Ollama only).

For each line with at least two content words, the model sees the training excerpt (8 lines either side,
the line marked >>>) and answers {"settled": true|false}. Its probability of "true" is kept, so cut-offs
can be compared without asking again. Lines said yes within --join lines of each other form one
suggested decision, because a decision is usually spoken over several lines.

Gold, from AMI's human annotation:
- summary: the decisions in AMI's meeting summaries (decisions.csv), cited by their evidence lines.
- passages: AMI's decision passages (decision/manual), where they exist for the meeting.
A suggestion is right when one of its lines is within --tolerance lines of a gold line. AMI marks only
the decisions that reached its summary, so "summary" precision is a lower limit.

Answers are cached in outputs/decisions_lines/<model>_<split>/answers.jsonl, so a stopped run resumes.
  python scripts/run_decision_lines.py --model decisiontrail-focused3-ep2 --split test
"""
import argparse
import json
import math
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from backend.app.linking import tokens  # noqa: E402
from build_focused_data import CORPUS, JUDGE_PROMPT, evidence, excerpt, load, load_passages, read  # noqa: E402

CUTS = (0.1, 0.2, 0.3, 0.5, 0.7, 0.8, 0.9, 0.95)


def ask(model, prompt, url):
    """Return (P(settled=true), answer text, seconds) from the local Ollama service."""
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "logprobs": True, "top_logprobs": 5,
                       "options": {"temperature": 0, "num_predict": 8, "num_ctx": 4096}}).encode()
    began = time.perf_counter()
    request = urllib.request.Request(url + "/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=300) as response:
        payload = json.loads(response.read())
    seconds = time.perf_counter() - began
    for step in payload.get("logprobs") or []:
        options = {}
        for item in step.get("top_logprobs", []):   # " false" and "false" are different tokens: keep the likelier
            key = item["token"].strip()
            options[key] = max(options.get(key, -50.0), item["logprob"])
        if "true" in options or "false" in options:
            yes = math.exp(options.get("true", -50.0))
            no = math.exp(options.get("false", -50.0))
            return yes / (yes + no), payload["response"], seconds
    return None, payload.get("response", ""), seconds


def groups(lines, join):
    """Merge said-yes line numbers that lie within `join` lines of each other."""
    result = []
    for i in sorted(lines):
        if result and i - result[-1][-1] <= join:
            result[-1].append(i)
        else:
            result.append([i])
    return result


def score(chosen, gold, tolerance, join):
    near = lambda group, ids: any(abs(i - g) <= tolerance for i in group for g in ids)  # noqa: E731
    predicted = correct = found = total = 0
    for meeting, lines in chosen.items():
        for group in groups(lines, join):
            predicted += 1
            correct += any(near(group, ids) for ids in gold.get(meeting, []))
    for meeting, items in gold.items():
        made = groups(chosen.get(meeting, []), join)
        for ids in items:
            total += 1
            found += any(near(group, ids) for group in made)
    p = correct / predicted if predicted else 0.0
    r = found / total if total else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0,
            "suggested": predicted, "right": correct, "gold": total, "found": found}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--split", default="test", choices=("validation", "test"))
    ap.add_argument("--meetings", default="", help="Comma-separated meeting IDs (default: all in the split)")
    ap.add_argument("--tolerance", type=int, default=2)
    ap.add_argument("--join", type=int, default=3)
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    args = ap.parse_args()
    lines, split, speakers = load()
    meetings = sorted(m for m in lines if split[m] == args.split)
    if args.meetings:
        meetings = [m for m in meetings if m in args.meetings.split(",")]
    summary = defaultdict(list)
    for d in read(CORPUS / "decisions.csv"):
        if d["meeting_id"] in meetings and evidence(d):
            summary[d["meeting_id"]].append(set(evidence(d)))
    passages = defaultdict(list)
    for m, items in load_passages(speakers).items():
        if m in meetings:
            passages[m] += [set(p["ids"]) for p in items if not p["recap"]]
    out = ROOT / "outputs" / "decisions_lines" / f"{args.model.replace(':', '_')}_{args.split}"
    out.mkdir(parents=True, exist_ok=True)
    cache = out / "answers.jsonl"
    done = {}
    if cache.exists():
        done = {(r["meeting_id"], r["segment_id"]): r for r in map(json.loads, cache.open(encoding="utf-8"))}
    todo = [(m, s) for m in meetings for s in lines[m] if len(tokens(s["text"])) >= 2]
    print(f"{len(meetings)} meetings, {len(todo)} lines to ask, {len(done)} already answered", flush=True)
    began = time.time()
    with cache.open("a", encoding="utf-8") as handle:
        for n, (m, s) in enumerate(todo, 1):
            if (m, s["id"]) in done:
                continue
            index = next(k for k, x in enumerate(lines[m]) if x["id"] == s["id"])
            p, text, seconds = ask(args.model, JUDGE_PROMPT + excerpt(lines[m], index), args.ollama)
            row = {"meeting_id": m, "segment_id": s["id"], "p_true": p, "answer": text, "seconds": round(seconds, 2)}
            done[(m, s["id"])] = row
            handle.write(json.dumps(row) + "\n")
            handle.flush()
            if n % 200 == 0:
                print(f"{n}/{len(todo)} lines, {time.strftime('%H:%M')}", flush=True)
    rows = [done[(m, s["id"])] for m, s in todo]
    unreadable = sum(r["p_true"] is None for r in rows)
    with_passages = [m for m in meetings if passages.get(m)]
    result = {"model": args.model, "split": args.split, "meetings": len(meetings), "lines": len(rows),
              "unreadable": unreadable, "seconds_per_line": round(sum(r["seconds"] for r in rows) / max(1, len(rows)), 2),
              "summary_decisions": sum(map(len, summary.values())),
              "meetings_with_passages": len(with_passages), "cuts": {}}
    for cut in CUTS:
        chosen = defaultdict(list)
        for r in rows:
            if r["p_true"] is not None and r["p_true"] >= cut:
                chosen[r["meeting_id"]].append(r["segment_id"])
        both = {m: summary.get(m, []) + passages.get(m, []) for m in with_passages}
        result["cuts"][str(cut)] = {
            "summary": score(chosen, summary, args.tolerance, args.join),
            "summary_or_passage (meetings with passages)": score({m: chosen[m] for m in with_passages}, both,
                                                                 args.tolerance, args.join)}
    (out / "scores.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
