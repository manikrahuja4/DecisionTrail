"""Build QLoRA training data for the extraction model (FYP-I Gantt row 11), versions 2 and 3.

Each example is one transcript chunk: the prompt is exactly the one the app sends to
Ollama (backend.app.extraction._prompt) and the target is the gold JSON for decisions
whose first evidence utterance lies in that chunk, including their tasks and dependencies.

Why version 2 (run 1 learned to answer "no decisions" for everything):
  * targets keep the labelled tasks and dependencies instead of always-empty lists;
  * positive chunks are multiplied by window offsets and, for the mock meetings, by
    consistent speaker-name swaps, so owners are learnt from context, not memorised names;
  * negatives are capped (--negative-share, default 0.3 of the train set) and include hard
    negatives from the team-labelled ICSI meetings: proposals, rejected ideas and
    statements the team marked NOT_A_DECISION;
  * team-labelled ICSI decisions (APPROVED) add real, human-labelled positives.

Version 3 (--ami-full) adds the other 21 AMI training series from the converted corpus
(work/datasets/decisiontrail-ami-v0.1, AMI's own human decision links), with:
  * a cap on new AMI positive windows (--ami-positives) so mock and ICSI are not swamped;
  * AMI negatives only from chunks with no decision- or action-related utterance within
    --ami-margin lines, because AMI links only the decisions that reached the summary;
  * "hard" AMI negatives first: such chunks that still use decision-like phrasing.
Negative chunks never contain any evidence utterance of a labelled decision.

Splits never leak: validation and test meetings are not trained on (AMI keeps the corpus split).
  train       AMI ES2008, IS1009, TS3005 (+21 series with --ami-full); mock S1, S2, S4, S5, S7; ICSI Bed
  validation  AMI ES2002; mock S6
  test        mock S3, S8

Usage: python scripts/build_finetune_data.py [--chunk 20] [--out work/finetune/iter3]
       python scripts/build_finetune_data.py --ami-full --out work/finetune/iter4
"""
import argparse
import csv
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.app.extraction import _prompt  # noqa: E402
from run_extraction_baseline import AMI_DIR, AMI_SERIES, MOCK_DIR, chunks, load_ami, load_mock, read  # noqa: E402

AMI_SERIES_USED = AMI_SERIES  # already loaded from docs/dataset/ami-labels (ES2002 is validation there)

TEAM_DIR = ROOT / "docs" / "team-dataset"
AMI_FULL = ROOT / "work" / "datasets" / "decisiontrail-ami-v0.1"
CUE = re.compile(r"\b(we'll|we will|let's|let us|should|we could|we can|i think we|go with|decide|agreed?|maybe)\b",
                 re.IGNORECASE)
SWAP_NAMES = ["Ayesha", "Usman", "Fatima", "Zain", "Maryam", "Hamza", "Noor", "Daniyal", "Sana", "Omar",
              "Laiba", "Hassan", "Iqra", "Faisal", "Rabia", "Talha"]


def norm_owner(value):
    return None if not value or value.strip().lower() in ("unassigned", "none", "") else value.strip()


# ----- Labels beyond the evaluation loaders: tasks and dependencies --------------------------------

def mock_extras():
    """Tasks and dependencies per mock decision id, with utterance keys resolved to segment ids."""
    keys, decision_text, extras = {}, {}, {}
    for path in sorted(MOCK_DIR.glob("S*_utterances.csv")):
        for row in read(path):
            keys[row["utterance_key"]] = (row["meeting_id"], int(row["segment_id"]))
        for item in read(path.with_name(path.name.replace("_utterances", "_decisions"))):
            decision_text[item["decision_id"]] = item["decision_text"]
            extras.setdefault(item["decision_id"], {"tasks": [], "dependencies": []})
            for target in [value.strip() for value in (item.get("dependencies") or "").split(";") if value.strip()]:
                extras[item["decision_id"]]["dependencies"].append(target)
        tasks_path = path.with_name(path.name.replace("_utterances", "_tasks"))
        if tasks_path.exists():
            for task in read(tasks_path):
                evidence = [keys[key] for key in task["evidence_utterance_keys"].split(";") if key in keys]
                if task["decision_id"] and evidence:
                    extras.setdefault(task["decision_id"], {"tasks": [], "dependencies": []})["tasks"].append(
                        {"title": task["title"], "meeting_id": evidence[0][0], "segment": evidence[0][1],
                         "assignee": norm_owner(task["assignee"])})
    # Dependencies that name another decision use that decision's text.
    for value in extras.values():
        value["dependencies"] = [decision_text.get(target, target) for target in value["dependencies"]]
    return extras


