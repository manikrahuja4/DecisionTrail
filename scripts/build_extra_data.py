"""Build extra training data from public project meetings (ELITR Minuting Corpus), in the build_focused_data.py format.

Positives start from a human-written minutes line and the transcript lines a human aligned to it. The picks below
were then read in context and completed by an AI assistant (Claude): cited line, assignee, title and any other task
in the window. No person has reviewed them yet, so review_picks.csv lists them all for a person to confirm.
Negatives are stretches a human annotator marked as small talk (problem label 4), so they are easy negatives.
Everything uncertain goes to a review sheet, not to training: the other ELITR candidates, and decision answers for
ICSI meetings from QMSum. QMSum "Product" meetings are AMI (already used, some in our test set) and are left out.

--out       only the new data. ELITR train+dev -> train, test+test2 -> test. Never train on test.
--combined  AMI (--base) train plus the new train. Validation and test stay AMI only, so scores remain comparable;
            the new test set is kept apart as test_elitr.jsonl.
Licence: ELITR is CC BY-NC-SA 4.0 (non-commercial, share-alike). Cite Nedoluzhko et al., LREC 2022.
Usage: python scripts/build_extra_data.py
"""
import argparse
import json
import random
import re
import shutil
from collections import Counter

from build_focused_data import AROUND, DECISION_CUE, JUDGE_PROMPT, PROMPT, ROOT, TASK_LIKE, excerpt, write_csv
from backend.app.extraction import _transcript_lines
from backend.app.linking import tokens
from elitr_corpus import COMMIT, SMALL_TALK, candidates, meetings

FOCUSED = ROOT / "work" / "finetune"
QMSUM = ROOT / "work" / "datasets" / "qmsum"
A, V = "assigned", "volunteered"
# (meeting, first line, last line, [(cited line, kind, people, title)]); P6 = PERSON6, no people = null assignee.
TASKS = [
    ("dev_004", 90, 102, [(94, V, "P6", "Rewrite the introduction bullets into text"),
                          (95, V, "P6", "Rewrite the morphology section into sentences")]),
    ("dev_010", 561, 573, [(566, A, "", "Fill in the internal poll by the end of the week"),
                           (568, A, "", "Get the date options ready by Monday or Tuesday")]),
    ("dev_010", 1014, 1020, [(1018, V, "P10", "Send the SLT findings PDF")]),
    ("dev_010", 1019, 1030, [(1021, A, "P8", "Prepare the slides and video for the system paper presentation"),
                             (1028, A, "P8", "Send the Overleaf link for the slides")]),
    ("dev_010", 1031, 1043, [(1034, A, "", "Record a dry run demo for the IWSLT presentation"),
                             (1036, A, "P8", "Share the Overleaf link")]),
    ("train_023", 23, 35, [(27, V, "P3", "Prepare for the watching session"),
                           (28, V, "P3", "Prepare the data for SLT")]),
    ("train_037", 319, 331, [(324, A, "", "Double check the header of work package six"),
                             (328, A, "", "Contact [ORGANIZATION3] and check how to explain the spending")]),
    ("train_045", 108, 120, [(113, V, "P7", "Ask [PERSON2] and [PERSON11] for a review"),
                             (116, A, "P7", "Send them the current version of the book")]),
    ("train_060", 76, 87, [(83, V, "P10", "Prepare the script for the English-Czech model")]),
    ("train_070", 29, 41, [(36, V, "P9", "Send an e-mail to [PERSON6] about GitHub access"),
                           (36, A, "P2 P3", "Send the login and SSH key to [PERSON6]")]),
    ("train_073", 252, 264, [(257, V, "P3", "Visualize the learning curves")]),
    ("train_073", 452, 464, [(452, V, "P8", "Get the results for the combination of constraints"),
                             (457, V, "P7", "Look at the results tomorrow"),
                             (459, A, "P8", "Send a link to the data or results")]),
    ("train_074", 275, 287, [(280, V, "P6", "Check the original paper again")]),
    ("test_007", 19, 31, [(27, V, "P10", "Check whether the e-mail from [PERSON4] arrived"),
                          (30, V, "P6", "Add [PERSON10] to the mailing list")]),
    ("test_007", 106, 118, [(110, A, "P10", "Check the process of applying for the visa"),
                            (112, A, "P10", "Check the status of the paperwork with [PERSON8]")]),
    ("test_007", 176, 188, [(181, A, "P9", "Prepare the leaflets for participants")]),
    ("test_007", 227, 239, [(232, V, "P2", "Discuss the next steps with [PERSON7]"),
                            (235, V, "P2", "Run the translation on CPUs")]),
    ("test_009", 251, 263, [(256, A, "P5", "Investigate the problem further"),
                            (260, A, "P13", "Get the presentation platform running locally")]),
    ("test_010", 305, 317, [(310, A, "P4", "Make sure to be included in task 6.2")]),
    ("test_011", 224, 234, [(227, V, "P6", "Add [PERSON5] to the group")]),
    ("test_013", 73, 85, [(83, A, "P14", "Ask [PERSON4] and [PERSON13] for the input files")]),
    ("test_014", 436, 448, [(438, A, "P7 P12", "Synchronize on the file conversion tools")]),
    ("test_016", 238, 250, [(243, A, "P8", "Send the path to the source files to [PERSON11]"),
                            (243, A, "P11", "Apply the models to the source files")]),
    ("test_017", 744, 756, [(750, V, "P11", "Write the data questions on Slack")]),
    ("test2_002", 118, 130, [(123, A, "P10", "Finish the language model checking of ASR outputs"),
                             (129, A, "P10", "Synchronize with [PERSON8] and [PERSON3] about the tools"),
                             (130, A, "P8", "Incorporate the tools")]),
    ("test2_002", 389, 401, [(394, A, "P8 P18 P3", "Write the first specification of requirements for pipeline set-ups")]),
    ("test2_006", 250, 262, [(252, A, "P10 P14", "Evaluate the workers in the pipeline"),
                             (254, A, "", "Get in touch with [PERSON8] about the evaluation tool")]),
    ("test2_006", 380, 392, [(386, A, "P12", "Implement the tool"),
                             (392, A, "P14", "Contact [PERSON12] to arrange the technical call")]),
]
DECISIONS = {  # meeting -> lines where the group settles on a choice
    "dev_004": [273], "dev_010": [80, 661, 985, 1002], "train_016": [53], "train_045": [177], "train_060": [80],
    "train_074": [751], "test_004": [188], "test_010": [164, 249], "test_016": [239], "test_017": [523]}
