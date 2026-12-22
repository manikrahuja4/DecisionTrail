"""Evaluate cross-meeting linking, update types, status tracking and deadlines on the labelled mock meetings.

The app's own functions are used (retrieve, verify_with_*, transition, resolve_deadline).
Inputs are the labelled utterances and labelled decisions, so this measures these
steps alone, not errors passed on by transcription or extraction. The meetings are
scripted and AI-labelled: quote the results as "scripted meetings".

    python scripts/evaluate_linking.py --json outputs/linking_eval_keywords.json
    python scripts/evaluate_linking.py --model qwen2.5:3b --json outputs/linking_eval_3b.json   (needs Ollama)
"""
import argparse
import csv
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.dates import resolve_deadline  # noqa: E402
from backend.app.extraction import InvalidModelOutput  # noqa: E402
from backend.app.linking import retrieve, tokens, verify_with_keywords, verify_with_model  # noqa: E402
from backend.app.pipeline import EXPLICIT  # noqa: E402
from backend.app.status_engine import (OPEN_STATUSES, STATUSES, UPDATE_TYPES, TransitionNotAllowed,  # noqa: E402
                                       transition)

MOCK = ROOT / "docs" / "dataset" / "mock"


def read(pattern):
    rows = []
    for path in sorted(MOCK.glob(pattern)):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows += list(csv.DictReader(handle))
    return rows