def ami_extras():
    """AMI action items linked to a decision of the same meeting become that decision's tasks."""
    extras = {}
    for path in sorted(AMI_DIR.glob("*_actions.csv")):
        for row in read(path):
            if not row["linked_decision_id"] or not row["evidence_segment_ids"]:
                continue
            segment = int(row["evidence_segment_ids"].split(";")[0])
            extras.setdefault(row["linked_decision_id"], {"tasks": [], "dependencies": []})["tasks"].append(
                {"title": row["action_text"], "meeting_id": row["meeting_id"], "segment": segment,
                 "assignee": norm_owner(row.get("draft_owner_name") or row.get("owner"))})
    return extras


def load_icsi():
    """Team-labelled ICSI Bed meetings: approved decisions as positives, the rest as hard negatives."""
    decisions = list(csv.DictReader((TEAM_DIR / "decision_events_ICSI_Bed.csv").open(encoding="utf-8")))
    wanted = {row["meeting"] for row in decisions}
    utterances = {}
    for row in csv.DictReader((TEAM_DIR / "transcript_ICSI_all.csv").open(encoding="utf-8")):
        if row["meeting"] in wanted:
            number = int(row["utt_id"].split("-")[1])
            utterances.setdefault(row["meeting"], []).append(
                {"id": number, "start": float(row["start_sec"] or 0), "end": float(row["start_sec"] or 0),
                 "speaker_id": row["speaker"], "speaker_name": row["speaker"], "text": row["text"].strip()})
    meetings = {}
    for meeting_id, segments in utterances.items():
        meetings[meeting_id] = {"dataset": "icsi", "split": "train", "segments": sorted(segments, key=lambda s: s["id"]),
                                "decisions": [], "hard_negative_segments": set(), "update_segments": set()}
    for row in decisions:
        ids = sorted(int(value.strip().split("-")[1]) for value in row["evidence_utts"].split(",") if value.strip())
        if not ids or row["meeting"] not in meetings:
            continue
        meeting = meetings[row["meeting"]]
        if row["kind"] == "DECISION" and row["status"] == "APPROVED":
            meeting["decisions"].append({"id": row["event_id"], "segments": set(ids), "owner": None, "deadline": None,
                                         "text": row["decision_text"], "reason": None})
        elif row["kind"] == "NOT_A_DECISION" or row["status"] in ("PROPOSED", "REJECTED"):
            meeting["hard_negative_segments"].update(ids)
        else:
            # Revisions and reaffirmations are cross-meeting updates (FYP-II); keep them out of the targets.
            meeting["update_segments"].update(ids)
    return meetings