# Read and rejected: marked as small talk in the corpus, but people ask for or promise work there.
NOT_QUIET = {"test_001", "train_012"}
ICSI_DECISION = re.compile(r"\b(?:decid\w*|decision|agree\w*|conclu\w*|settle\w*)\b", re.I)


def person(code):
    return "PERSON" + code[1:]


def build(rng, ratio):
    rows = {(job, split): [] for job in ("tasks", "decisions") for split in ("train", "test")}
    picks, quiet = [], {"train": [], "test": []}
    for m in meetings():
        name, lines, split = m["id"].replace("meeting_en_", ""), m["lines"], m["split"]
        at = {s["id"]: k for k, s in enumerate(lines)}
        used = set()
        for meeting, first, last, items in TASKS:
            if meeting != name:
                continue
            cited = [i[0] for i in items]
            part = [s for s in lines if first <= s["id"] <= last]
            # Trim the edges at random so the task is not always at the same place in the window.
            part = part[rng.randint(0, min(3, [s["id"] for s in part].index(min(cited)))):]
            spare = len(part) - 1 - [s["id"] for s in part].index(max(cited))
            part = part[:len(part) - rng.randint(0, min(2, spare))]
            used |= {at[s["id"]] for s in part}
            tasks = []
            for line, kind, people, title in items:
                text = lines[at[line]]
                for who in [person(p) for p in people.split()] or [None]:
                    assert kind == A or who == text["speaker_name"], (name, line, who, text)
                    assert who is None or any(who in (s["speaker_name"], *re.findall(r"PERSON\d+", s["text"])) for s in part), (name, who)
                    tasks.append({"evidence_segment_id": line, "kind": kind, "assignee": who, "title": title})
                    picks.append({"split": split, "job": "task", "meeting_id": m["id"], "line": line,
                                  "transcript": _transcript_lines(part), "assignee": who or "", "title": title,
                                  "correct (yes/no/unsure)": "", "correction": "", "reviewer": ""})
            rows["tasks", split].append({"job": "tasks", "meeting_id": m["id"], "start": at[part[0]["id"]],
                                         "prompt": PROMPT + _transcript_lines(part), "kind": "positive",
                                         "completion": json.dumps({"tasks": tasks}, ensure_ascii=False)})
        for line in DECISIONS.get(name, []):
            k = at[line]
            used |= set(range(k - AROUND, k + AROUND + 1))
            rows["decisions", split].append({"job": "decisions", "meeting_id": m["id"], "segment_id": line,
                                             "passage_id": f"{name}:{line}", "kind": "positive",
                                             "prompt": JUDGE_PROMPT + excerpt(lines, k), "completion": '{"settled": true}'})
            picks.append({"split": split, "job": "decision", "meeting_id": m["id"], "line": line,
                          "transcript": excerpt(lines, k), "assignee": "", "title": "", "correct (yes/no/unsure)": "",
                          "correction": "", "reviewer": ""})
        # Small talk: at least 80% marked by a person, nothing that reached the minutes, nothing that sounds like work.
        k = 0
        while name not in NOT_QUIET and k + 17 <= len(lines):
            block = lines[k:k + 17]
            marks = [m["labels"][s["id"]] for s in block]
            if (sum(SMALL_TALK in x for x in marks) >= 0.8 * 17 and not any("minuted" in x for x in marks)
                    and not used & set(range(k, k + 17))
                    and not any(TASK_LIKE.search(s["text"]) or re.search(r"\b(?:i will|i'll|please|you should|decid\w+|agreed?)\b", s["text"], re.I)
                                for s in block)):
                quiet[split].append((m["id"], lines, k))
                k += 17
            else:
                k += 1
    for split, blocks in quiet.items():
        rng.shuffle(blocks)
        wants = {job: round(ratio * len(rows[job, split])) for job in ("tasks", "decisions")}
        n = wants["tasks"]
        for meeting, lines, k in blocks[:n]:
            first = k + rng.randint(0, 3)
            part = lines[first:first + rng.randint(10, 13)]
            rows["tasks", split].append({"job": "tasks", "meeting_id": meeting, "start": first, "kind": "negative",
                                         "prompt": PROMPT + _transcript_lines(part), "completion": '{"tasks": []}'})
        for meeting, lines, k in blocks[::-1][:wants["decisions"]]:  # the same stretches may serve both jobs
            middle = [i for i in range(k + AROUND - 2, k + AROUND + 3) if len(tokens(lines[i]["text"])) >= 2] or [k + AROUND]
            mark = next((i for i in middle if DECISION_CUE.search(lines[i]["text"])), middle[0])
            rows["decisions", split].append({"job": "decisions", "meeting_id": meeting, "segment_id": lines[mark]["id"],
                                             "passage_id": None, "kind": "negative",
                                             "prompt": JUDGE_PROMPT + excerpt(lines, mark), "completion": '{"settled": false}'})
    return rows, picks, {s: len(b) for s, b in quiet.items()}