def prf(right, predicted, actual):
    p = right / predicted if predicted else 0.0
    r = right / actual if actual else 0.0
    return {"right": right, "predicted": predicted, "actual": actual, "precision": round(p, 3),
            "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0}


def macro_f1(pairs, labels):
    """Mean F1 over the labels that occur in the answers or the predictions."""
    scores = []
    for label in labels:
        tp = sum(a == p == label for a, p in pairs)
        predicted, actual = sum(p == label for _, p in pairs), sum(a == label for a, _ in pairs)
        if predicted or actual:
            scores.append(2 * tp / (predicted + actual))
    return round(sum(scores) / len(scores), 3) if scores else None


def confusion(pairs):
    table = defaultdict(Counter)
    for actual, predicted in pairs:
        table[actual][predicted] += 1
    return {actual: dict(row) for actual, row in table.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--threshold", type=float, default=0.35, help="similarity threshold (app default 0.35)")
    parser.add_argument("--confidence", type=float, default=0.75, help="auto-apply threshold (app default 0.75)")
    parser.add_argument("--model", help="Ollama verifier model; without it the app's keyword rules are used")
    parser.add_argument("--ollama", default="http://127.0.0.1:11434")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()

    utterances, decisions = read("S*_utterances.csv"), {r["decision_id"]: r for r in read("S*_decisions.csv")}
    text_of = {r["utterance_key"]: r["text"] for r in utterances}
    meetings = defaultdict(list)
    for row in utterances:
        meetings[row["meeting_id"]].append(row)

    def candidate(decision_id, status):
        row = decisions[decision_id]
        return {"kind": "decision", "id": decision_id, "text": row["decision_text"], "reason": row["reason"],
                "owner": row["initial_owner"] or row["owner"], "status": status,
                "evidence_text": " ".join(text_of[k] for k in row["evidence_utterance_keys"].split(";") if k in text_of),
                "deadline": row["initial_deadline"] or None, "targets": [t for t in row["dependencies"].split(";") if t]}

    gold = {}                       # status according to the labels
    auto, accepted = {}, {}         # status from the system: auto-applied only / every suggestion accepted
    records, engine, invalid, seconds = [], [], 0, 0.0
    for meeting_id in sorted(meetings):
        rows = sorted(meetings[meeting_id], key=lambda r: int(r["segment_id"]))
        scenario = rows[0]["scenario"]
        # As in run_linking, the candidate list is fixed when the meeting starts.
        options = [candidate(d, s) for d, s in gold.items() if d.startswith(scenario + "-") and s in OPEN_STATUSES]
        eligible = [r for r in rows if len(tokens(r["text"])) >= 3]
        hits = dict(zip([r["utterance_key"] for r in eligible], retrieve(eligible, options, args.threshold, 3)))
        ranks = dict(zip([r["utterance_key"] for r in rows], retrieve(rows, options, 0.0, 3)))
        for index, row in enumerate(rows):
            linked = row["linked_decision_id"] or None
            if not options:
                continue
            found = hits.get(row["utterance_key"]) or []
            choices = [item for _, item in found]
            verdict = {"candidate": -1, "update_type": "no_relation", "confidence": None}
            if choices and args.model:
                began = time.time()
                try:
                    verdict = verify_with_model({"speaker": row["speaker"], "text": row["text"]},
                                                [{"speaker": r["speaker"], "text": r["text"]} for r in rows[max(0, index - 2):index]],
                                                choices, args.ollama, args.model, row["meeting_date"], 600)
                except InvalidModelOutput:
                    invalid += 1
                    verdict = verify_with_keywords(row, choices)
                seconds += time.time() - began
            elif choices:
                verdict = verify_with_keywords(row, choices)
            kind = verdict["update_type"] if verdict["candidate"] >= 0 else "no_relation"
            picked = choices[verdict["candidate"]]["id"] if kind != "no_relation" else None
            records.append({"key": row["utterance_key"], "split": row["split"], "gold_link": linked,
                            "gold_type": row["update_type"] if linked else "no_relation", "link": picked, "type": kind,
                            "confidence": verdict["confidence"], "choices": [c["id"] for c in choices],
                            "top3": [c["id"] for _, c in ranks[row["utterance_key"]]],
                            "linkable": bool(linked) and any(o["id"] == linked for o in options)})
            if picked:
                explicit = kind not in EXPLICIT or bool(EXPLICIT[kind].search(row["text"]))
                sure = verdict["confidence"] is not None and verdict["confidence"] >= args.confidence and explicit
                for state, allowed in ((auto, sure), (accepted, True)):
                    if allowed and picked in state:
                        try:
                            state[picked] = transition(state[picked], kind)[0]
                        except TransitionNotAllowed:
                            pass
        for row in rows:            # move the labelled statuses on, in spoken order
            linked = row["linked_decision_id"]
            if linked:
                expected = row["status"].split(";")[0]
                try:
                    got = transition(gold[linked], row["update_type"])[0]
                except (TransitionNotAllowed, KeyError) as exc:
                    got = f"not allowed: {exc}"
                engine.append((expected, got))
                gold[linked] = expected
            if row["is_decision"] == "yes" and row["decision_id"] and row["decision_id"] not in gold:
                gold[row["decision_id"]] = auto[row["decision_id"]] = accepted[row["decision_id"]] = "Active"

    report = {"threshold": args.threshold, "verifier": args.model or "keyword rules", "invalid_replies": invalid,
              "seconds_per_check": round(seconds / max(1, sum(bool(r["choices"]) for r in records)), 1), "splits": {}}
    for name, splits in (("all", {"train", "validation", "test"}), ("test", {"test"}), ("validation", {"validation"})):
        chosen = [r for r in records if r["split"] in splits]
        links = [r for r in chosen if r["linkable"]]
        both = [r for r in links if r["link"] == r["gold_link"]]
        last = {d: decisions[d]["final_status"] for d in gold if decisions[d]["split"] in splits}
        pairs = lambda state: [(last[d], state[d]) for d in last]  # noqa: E731
        report["splits"][name] = {
            "statements": len(chosen), "labelled_links": len(links), "labelled_but_not_open_at_meeting_start":
                sum(bool(r["gold_link"]) and not r["linkable"] for r in chosen),
            "recall_at_1": round(sum(r["top3"][:1] == [r["gold_link"]] for r in links) / max(1, len(links)), 3),
            "recall_at_3": round(sum(r["gold_link"] in r["top3"] for r in links) / max(1, len(links)), 3),
            "recall_at_3_above_threshold": round(sum(r["gold_link"] in r["choices"] for r in links) / max(1, len(links)), 3),
            "link": prf(len(both), sum(bool(r["link"]) for r in chosen), len(links)),
            "link_and_type": prf(sum(r["type"] == r["gold_type"] for r in both),
                                 sum(bool(r["link"]) for r in chosen), len(links)),
            "type_accuracy_when_link_right": round(sum(r["type"] == r["gold_type"] for r in both) / max(1, len(both)), 3),
            "type_macro_f1": macro_f1([(r["gold_type"], r["type"]) for r in chosen], UPDATE_TYPES),
            "type_confusion": confusion([(r["gold_type"], r["type"]) for r in chosen]),
            "decisions": len(last),
            "final_status": {mode: {"accuracy": round(sum(a == p for a, p in pairs(state)) / max(1, len(last)), 3),
                                    "right": sum(a == p for a, p in pairs(state)),
                                    "macro_f1": macro_f1(pairs(state), STATUSES), "confusion": confusion(pairs(state))}
                             for mode, state in (("always_active", dict.fromkeys(last, "Active")),
                                                 ("applied_automatically", auto), ("all_suggestions_accepted", accepted))}}
    report["engine_with_correct_update_types"] = {"right": sum(a == b for a, b in engine), "total": len(engine),
                                                  "wrong": [p for p in engine if p[0] != p[1]],
                                                  "macro_f1": macro_f1(engine, STATUSES)}
    # Deadlines: the date rules on the labelled evidence text.
    right = missed = wrong = invented = empty = 0
    for decision_id, row in decisions.items():
        keys = [k for k in row["evidence_utterance_keys"].split(";") if k in text_of]
        date = next(r["meeting_date"] for r in meetings[row["meeting_id"]])
        got = resolve_deadline(" ".join(text_of[k] for k in keys), date)[0]
        want = row["initial_deadline"] or (None if row["deadline_history"] else row["deadline"]) or None
        if want:
            right, missed, wrong = right + (got == want), missed + (got is None), wrong + (got not in (None, want))
        else:
            empty, invented = empty + 1, invented + (got is not None)
    report["deadline_rules"] = {"with_deadline": right + missed + wrong, "right": right, "missed": missed, "wrong": wrong,
                                "without_deadline": empty, "invented": invented}
    print(json.dumps(report, indent=1))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({**report, "records": records}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
