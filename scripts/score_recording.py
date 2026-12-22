"""Score what the app saved for one of our recorded meetings against its answer file.

The script's lines (L001 | Speaker | text) are aligned to the app's transcript by matching words, so each
answer item's evidence lines become transcript lines. A saved decision or task is right when its evidence
line is within --tolerance transcript lines of an answer item's evidence; each answer item counts once, so
a second hit on it is reported as a repeat (not right). Recap lines (from the line where someone starts the
recap) are left out of the answer evidence, because everything is close to everything there; an item cited
only in the recap therefore counts as wrong, which is strict. Wrong items that land on a marked
non-decision (rejected idea, open question...) are labelled with its type.

  python scripts/score_recording.py --meeting f0423647 --answer recordings/P3/P3-M1.answer.json
Reads data/decisiontrail.db (no changes) and writes outputs/recordings/<answer name>.json.
"""
import argparse
import difflib
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.store import Store  # noqa: E402

WORD = re.compile(r"[a-z0-9']+")


def script_lines(path):
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        parts = [part.strip() for part in raw.split("|", 2)]
        if len(parts) == 3 and re.fullmatch(r"L\d+", parts[0]):
            lines.append({"id": parts[0], "speaker": parts[1], "text": parts[2]})
    return lines


def align(lines, segments):
    """{script line id: set of transcript segment ids} from matched words; unmatched lines take a neighbour's."""
    left = [(line["id"], word) for line in lines for word in WORD.findall(line["text"].lower())]
    right = [(seg["id"], word) for seg in segments for word in WORD.findall(seg["text"].lower())]
    matcher = difflib.SequenceMatcher(None, [w for _, w in left], [w for _, w in right], autojunk=False)
    found = {line["id"]: set() for line in lines}
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            found[left[block.a + k][0]].add(right[block.b + k][0])
    order = [line["id"] for line in lines]
    for index, key in enumerate(order):
        if not found[key]:
            for step in range(1, len(order)):
                for other in (index - step, index + step):
                    if 0 <= other < len(order) and found[order[other]]:
                        found[key] = set(found[order[other]])
                        break
                if found[key]:
                    break
    return found


