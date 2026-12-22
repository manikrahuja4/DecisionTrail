"""Build two focused training sets from AMI's own human annotation (no model-made labels).

tasks      Window of 20 lines -> {"tasks": [...]}, with the prompt of scripts/run_task_extraction.py.
           Earlier sets only kept tasks nested in a decision, which left 0 tasks in training.
decisions  Excerpt around one marked line -> {"settled": true|false}: did the group settle on a choice here?
           Positives: AMI's decision-passage annotation (decision/manual, 47 meetings), which earlier sets
           did not use. Negatives: lines of the SAME 47 meetings at least MARGIN lines from every passage.
           (Elsewhere AMI marks only decisions that reached the summary, so "unmarked" is not a safe negative.)

Derived by rule, not annotated: task assignees (roles named in AMI's sentence), task titles (that sentence
without its subject) and the cited task line (evidence line sharing most words with the sentence).
Passages with no linked summary sentence have no known key line: they are kept out of training and written to
review_decision_passages.csv. Recap passages are left out.
Unlabelled lines that sound like a task are not used as negatives; they go to review_possible_tasks.csv.

Splits are the corpus splits by series, so no series is in two splits. Do not tune on test.
Usage: python scripts/build_focused_data.py [--out work/finetune/focused1]
"""
import argparse
import csv
import json
import random
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from backend.app.decision_lines import JUDGE_PROMPT  # noqa: E402,F401  (used by run_decision_lines)
from backend.app.extraction import _transcript_lines  # noqa: E402
from backend.app.linking import tokens  # noqa: E402
from convert_ami import ID, parse_href, span_words  # noqa: E402
from run_task_extraction import CORPUS, PROMPT, ROLES  # noqa: E402

AMI = ROOT / "work" / "datasets" / "ami"
WINDOW, MARGIN, AROUND = 20, 5, 8
SPLITS = ("train", "validation", "test")
ROLE_WORDS = (("Project Manager", r"project manager|\bPM\b"),
              ("Industrial Designer", r"indust\w* (?:designer|specialist)|\bID\b|industial and interface"),
              ("User Interface Designer", r"(?:user )?interface (?:designer|specialist)|\bUI\b"),
              ("Marketing Expert", r"marketing"))
EXTERNAL = re.compile(r"\bcoach|(?:receive|get)\b.*\b(?:instructions|information|e-?mail)", re.I)
SUBJECT = re.compile(r"^.{0,90}?\b(?:will|should|must|is to|are to|(?:was|were) instructed to)\s+(?:also\s+)?"
                     r"(?:have to\s+|be\s+(?=\w+ing\b))?", re.I)
TASK_LIKE = re.compile(
    r"\b(?:i'll|i will|i'm gonna|i'm going to|you'll|you will|you're gonna|you're going to|you (?:have|need) to|"
    r"(?:designer|expert|manager|specialist|executive)\b.{0,25}\b(?:will|gonna|going to|has to|should))\b.{0,40}"
    r"\b(?:work|look|prepare|think|design|find|write|send|e-?mail|put|post|create|make|finish|evaluat|present|check)", re.I)
DECISION_CUE = re.compile(r"\b(we'll|we will|let's|should|we could|we can|i think|go with|decide|agreed?|maybe|okay so)\b", re.I)
# The decision judge prompt lives in the app (the trained wording); imported above.


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load():
    lines, split, speakers = defaultdict(list), {}, {}
    for r in read(CORPUS / "utterances.csv"):
        m = r["meeting_id"]
        split[m] = r["split"]
        speakers.setdefault(m, defaultdict(list))[r["speaker"]].append((float(r["start"]), float(r["end"]), int(r["segment_id"])))
        lines[m].append({"id": int(r["segment_id"]), "text": r["text"],
                         "speaker_name": ROLES.get(r["speaker_role"], r["speaker_role"])})
    return lines, split, speakers


def evidence(row):
    return [int(x) for x in row["evidence_segment_ids"].split(";") if x]


# ----- Tasks -----------------------------------------------------------------------------------------

def task_items(action, by_id):
    """One item per named person, citing the evidence line that shares most words with AMI's sentence."""
    text, ids = action["action_text"], evidence(action)
    wanted = set(tokens(text))
    cited = max(ids, key=lambda i: (len(wanted & set(tokens(by_id[i]["text"]))), -i))
    head = re.split(r"\bwill\b|\bshould\b|\bmust\b|\bwere\b|\bwas\b", text, maxsplit=1)[0]
    people = [name for name, pattern in ROLE_WORDS if re.search(pattern, head, re.I)]
    title = SUBJECT.sub("", text, count=1).strip().rstrip(".")
    title = title[:1].upper() + title[1:]
    return cited, [{"evidence_segment_id": cited,
                    "kind": "volunteered" if who == by_id[cited]["speaker_name"] else "assigned",
                    "assignee": who, "title": title} for who in (people or [None])]


