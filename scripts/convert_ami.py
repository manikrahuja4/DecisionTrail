"""Convert AMI Meeting Corpus manual annotations into DecisionTrail dataset files.

Source: AMI Meeting Corpus manual annotations v1.6.2 (CC BY 4.0),
https://groups.inf.ed.ac.uk/ami/download/ . Carletta (2007).

Labels taken from AMI (human annotated by the AMI project):
  * dialogue-act segmentation, speaker, timing and dialogue-act type;
  * ami_decision_related: the dialogue act is linked by AMI annotators to a
    sentence in the "decisions" section of the meeting's abstractive summary
    (the decision-related dialogue acts used by Hsueh & Moore, 2007);
  * ami_action_related: likewise for the "actions" section;
  * decision_text / action_text: the AMI summary sentence itself.

Nothing here is model output. Columns that AMI does not provide (owner,
deadline, reason, cross-meeting link, update type, status) are left blank for
DecisionTrail annotators. The only pre-fill is draft_owner_role in actions.csv,
copied by a deterministic pattern from the AMI action sentence text and marked
as a draft that a person must confirm.

Usage:
  python scripts/convert_ami.py --ami work/datasets/ami --output work/datasets/decisiontrail-ami-v0.1
"""
import argparse
import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

NITE = "{http://nite.sourceforge.net/}"
ID = NITE + "id"
HREF = re.compile(r"^(?P<file>[^#]+)#id\((?P<start>[^)]+)\)(?:\.\.id\((?P<end>[^)]+)\))?$")
ROLE_NAMES = {"PM": "Project Manager", "ID": "Industrial Designer", "UI": "User Interface Designer",
              "ME": "Marketing Expert"}
ROLE_PATTERN = re.compile(
    r"\b(project manager|industrial designer|user interface designer|interface designer|marketing expert|marketing)\b",
    re.I)
ROLE_FROM_TEXT = {"project manager": "PM", "industrial designer": "ID", "user interface designer": "UI",
                  "interface designer": "UI", "marketing expert": "ME", "marketing": "ME"}
# The subset proposed for DecisionTrail's own owner/deadline/link/status labelling:
# four complete four-meeting series, one or more from each recording site.
LABELLING_SERIES = ("ES2002", "ES2008", "IS1009", "TS3005")


def parse_href(value):
    match = HREF.match(value)
    if not match:
        raise ValueError(f"Unrecognised NITE reference: {value}")
    return match["file"], match["start"], match["end"] or match["start"]


def load_words(ami, meeting, agent, cache):
    key = (meeting, agent)
    if key not in cache:
        path = ami / "words" / f"{meeting}.{agent}.words.xml"
        order, words = [], {}
        if path.exists():
            for element in ET.parse(path).getroot():
                word_id = element.get(ID)
                if word_id is None:
                    continue
                order.append(word_id)
                if element.tag == "w":
                    start, end = element.get("starttime"), element.get("endtime")
                    words[word_id] = {
                        "text": element.text or "", "punc": element.get("punc") == "true",
                        "start": float(start) if start else None, "end": float(end) if end else None,
                    }
        cache[key] = ({word_id: i for i, word_id in enumerate(order)}, order, words)
    return cache[key]


def span_words(ami, meeting, agent, start_id, end_id, cache):
    index, order, words = load_words(ami, meeting, agent, cache)
    if start_id not in index or end_id not in index:
        return []
    return [words[w] for w in order[index[start_id]:index[end_id] + 1] if w in words]


def join_words(words):
    text = ""
    for word in words:
        token = word["text"].replace("&#39;", "'")
        text += token if (word["punc"] or not text) else " " + token
    return text.strip()


def da_types(ami):
    root = ET.parse(ami / "ontologies" / "da-types.xml").getroot()
    return {element.get(ID): element.get("gloss") for element in root.iter() if element.get(ID)}


def meeting_roles(ami):
    roles, dates = {}, {}
    for meeting in ET.parse(ami / "corpusResources" / "meetings.xml").getroot():
        observation = meeting.get("observation")
        dates[observation] = meeting.get("dateOnly")
        for speaker in meeting:
            roles[(observation, speaker.get("nxt_agent"))] = speaker.get("role")
    return roles, dates


def summary_sentences(ami, meeting):
    path = ami / "abstractive" / f"{meeting}.abssumm.xml"
    sentences = {}
    for section in ET.parse(path).getroot():
        for sentence in section:
            if sentence.tag == "sentence":
                sentences[sentence.get(ID)] = {"section": section.tag, "text": " ".join((sentence.text or "").split())}
    return sentences


def summary_links(ami, meeting):
    path = ami / "extractive" / f"{meeting}.summlink.xml"
    links = defaultdict(list)
    if not path.exists():
        return links
    for link in ET.parse(path).getroot():
        extractive = abstractive = None
        for pointer in link:
            target = parse_href(pointer.get("href"))[1]
            if pointer.get("role") == "extractive":
                extractive = target
            elif pointer.get("role") == "abstractive":
                abstractive = target
        if extractive and abstractive:
            links[extractive].append(abstractive)
    return links