def review_elitr():
    """Train-side candidates that were not picked. Test candidates stay out, so nobody trains on them by mistake."""
    near = {(n, i) for n, _, _, items in TASKS for line, *_ in items for i in range(line - 2, line + 3)}
    for c in candidates():
        name = c["meeting_id"].replace("meeting_en_", "")
        taken = (name, c["cited"]) in near if c["kind"] == "task" else any(abs(c["cited"] - i) <= 2 for i in DECISIONS.get(name, []))
        if c["split"] == "train" and not taken:
            lines = c["meeting"]["lines"]
            k = next(k for k, s in enumerate(lines) if s["id"] == c["cited"])
            yield {"meeting_id": c["meeting_id"], "line": c["cited"], "maybe": c["kind"], "minutes_line": c["note"],
                   "transcript": excerpt(lines, k), "correct (yes/no/unsure)": "", "right_line": "", "assignee": "",
                   "title_or_decision": "", "reviewer": ""}


def review_icsi():
    for split in ("train", "val", "test"):
        for n, raw in enumerate((QMSUM / f"Academic.{split}.jsonl").read_text(encoding="utf-8").splitlines()):
            row = json.loads(raw)
            for q in row["specific_query_list"]:
                turns = sorted({i for a, b in q["relevant_text_span"] for i in range(int(a), int(b) + 1)})
                if ICSI_DECISION.search(q["query"] + " " + q["answer"]) and 0 < len(turns) <= 30:
                    said = [f"[{i}] {t['speaker']}: {t['content']}" for i, t in enumerate(row["meeting_transcripts"]) if i in set(turns)]
                    yield {"meeting": f"qmsum-academic-{split}-{n}", "question": q["query"], "answer": q["answer"],
                           "transcript": "\n".join(said), "is_decision (yes/no/unsure)": "", "decision_text": "", "owner": "",
                           "key_lines": "", "reviewer": ""}


def write(path, rows):
    with path.open("w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="extra1", help="New folder name in work/finetune")
    ap.add_argument("--combined", default="focused2")
    ap.add_argument("--base", default="focused1", help="Read only")
    ap.add_argument("--negative-ratio", type=float, default=1.5)
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args()
    assert args.base not in (args.out, args.combined), "The base set must not be overwritten."
    rng = random.Random(args.seed)
    rows, picks, quiet = build(rng, args.negative_ratio)
    out, both, base = FOCUSED / args.out, FOCUSED / args.combined, FOCUSED / args.base
    out.mkdir(parents=True, exist_ok=True)
    both.mkdir(parents=True, exist_ok=True)
    report = {"small_talk_blocks_available": quiet}
    for (job, split), items in rows.items():
        rng.shuffle(items)
        write(out / f"{job}_{split}.jsonl", items)
        report[f"{job}_{split}"] = {"examples": len(items), **Counter(r["kind"] for r in items)}
    for split in ("train", "test"):
        mixed = rows["tasks", split] + rows["decisions", split]
        rng.shuffle(mixed)
        write(out / f"{split}.jsonl", mixed)
    for name, sheet in (("review_picks", picks), ("review_elitr_candidates", list(review_elitr())),
                        ("review_icsi_decisions", list(review_icsi()))):
        write_csv(out / f"{name}.csv", sheet)
        report[name] = len(sheet)
    for name in ("validation.jsonl", "test.jsonl"):
        shutil.copyfile(base / name, both / name)
    shutil.copyfile(out / "test.jsonl", both / "test_elitr.jsonl")
    ami = [json.loads(x) for x in (base / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    train = ami + rows["tasks", "train"] + rows["decisions", "train"]
    rng.shuffle(train)
    write(both / "train.jsonl", train)
    report["combined_train"] = {"examples": len(train), "from_ami": len(ami), **Counter(f"{r['job']} {r['kind']}" for r in train)}
    for folder in (out, both):
        (folder / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