def build_tasks(lines, split, rng, negative_ratio, reviewed=None):
    """reviewed: {"items": {meeting: [item]}, "no": {(meeting, line)}, "unsure": {(meeting, line)}} from the filled sheet."""
    reviewed = reviewed or {"items": {}, "no": set(), "unsure": set()}
    rows, review = {s: [] for s in SPLITS}, []
    actions = defaultdict(list)
    for a in read(CORPUS / "actions.csv"):
        if a["evidence_segment_ids"]:
            actions[a["meeting_id"]].append(a)
    used = Counter()
    for m, segments in lines.items():
        by_id = {s["id"]: s for s in segments}
        items, dropped, flagged = [], set(), set()
        for a in actions[m]:
            flagged |= set(evidence(a))
            if EXTERNAL.search(a["action_text"]):
                dropped |= set(evidence(a))
                continue
            items.append(task_items(a, by_id))
            used[split[m]] += 1
        for item in reviewed["items"].get(m, []):
            items.append((item["evidence_segment_id"], [item]))
            flagged.add(item["evidence_segment_id"])
        dropped |= {i for meeting, i in reviewed["unsure"] if meeting == m}
        near_miss = {i for meeting, i in reviewed["no"] if meeting == m}
        unlabelled = {s["id"] for s in segments if TASK_LIKE.search(s["text"])
                      and not any(abs(s["id"] - f) <= MARGIN for f in flagged)} - near_miss
        if split[m] == "train":
            for i in sorted(unlabelled):
                review.append({"meeting_id": m, "segment_id": i, "speaker": by_id[i]["speaker_name"], "line": by_id[i]["text"],
                               "context": _transcript_lines(segments[max(0, i - 3):i + 3]),
                               "is_task (yes/no/unsure)": "", "assignee": "", "title": "", "reviewer": ""})
        negatives = []
        for start in range(0, len(segments), WINDOW // 2):
            part = segments[start:start + WINDOW]
            if len(part) < WINDOW // 2:
                continue
            ids = {s["id"] for s in part}
            if ids & dropped:
                continue
            found = list({(x["title"], x["assignee"]): x for cited, its in items if cited in ids for x in its}.values())
            row = {"job": "tasks", "meeting_id": m, "start": start, "prompt": PROMPT + _transcript_lines(part)}
            if found:
                rows[split[m]].append({**row, "kind": "positive", "completion": json.dumps({"tasks": found[:8]}, ensure_ascii=False)})
            elif not ids & flagged and not ids & unlabelled:
                negatives.append({**row, "kind": "negative", "completion": '{"tasks": []}',
                                  "hard": bool(ids & near_miss), "late": start >= len(segments) * 0.75})
        rows[split[m]] += negatives
    for s in SPLITS:
        positives = [r for r in rows[s] if r["kind"] == "positive"]
        negatives = [r for r in rows[s] if r["kind"] == "negative"]
        rng.shuffle(negatives)
        want = int(len(positives) * negative_ratio)
        hard = [r for r in negatives if r["hard"]][:want // 2]  # sounds like a task, checked and is not
        for r in hard:
            r["kind"] = "hard-negative"
        negatives = [r for r in negatives if r["kind"] == "negative"]
        want -= len(hard)
        late = [r for r in negatives if r["late"]][:want // 2]  # closing sections are where tasks are really given
        rest = [r for r in negatives if not r["late"]][:want - len(late)]
        rows[s] = positives + hard + late + rest
        for r in rows[s]:
            r.pop("late", None)
            r.pop("hard", None)
        rng.shuffle(rows[s])
    return rows, review, used


# ----- Decisions -------------------------------------------------------------------------------------

def load_passages(speakers):
    passages, cache = defaultdict(list), {}
    for path in sorted((AMI / "decision" / "manual").glob("*.decision.xml")):
        m = path.name.split(".")[0]
        for node in ET.parse(path).getroot():
            ids = set()
            for child in node:
                file, first, last = parse_href(child.get("href"))
                agent = file.split(".")[1]
                for w in span_words(AMI, m, agent, first, last, cache):
                    if w["start"] is not None:
                        ids |= {i for a, b, i in speakers[m][agent] if a - .01 <= w["start"] <= b + .01}
            if ids:
                passages[m].append({"id": node.get(ID), "ids": sorted(ids), "recap": node.get("recap") == "true",
                                    "external": node.get("external") == "true"})
    return passages


def excerpt(segments, i):
    return (_transcript_lines(segments[max(0, i - AROUND):i]) + "\n>>> " + _transcript_lines([segments[i]])
            + "\n" + _transcript_lines(segments[i + 1:i + 1 + AROUND]))


def build_decisions(lines, split, speakers, rng, negative_ratio, per_passage, reviewed=None):
    """reviewed: {passage id: [key lines]} for passages confirmed in the filled sheet."""
    rows, review, info = {s: [] for s in SPLITS}, [], Counter()
    summary = defaultdict(set)
    for d in read(CORPUS / "decisions.csv"):
        summary[d["meeting_id"]] |= set(evidence(d))
    for m, passages in load_passages(speakers).items():
        segments, inside, positives = lines[m], set(), {}
        for p in passages:
            inside |= set(range(p["ids"][0], p["ids"][-1] + 1))
            if p["recap"]:
                info["recap left out"] += 1
                continue
            linked = [i for i in p["ids"] if i in summary[m] and len(tokens(segments[i]["text"])) >= 2]
            if linked:
                marks = rng.sample(linked, min(per_passage, len(linked)))
            elif p["id"] in (reviewed or {}):
                marks = reviewed[p["id"]]
                info["passages added from review"] += 1
            else:
                info[f"{split[m]} passages without summary decision"] += 1
                marks = []  # AMI gives no key line here; a person adds it through review_decision_passages.csv
                if split[m] == "train":
                    review.append({"passage_id": p["id"], "meeting_id": m, "lines": f"{p['ids'][0]}-{p['ids'][-1]}",
                                   "transcript": _transcript_lines([segments[i] for i in p["ids"][:60]]),
                                   "is_decision (yes/no/unsure)": "", "decision_text": "", "owner": "", "key_lines": "", "reviewer": ""})
            for i in marks:
                positives[i] = p["id"]
        safe = [s["id"] for s in segments if len(tokens(s["text"])) >= 2
                and not any(j in inside for j in range(s["id"] - MARGIN, s["id"] + MARGIN + 1))
                and not any(abs(s["id"] - e) <= MARGIN for e in summary[m])]
        rng.shuffle(safe)
        hard = [i for i in safe if DECISION_CUE.search(segments[i]["text"])]
        want = int(len(positives) * negative_ratio)
        chosen = hard[: want // 2]
        taken = set(chosen)
        chosen += [i for i in safe if i not in taken][: want - len(chosen)]
        for i, source in [(i, source) for i, source in positives.items()] + [(i, None) for i in chosen]:
            rows[split[m]].append({"job": "decisions", "meeting_id": m, "segment_id": i, "passage_id": source,
                                   "kind": "positive" if source else "hard-negative" if i in taken else "negative",
                                   "prompt": JUDGE_PROMPT + excerpt(segments, i),
                                   "completion": json.dumps({"settled": bool(source)})})
    for s in SPLITS:
        rng.shuffle(rows[s])
    return rows, review, info


def write_csv(path, items):
    if path.exists() and any((r.get("reviewer") or "").strip() for r in read(path)):
        print(f"Kept {path.name}: it already has answers.")
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(items[0]))
        writer.writeheader()
        writer.writerows(items)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "work" / "finetune" / "focused1")
    ap.add_argument("--negative-ratio", type=float, default=1.5, help="Negatives per positive")
    ap.add_argument("--per-passage", type=int, default=2, help="Marked lines per decision passage")
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    lines, split, speakers = load()
    tasks, task_review, used = build_tasks(lines, split, rng, args.negative_ratio)
    decisions, decision_review, info = build_decisions(lines, split, speakers, rng, args.negative_ratio, args.per_passage)
    args.out.mkdir(parents=True, exist_ok=True)
    report = {"tasks_used_by_split": dict(used), "decision_notes": dict(info)}
    for s in SPLITS:
        for name, rows in (("tasks", tasks[s]), ("decisions", decisions[s])):
            with (args.out / f"{name}_{s}.jsonl").open("w", encoding="utf-8") as handle:
                handle.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            report[f"{name}_{s}"] = {"examples": len(rows), **Counter(r["kind"] for r in rows),
                                     "meetings": len({r["meeting_id"] for r in rows})}
        both = tasks[s] + decisions[s]
        rng.shuffle(both)
        with (args.out / f"{s}.jsonl").open("w", encoding="utf-8") as handle:  # both jobs mixed
            handle.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in both)
    write_csv(args.out / "review_possible_tasks.csv", task_review)
    write_csv(args.out / "review_decision_passages.csv", decision_review)
    report["review_sheets"] = {"possible_tasks": len(task_review), "decision_passages": len(decision_review)}
    (args.out / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