SPLITS = {}


def assign_splits(series_names):
    """Deterministic scenario-level split (70/15/15 by series): a series is in exactly one split."""
    ordered = sorted(series_names, key=lambda name: hashlib.sha256(name.encode()).hexdigest())
    train, validation = round(len(ordered) * 0.70), round(len(ordered) * 0.15)
    for position, name in enumerate(ordered):
        SPLITS[name] = "train" if position < train else "validation" if position < train + validation else "test"


def split_for(series):
    return SPLITS[series]


def convert(ami, output):
    types = da_types(ami)
    roles, dates = meeting_roles(ami)
    # Scenario meetings only (ES/IS/TS series of four meetings a-d); IB* meetings are not scenario series.
    meetings = sorted(name for name in (path.name.split(".")[0] for path in (ami / "abstractive").glob("*.abssumm.xml"))
                      if re.fullmatch(r"(ES|IS|TS)\d{4}[a-d]", name))
    series_meetings = defaultdict(list)
    for meeting in meetings:
        series_meetings[meeting[:-1]].append(meeting)
    complete = {series for series, items in series_meetings.items() if len(items) == 4}
    assign_splits(series_meetings)

    utterances, decisions, actions = [], [], []
    cache = {}
    for meeting in meetings:
        series = meeting[:-1]
        sentences = summary_sentences(ami, meeting)
        links = summary_links(ami, meeting)
        rows = []
        for path in sorted((ami / "dialogueActs").glob(f"{meeting}.*.dialog-act.xml")):
            agent = path.name.split(".")[1]
            for act in ET.parse(path).getroot():
                if act.tag != "dact":
                    continue
                da_type, words = "", []
                for child in act:
                    if child.tag == NITE + "pointer" and child.get("role") == "da-aspect":
                        da_type = types.get(parse_href(child.get("href"))[1], "")
                    elif child.tag == NITE + "child":
                        _, start_id, end_id = parse_href(child.get("href"))
                        words += span_words(ami, meeting, agent, start_id, end_id, cache)
                text = join_words(words)
                times = [w for w in words if w["start"] is not None]
                if not text or not times:
                    continue
                linked = links.get(act.get(ID), [])
                decision_ids = [s for s in linked if sentences.get(s, {}).get("section") == "decisions"]
                action_ids = [s for s in linked if sentences.get(s, {}).get("section") == "actions"]
                rows.append({
                    "da_id": act.get(ID), "start": round(times[0]["start"], 2),
                    "end": round(max(w["end"] or w["start"] for w in times), 2),
                    "speaker": agent, "speaker_role": roles.get((meeting, agent), ""),
                    "ami_da_type": da_type, "text": text,
                    "ami_decision_related": "yes" if decision_ids else "no",
                    "ami_decision_sentence_ids": ";".join(decision_ids),
                    "ami_action_related": "yes" if action_ids else "no",
                    "ami_action_sentence_ids": ";".join(action_ids),
                })
        rows.sort(key=lambda row: (row["start"], row["da_id"]))
        for position, row in enumerate(rows):
            utterances.append({
                "utterance_key": f"{meeting}:{position:05d}", "series": series, "meeting_id": meeting,
                "meeting_index": "abcd".index(meeting[-1]) + 1, "meeting_date": dates.get(meeting, ""),
                "split": split_for(series), "complete_series": "yes" if series in complete else "no",
                "segment_id": position, **row,
            })
        evidence = defaultdict(list)
        for position, row in enumerate(rows):
            for sentence_id in row["ami_decision_sentence_ids"].split(";") + row["ami_action_sentence_ids"].split(";"):
                if sentence_id:
                    evidence[sentence_id].append((position, row))
        for sentence_id, sentence in sentences.items():
            if sentence["section"] not in {"decisions", "actions"}:
                continue
            linked = evidence.get(sentence_id, [])
            record = {
                "series": series, "meeting_id": meeting, "meeting_index": "abcd".index(meeting[-1]) + 1,
                "split": split_for(series), "ami_sentence_id": sentence_id,
                "evidence_segment_ids": ";".join(str(p) for p, _ in linked),
                "evidence_count": len(linked),
                "first_evidence_start": linked[0][1]["start"] if linked else "",
            }
            if sentence["section"] == "decisions":
                decisions.append({
                    "decision_id": f"{meeting}.D{sum(1 for d in decisions if d['meeting_id'] == meeting) + 1:02d}",
                    **record, "decision_text": sentence["text"],
                    # Human annotation columns (DecisionTrail guideline); intentionally blank.
                    "owner": "", "deadline": "", "reason": "", "dependencies": "",
                    "linked_decision_id": "", "update_type": "", "status": "", "annotator": "", "notes": "",
                })
            else:
                match = ROLE_PATTERN.search(sentence["text"])
                role = ROLE_FROM_TEXT[match[1].lower()] if match else ""
                actions.append({
                    "action_id": f"{meeting}.A{sum(1 for a in actions if a['meeting_id'] == meeting) + 1:02d}",
                    **record, "action_text": sentence["text"],
                    "draft_owner_role": role, "draft_owner_name": ROLE_NAMES.get(role, ""),
                    "draft_source": "pattern match on AMI action sentence; confirm" if role else "",
                    "owner": "", "deadline": "", "linked_decision_id": "", "annotator": "", "notes": "",
                })

    output.mkdir(parents=True, exist_ok=True)
    write(output / "utterances.csv", utterances)
    write(output / "decisions.csv", decisions)
    write(output / "actions.csv", actions)

    labelling = output / "labelling_subset"
    labelling.mkdir(exist_ok=True)
    for series in LABELLING_SERIES:
        write(labelling / f"{series}_decisions.csv", [d for d in decisions if d["series"] == series])
        write(labelling / f"{series}_actions.csv", [a for a in actions if a["series"] == series])
        rows = [u for u in utterances if u["series"] == series]
        selected = sampled_for_labelling(rows)
        context = [
            {"label_this": "yes" if u["utterance_key"] in selected else "no",
             **{k: u[k] for k in ("utterance_key", "meeting_id", "segment_id", "start", "end", "speaker",
                                   "speaker_role", "ami_da_type", "text", "ami_decision_related",
                                   "ami_action_related")},
             "meeting_date": u["meeting_date"],
             "is_decision": "", "decision_id": "", "linked_decision_id": "", "update_type": "", "status": "",
             "annotator": "", "notes": ""}
            for u in rows
        ]
        write(labelling / f"{series}_utterances.csv", context)

    stats = statistics(utterances, decisions, actions, complete)
    (output / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


def sampled_for_labelling(rows, window=2, negative_rate=8):
    """Rows annotators must label: every AMI decision/action-linked utterance, the `window`
    utterances on each side (context and near-misses), and a fixed pseudo-random
    `negative_rate`% of the remaining utterances as ordinary non-decision examples."""
    selected = set()
    by_meeting = defaultdict(list)
    for row in rows:
        by_meeting[row["meeting_id"]].append(row)
    for items in by_meeting.values():
        for position, row in enumerate(items):
            if row["ami_decision_related"] == "yes" or row["ami_action_related"] == "yes":
                for neighbour in items[max(0, position - window):position + window + 1]:
                    selected.add(neighbour["utterance_key"])
    for row in rows:
        if row["utterance_key"] not in selected and \
                int(hashlib.sha256(row["utterance_key"].encode()).hexdigest(), 16) % 100 < negative_rate:
            selected.add(row["utterance_key"])
    return selected


def statistics(utterances, decisions, actions, complete):
    by_split = defaultdict(Counter)
    for u in utterances:
        by_split[u["split"]]["utterances"] += 1
        by_split[u["split"]]["decision_related_utterances"] += u["ami_decision_related"] == "yes"
        by_split[u["split"]]["action_related_utterances"] += u["ami_action_related"] == "yes"
    for d in decisions:
        by_split[d["split"]]["decisions"] += 1
    for a in actions:
        by_split[a["split"]]["actions"] += 1
    series_split = {}
    for u in utterances:
        series_split[u["series"]] = u["split"]
    return {
        "source": "AMI Meeting Corpus manual annotations v1.6.2 (CC BY 4.0)",
        "meetings": len({u["meeting_id"] for u in utterances}),
        "series": len(series_split), "complete_four_meeting_series": len(complete),
        "utterances": len(utterances),
        "decision_related_utterances": sum(u["ami_decision_related"] == "yes" for u in utterances),
        "action_related_utterances": sum(u["ami_action_related"] == "yes" for u in utterances),
        "decisions": len(decisions),
        "decisions_without_linked_evidence": sum(d["evidence_count"] == 0 for d in decisions),
        "actions": len(actions),
        "actions_with_draft_owner_role": sum(bool(a["draft_owner_role"]) for a in actions),
        "series_per_split": dict(Counter(series_split.values())),
        "by_split": {k: dict(v) for k, v in sorted(by_split.items())},
        "labelling_subset_series": list(LABELLING_SERIES),
        "labelling_subset_decisions": sum(d["series"] in LABELLING_SERIES for d in decisions),
        "labelling_subset_utterances": sum(u["series"] in LABELLING_SERIES for u in utterances),
    }


def write(path, rows):
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ami", type=Path, required=True, help="Extracted ami_public_manual_1.6.2 folder")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(convert(args.ami, args.output), indent=2))


if __name__ == "__main__":
    main()