def recap_start(lines):
    """Number of the first line in the last third where someone starts the recap, else past the end."""
    for line in lines[len(lines) * 2 // 3:]:
        if re.search(r"\brecap\b", line["text"], re.I):
            return int(line["id"][1:])
    return 10 ** 6


def first_name(name):
    return (name or "").strip().split(" ")[0].lower()


def score(kind, saved, answers, where, tolerance, non_decisions):
    rows, hit = [], {}
    def gap(item, segments):
        return min(abs(line - s) for line in item.get("lines", [item["line"]]) for s in segments)

    for item in saved:
        near = [a for a in answers if where[a["id"]] and gap(item, where[a["id"]]) <= tolerance]
        row = {"line": item["line"], "text": item["text"], "person": item["person"]}
        if near:
            answer = near[0]
            row["answer"] = answer["id"]
            if answer["id"] in hit:
                row["result"] = "repeat"
            else:
                hit[answer["id"]] = item
                row["result"] = "right"
                row["person_right"] = first_name(item["person"]) == first_name(answer["person"]) if answer["person"] else None
        else:
            row["result"] = "wrong"
            label = next((n["type"] for n in non_decisions
                          if n["segments"] and gap(item, n["segments"]) <= tolerance), None)
            if label:
                row["marked_in_answer_file_as"] = label
        rows.append(row)
    right = sum(row["result"] == "right" for row in rows)
    people = [row["person_right"] for row in rows if row.get("person_right") is not None]
    return {"saved": len(rows), "right": right, "repeats": sum(row["result"] == "repeat" for row in rows),
            "precision": round(right / len(rows), 3) if rows else None,
            "answer_items": len(answers), "found": len(hit), "recall": round(len(hit) / len(answers), 3) if answers else None,
            "person_right": f"{sum(people)} of {len(people)}",
            "missed": [a["id"] + ": " + a["text"] for a in answers if a["id"] not in hit], "items": rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--meeting", required=True, help="Meeting id, or its first characters")
    ap.add_argument("--answer", type=Path, required=True)
    ap.add_argument("--script", type=Path, help="Default: the answer file's .script.txt")
    ap.add_argument("--tolerance", type=int, default=2)
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "decisiontrail.db")
    args = ap.parse_args()
    script = args.script or args.answer.with_name(args.answer.name.replace(".answer.json", ".script.txt"))
    answer = json.loads(args.answer.read_text(encoding="utf-8"))
    db = sqlite3.connect(args.db)
    db.row_factory = sqlite3.Row
    matches = [row["id"] for row in db.execute("SELECT id FROM meetings WHERE id LIKE ?", (args.meeting + "%",))]
    if len(matches) != 1:
        sys.exit(f"{len(matches)} meetings match {args.meeting!r}")
    meeting_id = matches[0]
    store = Store(args.db)
    meeting = store.get(meeting_id)
    lines = script_lines(script)
    where_line = align(lines, meeting["segments"])
    cut = recap_start(lines)

    def segments_of(ids):
        kept = [i for i in ids if int(i[1:]) < cut] or ids
        return set().union(*(where_line.get(i, set()) for i in kept)) if kept else set()

    decisions = [{"id": d["id"], "text": d["text"], "person": d.get("owner"), "where": segments_of(d["evidence_lines"])}
                 for d in answer["decisions"]]
    tasks = [{"id": t["id"], "text": t["title"], "person": t.get("assignee"), "where": segments_of(t["evidence_lines"])}
             for t in answer["tasks"]]
    non = [{"type": n["type"], "segments": segments_of(n["lines"])} for n in answer.get("non_decisions", [])]
    where = {item["id"]: item["where"] for item in decisions + tasks}

    saved_decisions = [{"line": d["evidence_segment_id"], "text": d["text"], "person": d["owner"]}
                       for d in store.list_decisions(meeting_id)]
    # A task can cite several lines; it is one saved task, right if any of its lines is near an answer item.
    by_task = {}
    for row in db.execute(
            "SELECT t.id, t.title, t.assignee, e.segment_id FROM tasks t JOIN evidence e ON e.task_id = t.id "
            "WHERE t.meeting_id = ? AND t.archived_at IS NULL ORDER BY e.segment_id", (meeting_id,)):
        task = by_task.setdefault(row["id"], {"line": row["segment_id"], "lines": [], "text": row["title"],
                                              "person": row["assignee"]})
        task["lines"].append(row["segment_id"])
    saved_tasks = sorted(by_task.values(), key=lambda t: t["line"])
    review = [{"line": row["segment_id"], "text": json.loads(row["suggestion_json"] or "{}").get("text", ""),
               "person": None} for row in db.execute(
        "SELECT segment_id, suggestion_json FROM review_items WHERE meeting_id = ? AND review_type = 'possible_decision' "
        "AND status = 'open' ORDER BY segment_id", (meeting_id,))]

    result = {"meeting": meeting_id, "answer_file": str(args.answer.relative_to(ROOT)) if args.answer.is_absolute() else str(args.answer),
              "summary": json.loads(meeting["linking_summary"]) if isinstance(meeting.get("linking_summary"), str)
              else meeting.get("linking_summary"),
              "recap_from_line": f"L{cut:03d}" if cut < 10 ** 6 else None,
              "decisions": score("decision", saved_decisions, decisions, where, args.tolerance, non),
              "tasks": score("task", saved_tasks, tasks, where, args.tolerance, non),
              "review_possible_decisions": score("review", review, decisions, where, args.tolerance, non)}
    hit = {item["answer"] for item in result["decisions"]["items"] + result["review_possible_decisions"]["items"]
           if item["result"] == "right"}
    result["decisions_found_saved_or_review"] = f"{len(hit)} of {len(decisions)}"
    out = ROOT / "outputs" / "recordings" / args.answer.name.replace(".answer.json", ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    for name in ("decisions", "tasks", "review_possible_decisions"):
        part = result[name]
        print(f"\n{name}: {part['right']} right of {part['saved']} saved ({part['repeats']} repeats), "
              f"found {part['found']} of {part['answer_items']}, right person {part['person_right']}")
        for row in part["items"]:
            print(f"  [{row['line']:>4}] {row['result']:<6} {row.get('answer') or row.get('marked_in_answer_file_as') or '':<14}"
                  f" {row['text'][:70]} ({row['person']})")
        for missed in part["missed"]:
            print(f"  missed: {missed[:100]}")
    print(f"\nDecisions found, saved or in review: {result['decisions_found_saved_or_review']}\nWritten to {out}")


if __name__ == "__main__":
    main()