def load_ami_full(skip_series):
    """AMI training series from the converted corpus, in the same shape as run_extraction_baseline.load_ami."""
    roles = {"PM": "Project Manager", "ID": "Industrial Designer", "UI": "User Interface Designer",
             "ME": "Marketing Expert"}
    meetings = {}
    with (AMI_FULL / "utterances.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "train" or row["series"] in skip_series:
                continue
            meeting = meetings.setdefault(row["meeting_id"], {
                "dataset": "ami", "split": "train", "segments": [], "decision_segments": set(),
                "action_segments": set(), "decisions": []})
            sid = int(row["segment_id"])
            meeting["segments"].append({"id": sid, "start": float(row["start"]), "end": float(row["end"]),
                                        "speaker_id": row["speaker"],
                                        "speaker_name": roles.get(row["speaker_role"], row["speaker_role"]),
                                        "text": row["text"]})
            if row["ami_decision_related"] == "yes":
                meeting["decision_segments"].add(sid)
            if row["ami_action_related"] == "yes":
                meeting["action_segments"].add(sid)
    with (AMI_FULL / "decisions.csv").open(encoding="utf-8-sig", newline="") as handle:
        for item in csv.DictReader(handle):
            if item["meeting_id"] in meetings and item["evidence_segment_ids"]:
                meetings[item["meeting_id"]]["decisions"].append({
                    "id": item["decision_id"],
                    "segments": {int(v) for v in item["evidence_segment_ids"].split(";") if v},
                    "owner": None, "deadline": None, "text": item["decision_text"], "reason": None})
    return meetings


# ----- Targets ------------------------------------------------------------------------------------

def target_for(part, meeting, meeting_id, extras):
    ids = {item["id"] for item in part}
    decisions = []
    for decision in sorted(meeting["decisions"], key=lambda d: min(d["segments"])):
        evidence = sorted(decision["segments"] & ids)
        if not evidence or min(decision["segments"]) not in ids:
            continue  # A decision belongs to the chunk holding its first evidence utterance.
        extra = extras.get(decision["id"], {"tasks": [], "dependencies": []})
        tasks = [{"title": task["title"], "evidence_segment_id": task["segment"], "assignee": task["assignee"],
                  "due_date": None}
                 for task in extra["tasks"] if task["meeting_id"] == meeting_id and task["segment"] in ids]
        dependencies = [{"target": target, "evidence_segment_id": evidence[-1]} for target in extra["dependencies"]]
        decisions.append({"text": decision["text"], "evidence_segment_ids": evidence,
                          "owner": norm_owner(decision["owner"]), "deadline": decision["deadline"],
                          "reason": decision["reason"], "tasks": tasks, "dependencies": dependencies})
    return {"decisions": decisions}


def windows(segments, size, offsets):
    ordered = sorted(segments, key=lambda item: item["id"])
    for offset in offsets:
        for index in range(offset, len(ordered), size):
            part = ordered[index:index + size]
            if len(part) >= size // 2:
                yield offset, part


def swap_names(part, target, names, rng):
    """Consistently rename speakers (and their mentions) in a chunk and its target."""
    speakers = sorted({item["speaker_name"] for item in part if item.get("speaker_name")})
    mapping = dict(zip(speakers, rng.sample(names, len(speakers)))) if len(speakers) <= len(names) else {}
    if not mapping:
        return None
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, mapping)) + r")\b")
    rename = lambda text: pattern.sub(lambda m: mapping[m.group(1)], text) if text else text  # noqa: E731
    new_part = [{**item, "speaker_id": mapping.get(item["speaker_id"], item["speaker_id"]),
                 "speaker_name": mapping.get(item["speaker_name"], item["speaker_name"]), "text": rename(item["text"])}
                for item in part]
    text = json.dumps(target, ensure_ascii=False)
    return new_part, json.loads(rename(text))


def example(meeting_id, meeting, index, part, target, kind):
    return {"meeting_id": meeting_id, "chunk": index, "dataset": meeting["dataset"], "kind": kind,
            "prompt": _prompt(part, meeting.get("date")), "completion": json.dumps(target, ensure_ascii=False)}


