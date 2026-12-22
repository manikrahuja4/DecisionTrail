"""Build work/finetune/focused3: AMI + ELITR + a few ICSI examples, using the filled review sheets.

The sheets say who reviewed each row. So far that is an AI assistant (Claude), not a person, so report these rows
as AI-reviewed. Rows marked "unsure" are never trained on. Where the reviewer disagreed with AMI's own annotators
(AMI marked a decision passage, the sheet says "no") the passage is left out instead of used as a negative.
Validation and test are the unchanged AMI files of focused1; ELITR test stays apart in test_elitr.jsonl.
Usage: python scripts/build_reviewed_data.py   (after build_focused_data.py and build_extra_data.py)
"""
import json
import random
import re
import shutil
from collections import Counter, defaultdict

from build_extra_data import A, FOCUSED, QMSUM, V, person, write
from build_focused_data import AROUND, JUDGE_PROMPT, PROMPT, build_decisions, build_tasks, excerpt, load, read
from backend.app.extraction import _transcript_lines
from elitr_corpus import meetings

PM, ID, UI, MK = "Project Manager", "Industrial Designer", "User Interface Designer", "Marketing Expert"
# Tasks next to a reviewed line that the sheet did not list. They share its window, so they must be labelled too.
NEARBY = [("ES2006b", 790, A, None, "Send the presentations to the project manager"),
          ("ES2006b", 794, V, PM, "Put the minutes in the project documents folder"),
          ("ES2007a", 429, A, MK, "Do the research on user requirements"),
          ("IS1006a", 364, A, None, "Work on the ideas and decide which are important"),
          ("IS1008b", 604, A, None, "Put the information in the shared folder"),
          ("TS3003a", 97, A, MK, "Work on user requirements, trend watching and product evaluation"),
          ("TS3006b", 976, A, MK, "List the functions for the menu screen"),
          ("TS3008a", 406, A, UI, "Look after the user-friendly part"),
          ("TS3008a", 409, A, MK, "Look out for what makes it trendy"),
          ("TS3009c", 785, A, UI, "Put the drawing in the shared folder"),
          ("TS3011c", 1025, A, None, "Put the notes on the shared folder")]
# Confirmed ELITR tasks, with every task in the window.
ELITR_TASKS = [("dev_010", 539, 549, [(543, A, "P15", "Prepare an internal poll with possible dates"),
                                      (546, A, "", "Fill in the internal poll"),
                                      (548, A, "P15", "E-mail the date options to the project officer")]),
               ("train_073", 332, 341, [(337, V, "P7", "Help [PERSON3] with [PROJECT2]")])]
ANSWER = {"tasks": "is_task (yes/no/unsure)", "decisions": "is_decision (yes/no/unsure)", "elitr": "correct (yes/no/unsure)"}


def sheet(folder, name):
    """A *_filled.csv copy wins over the original sheet."""
    path = FOCUSED / folder / f"{name}.csv"
    filled = path.with_name(f"{name}_filled.csv")
    return read(filled if filled.exists() else path)


def reviewed_tasks(lines):
    items, marks = defaultdict(list), {"no": set(), "unsure": set()}
    for row in sheet("focused1", "review_possible_tasks"):
        m, i, answer = row["meeting_id"], int(row["segment_id"]), row[ANSWER["tasks"]].strip().lower()
        if answer != "yes":
            marks["no" if answer == "no" else "unsure"].add((m, i))
            continue
        for who in [w.strip() for w in row["assignee"].split(";") if w.strip()] or [None]:
            kind = V if who == lines[m][i]["speaker_name"] else A
            items[m].append({"evidence_segment_id": i, "kind": kind, "assignee": who, "title": row["title"]})
    for m, i, kind, who, title in NEARBY:
        items[m].append({"evidence_segment_id": i, "kind": kind, "assignee": who, "title": title})
    return {"items": items, **marks}


