"""Two-level decision step on cached answers (no new model calls): lines >= --cut are saved, unsure lines
from --review up to --cut that lie more than 3 lines from every saved line go to the review queue.
Uses the answers of scripts/run_decision_lines.py and the same gold and matching rule (within 2 lines),
on the test meetings that have AMI's full decision marking.
  python scripts/score_review_tier.py --model decisiontrail-focused3-ep2
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from backend.app.decision_lines import JOIN, join_lines  # noqa: E402
from build_focused_data import CORPUS, evidence, load, load_passages, read  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--cut", type=float, default=0.5)
    ap.add_argument("--review", type=float, nargs="*", default=[0.2, 0.3, 0.4])
    args = ap.parse_args()
    lines, split, speakers = load()
    rows = [json.loads(x) for x in (ROOT / "outputs" / "decisions_lines" / f"{args.model}_test" / "answers.jsonl")
            .open(encoding="utf-8")]
    meetings = sorted({r["meeting_id"] for r in rows})
    gold = defaultdict(list)
    for d in read(CORPUS / "decisions.csv"):
        if d["meeting_id"] in meetings and evidence(d):
            gold[d["meeting_id"]].append(set(evidence(d)))
    marked = set()
    for m, items in load_passages(speakers).items():
        if m in meetings and any(not p["recap"] for p in items):
            marked.add(m)
            gold[m] += [set(p["ids"]) for p in items if not p["recap"]]
    gold = {m: g for m, g in gold.items() if m in marked}
    near = lambda group, ids: any(abs(i - g) <= 2 for i in group for g in ids)  # noqa: E731
    result = {"model": args.model, "meetings": len(marked), "gold": sum(map(len, gold.values())), "levels": {}}
    for low in args.review:
        saved_n = saved_ok = review_n = review_ok = found_saved = found_any = 0
        for m in marked:
            p = {r["segment_id"]: r["p_true"] for r in rows if r["meeting_id"] == m and r["p_true"] is not None}
            sure = [i for i, v in p.items() if v >= args.cut]
            unsure = [i for i, v in p.items() if low <= v < args.cut and all(abs(i - j) > JOIN for j in sure)]
            saved, review = join_lines(sure), join_lines(unsure)
            saved_n += len(saved); review_n += len(review)
            saved_ok += sum(any(near(g, ids) for ids in gold[m]) for g in saved)
            review_ok += sum(any(near(g, ids) for ids in gold[m]) for g in review)
            for ids in gold[m]:
                a = any(near(g, ids) for g in saved)
                found_saved += a
                found_any += a or any(near(g, ids) for g in review)
        total = result["gold"]
        result["levels"][str(low)] = {
            "saved": saved_n, "saved_right": saved_ok, "saved_precision": round(saved_ok / saved_n, 3),
            "review_items": review_n, "review_items_per_meeting": round(review_n / len(marked), 1),
            "review_right": review_ok, "found_saved_only": round(found_saved / total, 3),
            "found_saved_or_review": round(found_any / total, 3)}
    out = ROOT / "outputs" / "decisions_lines" / f"{args.model}_test" / "review_tier.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