def build(chunk, negative_share, swaps, seed, ami_full=False, ami_positives=160, ami_margin=10):
    rng = random.Random(seed)
    extras = {**mock_extras(), **ami_extras()}
    meetings = {**load_ami(), **load_mock()}
    icsi = load_icsi()
    rows = {"train": [], "validation": [], "test": []}
    positives, negatives, hard = [], [], []

    for meeting_id, meeting in meetings.items():
        if meeting["split"] != "train":
            # Evaluation: plain consecutive chunks exactly as the app sends them.
            for index, part in enumerate(chunks(meeting["segments"], chunk)):
                rows[meeting["split"]].append(example(meeting_id, meeting, index, part,
                                                      target_for(part, meeting, meeting_id, extras), "eval"))
            continue
        for offset, part in windows(meeting["segments"], chunk, (0, chunk // 2)):
            target = target_for(part, meeting, meeting_id, extras)
            if target["decisions"]:
                positives.append(example(meeting_id, meeting, offset, part, target, "positive"))
                if meeting["dataset"] == "mock":
                    for _ in range(swaps):
                        swapped = swap_names(part, target, SWAP_NAMES, rng)
                        if swapped:
                            positives.append(example(meeting_id, meeting, offset, *swapped, "positive-swap"))
            elif offset == 0 and not ({item["id"] for item in part} & meeting["decision_segments"]):
                negatives.append(example(meeting_id, meeting, offset, part, target, "negative"))

    if ami_full:
        ami_pos, ami_hard, ami_neg = [], [], []
        for meeting_id, meeting in load_ami_full(set(AMI_SERIES_USED)).items():
            ordered = sorted(meeting["segments"], key=lambda item: item["id"])
            position = {item["id"]: index for index, item in enumerate(ordered)}
            flagged = {position[i] for i in meeting["decision_segments"] | meeting["action_segments"] if i in position}
            for offset, part in windows(ordered, chunk, (0, chunk // 2)):
                target = target_for(part, meeting, meeting_id, {})
                if target["decisions"]:
                    ami_pos.append(example(meeting_id, meeting, offset, part, target, "positive-ami"))
                    continue
                if offset != 0:
                    continue
                lo, hi = position[part[0]["id"]] - ami_margin, position[part[-1]["id"]] + ami_margin
                if any(lo <= index <= hi for index in flagged):
                    continue  # too close to a labelled decision or action: AMI may simply not have linked it
                text = " ".join(item["text"] for item in part)
                (ami_hard if len(CUE.findall(text)) >= 2 else ami_neg).append(
                    example(meeting_id, meeting, offset, part, target, "negative-ami"))
        rng.shuffle(ami_pos)
        positives += ami_pos[:ami_positives]
        rng.shuffle(ami_hard)
        rng.shuffle(ami_neg)
        for item in ami_hard:
            item["kind"] = "hard-negative-ami"
        hard += ami_hard[:max(0, int(len(positives) * negative_share / (1 - negative_share) * 0.4))]
        negatives += ami_neg

    for meeting_id, meeting in icsi.items():
        ordered = meeting["segments"]
        position = {item["id"]: index for index, item in enumerate(ordered)}
        seen = set()
        anchors = [(min(d["segments"]), "positive") for d in meeting["decisions"]]
        anchors += [(sid, "hard-negative") for sid in sorted(meeting["hard_negative_segments"])]
        for anchor, kind in anchors:
            if anchor not in position:
                continue
            start = max(0, position[anchor] - chunk // 4)
            part = ordered[start:start + chunk]
            ids = {item["id"] for item in part}
            key = (meeting_id, start)
            if key in seen or ids & meeting["update_segments"]:
                continue
            seen.add(key)
            target = target_for(part, meeting, meeting_id, {})
            if kind == "positive" and target["decisions"]:
                positives.append(example(meeting_id, meeting, start, part, target, "positive-icsi"))
            elif kind == "hard-negative" and not target["decisions"] and not any(
                    d["segments"] & ids for d in meeting["decisions"]):
                hard.append(example(meeting_id, meeting, start, part, target, "hard-negative"))

    # Negatives: every hard negative, then ordinary ones up to the target share.
    wanted = int(len(positives) * negative_share / (1 - negative_share))
    rng.shuffle(negatives)
    rng.shuffle(negatives)
    chosen = hard[:wanted] + negatives[:max(0, wanted - len(hard))]
    rows["train"] = positives + chosen
    rng.shuffle(rows["train"])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--chunk", type=int, default=20)
    parser.add_argument("--negative-share", type=float, default=0.3)
    parser.add_argument("--swaps", type=int, default=1, help="Name-swapped copies per mock positive chunk")
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--out", type=Path, default=ROOT / "work" / "finetune" / "iter3")
    parser.add_argument("--ami-full", action="store_true", help="Add the other AMI training series (version 3)")
    parser.add_argument("--ami-positives", type=int, default=160, help="Cap on new AMI positive windows")
    parser.add_argument("--ami-margin", type=int, default=10,
                        help="AMI negatives keep this many lines away from any decision/action utterance")
    args = parser.parse_args()
    rows = build(args.chunk, args.negative_share, args.swaps, args.seed, args.ami_full, args.ami_positives,
                 args.ami_margin)
    args.out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for split, items in rows.items():
        with (args.out / f"{split}.jsonl").open("w", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        completions = [json.loads(item["completion"]) for item in items]
        summary[split] = {"examples": len(items),
                          "with_decisions": sum(1 for c in completions if c["decisions"]),
                          "decisions": sum(len(c["decisions"]) for c in completions),
                          "tasks": sum(len(d["tasks"]) for c in completions for d in c["decisions"]),
                          "dependencies": sum(len(d["dependencies"]) for c in completions for d in c["decisions"]),
                          "kinds": dict(Counter(item["kind"] for item in items))}
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