def decision(meeting, line, prompt, settled, source):
    return {"job": "decisions", "meeting_id": meeting, "segment_id": line, "passage_id": source if settled else None,
            "kind": "positive" if settled else "hard-negative", "prompt": JUDGE_PROMPT + prompt,
            "completion": json.dumps({"settled": settled})}


def elitr_rows():
    all_meetings = {m["id"]: m["lines"] for m in meetings()}
    for row in sheet("extra1", "review_elitr_candidates"):
        answer = row[ANSWER["elitr"]].strip().lower()
        if row["maybe"] != "decision" or answer not in ("yes", "no"):
            continue
        lines, line = all_meetings[row["meeting_id"]], int(row["right_line"] or row["line"])
        k = next(k for k, s in enumerate(lines) if s["id"] == line)
        yield decision(row["meeting_id"], line, excerpt(lines, k), answer == "yes", f"{row['meeting_id']}:{line}")
    for name, first, last, found in ELITR_TASKS:
        lines = all_meetings["meeting_en_" + name]
        tasks = [{"evidence_segment_id": line, "kind": kind, "assignee": person(who) if who else None, "title": title}
                 for line, kind, who, title in found]
        yield {"job": "tasks", "meeting_id": "meeting_en_" + name, "start": first, "kind": "positive",
               "prompt": PROMPT + _transcript_lines([s for s in lines if first <= s["id"] <= last]),
               "completion": json.dumps({"tasks": tasks}, ensure_ascii=False)}


def icsi_rows():
    for row in sheet("extra1", "review_icsi_decisions"):
        if row[ANSWER["decisions"]].strip().lower() != "yes":
            continue
        _, _, split, n = row["meeting"].split("-")
        turns = json.loads((QMSUM / f"Academic.{split}.jsonl").read_text(encoding="utf-8").splitlines()[int(n)])["meeting_transcripts"]
        lines = [{"id": i, "speaker_name": t["speaker"], "text": " ".join(re.sub(r"\{[^}]*\}|@ @", " ", t["content"]).split())[:400]}
                 for i, t in enumerate(turns)]
        for line in map(int, row["key_lines"].split(";")):
            yield decision(row["meeting"], line, excerpt(lines, line), True, f"{row['meeting']}:{line}")


def main():
    rng = random.Random(13)
    lines, split, speakers = load()
    passages = {r["passage_id"]: [int(i) for i in r["key_lines"].split(";")] for r in sheet("focused1", "review_decision_passages")
                if r[ANSWER["decisions"]].strip().lower() == "yes"}
    tasks = build_tasks(lines, split, rng, 1.5, reviewed_tasks(lines))[0]["train"]
    decisions = build_decisions(lines, split, speakers, rng, 1.5, 2, passages)[0]["train"]
    unsure = {(r["meeting_id"], int(r["line"])) for r in sheet("extra1", "review_picks")
              if r["job"] == "decision" and r[ANSWER["elitr"]].strip().lower() != "yes"}

    def extra(name):
        rows = [json.loads(x) for x in (FOCUSED / "extra1" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
        return [r for r in rows if (r["meeting_id"], r.get("segment_id")) not in unsure]

    new = extra("train") + list(elitr_rows()) + list(icsi_rows())
    train = list({r["prompt"]: r for r in tasks + decisions + new}.values())
    rng.shuffle(train)
    out = FOCUSED / "focused3"
    out.mkdir(exist_ok=True)
    write(out / "train.jsonl", train)
    write(out / "test_elitr.jsonl", extra("test"))
    for name in ("validation.jsonl", "test.jsonl"):
        shutil.copyfile(FOCUSED / "focused1" / name, out / name)
    report = {"train": len(train), **Counter(f"{r['job']} {r['kind']}" for r in train),
              "by_source": Counter("ELITR" if r["meeting_id"].startswith("meeting_en") else
                                   "ICSI" if r["meeting_id"].startswith("qmsum") else "AMI" for r in train)}
    (out / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
