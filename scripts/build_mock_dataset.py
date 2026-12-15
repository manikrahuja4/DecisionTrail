"""Build the DecisionTrail mock-meeting dataset from the scenario scripts.

Input: docs/dataset/mock/scripts/S<n>.txt (one file per scenario, format below).
Output (docs/dataset/mock/):
  <S>_utterances.csv  one row per utterance with labels (ANNOTATION_GUIDELINE.md columns)
  <S>_decisions.csv   one row per decision with owner, deadline, reason, tasks, dependencies,
                      creation evidence and the per-meeting status history
  <S>_tasks.csv       one row per task
  transcripts/<S>-M<k>.txt   "[hh:mm:ss] Speaker: text" transcript, importable in DecisionTrail
  stats.json          counts, checked against the coverage matrix in MOCK_SCENARIOS.md

Script format:
  # comment
  @scenario S1 | Clinic appointment app | train
  @persona Sara | project manager
  @decision S1-D01 | text | owner=Ahmed | deadline=2026-02-20 | reason=... | deps=DBA access; S1-D02
  @task S1-T01 | title | assignee=Ahmed | decision=S1-D01
  == S1-M1 2026-02-02
  Sara: utterance text  [D S1-D01]                      decision statement (creation/acceptance)
  Bilal: utterance text [U S1-D01 risk]                 update to an earlier decision
  Sara: text [U S1-D01 postponement deadline=2026-03-20]
  Sara: text [U S1-D02 change owner=Ahmed]
  Sara: text [U S1-D06 replacement new=S1-D07] [D S1-D07]
  Sara: text [U S2-D01 progress resolved]               problem resolved: back to Active (T3/T6/T8)
  Ahmed: text [T S1-T01 completed]                      task status report (task, not decision)
  Sara: text [N tentative]                              note only

Statuses follow the proposal's transitions T1-T15; any other transition fails the build.
Timestamps are script timing estimates (about 2.6 words per second) until the meetings are
recorded; after recording, replace them with the corrected transcript times.
"""
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "docs" / "dataset" / "mock"
ANNOTATOR = "CLAUDE"

OPEN = {"Active", "At Risk", "Blocked", "Delayed"}
ALLOWED = {  # (from, to) pairs permitted automatically, proposal Table 7
    ("New", "Active"), ("Active", "At Risk"), ("At Risk", "Active"), ("At Risk", "Blocked"),
    ("Active", "Blocked"), ("Blocked", "Active"), ("Active", "Delayed"), ("Delayed", "Active"),
    ("Blocked", "Delayed"), ("At Risk", "Delayed"), ("Active", "Completed"), ("Delayed", "Completed"),
}
TRANSITION_ID = {
    ("New", "Active"): "T1", ("Active", "At Risk"): "T2", ("At Risk", "Active"): "T3", ("At Risk", "Blocked"): "T4",
    ("Active", "Blocked"): "T5", ("Blocked", "Active"): "T6", ("Active", "Delayed"): "T7", ("Delayed", "Active"): "T8",
    ("Blocked", "Delayed"): "T9", ("At Risk", "Delayed"): "T10", ("Active", "Completed"): "T11",
    ("Delayed", "Completed"): "T12",
}
UPDATE_TYPES = {"progress", "risk", "blocker", "postponement", "completion", "cancellation", "change",
                "replacement", "no_relation"}
TAG = re.compile(r"\[([DUTN]) ([^\]]*)\]")


def fields(parts):
    out = {}
    for part in parts:
        if "=" in part:
            key, value = part.split("=", 1)
            out[key.strip()] = value.strip().replace("_", " ")
    return out


def next_status(current, update, resolved):
    if update in ("change", "no_relation"):
        return current, "T13" if update == "change" else ""
    if update == "progress":
        if resolved:
            target = "Active"
        else:
            return current, ""
    else:
        target = {"risk": "At Risk", "blocker": "Blocked", "postponement": "Delayed", "completion": "Completed",
                  "cancellation": "Cancelled", "replacement": "Superseded"}[update]
    if current not in OPEN:
        raise ValueError(f"update {update} on final decision ({current})")
    if target == "Cancelled":
        return target, "T14"
    if target == "Superseded":
        return target, "T15"
    if target == current:
        return current, ""
    if (current, target) not in ALLOWED:
        raise ValueError(f"transition {current} -> {target} is not in T1-T15")
    return target, TRANSITION_ID[(current, target)]


def timestamp(seconds):
    millis = int(round(seconds * 1000))
    whole, millis = divmod(millis, 1000)
    return f"{whole // 3600:02d}:{whole % 3600 // 60:02d}:{whole % 60:02d}.{millis:03d}"


def build(path):
    scenario = title = split = None
    personas, decisions, tasks, meetings = {}, {}, {}, []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("@scenario"):
                scenario, title, split = [p.strip() for p in line[len("@scenario"):].split("|")]
            elif line.startswith("@persona"):
                name, role = [p.strip() for p in line[len("@persona"):].split("|")]
                personas[name] = role
            elif line.startswith("@decision"):
                parts = [p.strip() for p in line[len("@decision"):].split("|")]
                decisions[parts[0]] = {"decision_id": parts[0], "decision_text": parts[1], **fields(parts[2:])}
            elif line.startswith("@task"):
                parts = [p.strip() for p in line[len("@task"):].split("|")]
                tasks[parts[0]] = {"task_id": parts[0], "title": parts[1], **fields(parts[2:])}
            elif line.startswith("=="):
                meeting_id, date = line[2:].split()
                meetings.append({"meeting_id": meeting_id, "date": date, "lines": []})
            else:
                speaker, rest = line.split(":", 1)
                speaker = speaker.strip()
                if speaker not in personas:
                    raise ValueError(f"unknown speaker {speaker}")
                text = TAG.sub("", rest).strip()
                text = re.sub(r"\s{2,}", " ", text)
                meetings[-1]["lines"].append({"speaker": speaker, "text": text, "tags": TAG.findall(rest)})
        except Exception as exc:
            raise SystemExit(f"{path.name}:{number}: {exc}: {raw}")

    status = {}
    created_in, history = {}, {d: [] for d in decisions}
    owner = {d: decisions[d].get("owner", "") for d in decisions}
    deadline = {d: decisions[d].get("deadline", "") for d in decisions}
    owner_history = {d: [] for d in decisions}
    deadline_history = {d: [] for d in decisions}
    evidence = {d: [] for d in decisions}
    task_status = {t: "To Do" for t in tasks}
    task_evidence = {t: [] for t in tasks}
    counts = {key: 0 for key in ("decisions", "risk", "blocker", "postponement", "completion", "cancellation",
                                 "replacement", "change", "resolved", "unassigned", "decision_dependency",
                                 "task_completed_decision_open", "utterances", "decision_utterances",
                                 "update_utterances")}
    rows, transcripts = [], {}
    for meeting in meetings:
        clock, lines_out = 4.0, []
        index = meeting["meeting_id"].split("-M")[1]
        for segment, line in enumerate(meeting["lines"]):
            words = len(line["text"].split())
            start, end = clock, clock + max(0.8, words / 2.6)
            clock = end + 0.4
            key = f"{meeting['meeting_id']}:{segment:04d}"
            row = {"utterance_key": key, "scenario": scenario, "split": split, "meeting_id": meeting["meeting_id"],
                   "meeting_date": meeting["date"], "segment_id": segment, "start": round(start, 2),
                   "end": round(end, 2), "speaker": line["speaker"], "speaker_role": personas[line["speaker"]],
                   "text": line["text"], "is_decision": "no", "decision_id": "", "linked_decision_id": "",
                   "update_type": "", "status": "", "transition": "", "annotator": ANNOTATOR, "notes": ""}
            ids, links, updates, statuses, transitions, notes = [], [], [], [], [], []
            for kind, body in line["tags"]:
                parts = body.split()
                if kind == "D":
                    decision = parts[0]
                    if decision not in decisions:
                        raise SystemExit(f"{key}: unknown decision {decision}")
                    if decision not in status:
                        status[decision] = "Active"
                        created_in[decision] = meeting["meeting_id"]
                        history[decision].append(f"M{index} Active (T1)")
                        counts["decisions"] += 1
                    ids.append(decision)
                    evidence[decision].append(key)
                    statuses.append(status[decision])
                elif kind == "U":
                    decision, update = parts[0], parts[1]
                    extra = fields(parts[2:])
                    if update not in UPDATE_TYPES or decision not in status:
                        raise SystemExit(f"{key}: bad update {body}")
                    try:
                        new, transition = next_status(status[decision], update, "resolved" in parts)
                    except ValueError as exc:
                        raise SystemExit(f"{key}: {decision}: {exc}")
                    if update == "change":
                        if "owner" in extra:
                            owner_history[decision].append(f"M{index} {owner[decision]} -> {extra['owner']}")
                            owner[decision] = extra["owner"]
                        if "deadline" in extra:
                            deadline_history[decision].append(f"M{index} {deadline[decision]} -> {extra['deadline']}")
                            deadline[decision] = extra["deadline"]
                        if "scope" in extra:
                            notes.append(f"scope change: {extra['scope']}")
                    if update == "postponement" and "deadline" in extra:
                        deadline_history[decision].append(f"M{index} {deadline[decision]} -> {extra['deadline']}")
                        deadline[decision] = extra["deadline"]
                    if update == "replacement":
                        decisions[extra["new"]]["replaces"] = decision
                        decisions[decision]["superseded_by"] = extra["new"]
                    if new != status[decision] or update == "change":
                        history[decision].append(f"M{index} {new} ({transition}, {update})")
                    counts[update if update in counts else "decisions"] += 0
                    if update in counts:
                        counts[update] += 1
                    if "resolved" in parts:
                        counts["resolved"] += 1
                    status[decision] = new
                    links.append(decision)
                    updates.append(update)
                    statuses.append(new)
                    transitions.append(transition)
                elif kind == "T":
                    task, value = parts[0], parts[1]
                    if task not in tasks:
                        raise SystemExit(f"{key}: unknown task {task}")
                    task_status[task] = {"completed": "Completed", "progress": "In Progress",
                                         "blocked": "Blocked"}.get(value, value)
                    task_evidence[task].append(key)
                    parent = tasks[task].get("decision", "")
                    if value == "completed" and parent and status.get(parent) in OPEN:
                        counts["task_completed_decision_open"] += 1
                    notes.append(f"task {task} {value}")
                elif kind == "N":
                    notes.append(body)
            if ids:
                row["is_decision"] = "yes"
                row["decision_id"] = ";".join(ids)
                counts["decision_utterances"] += 1
            if links:
                row["linked_decision_id"] = ";".join(links)
                row["update_type"] = ";".join(updates)
                row["transition"] = ";".join(t for t in transitions if t)
                counts["update_utterances"] += 1
            if statuses:
                row["status"] = ";".join(statuses)
            row["notes"] = "; ".join(notes)
            rows.append(row)
            counts["utterances"] += 1
            lines_out.append(f"[{timestamp(start)}] {line['speaker']}: {line['text']}")
        transcripts[meeting["meeting_id"]] = lines_out
        for decision in decisions:
            if decision in status and not history[decision][-1].startswith(f"M{index} "):
                pass

    missing = [d for d in decisions if d not in status]
    if missing:
        raise SystemExit(f"{scenario}: decisions never created: {missing}")
    for task, value in tasks.items():
        if value.get("decision") and value["decision"] not in decisions:
            raise SystemExit(f"{task}: unknown parent decision")
    decision_rows = []
    for decision, value in decisions.items():
        deps = value.get("deps", "")
        if any(part.strip() in decisions for part in deps.split(";")):
            counts["decision_dependency"] += 1
        if value.get("owner") == "Unassigned":
            counts["unassigned"] += 1
        decision_rows.append({
            "decision_id": decision, "scenario": scenario, "split": split, "meeting_id": created_in[decision],
            "evidence_utterance_keys": ";".join(evidence[decision]), "decision_text": value["decision_text"],
            "owner": owner[decision], "initial_owner": value.get("owner", ""), "deadline": deadline[decision],
            "initial_deadline": value.get("deadline", ""), "reason": value.get("reason", ""),
            "tasks": "; ".join(t for t, tv in tasks.items() if tv.get("decision") == decision),
            "dependencies": deps, "replaces": value.get("replaces", ""),
            "superseded_by": value.get("superseded_by", ""), "final_status": status[decision],
            "status_history": "; ".join(history[decision]), "owner_history": "; ".join(owner_history[decision]),
            "deadline_history": "; ".join(deadline_history[decision]), "annotator": ANNOTATOR, "notes": value.get("notes", ""),
        })
    task_rows = [{"task_id": t, "scenario": scenario, "title": v["title"], "assignee": v.get("assignee", ""),
                  "decision_id": v.get("decision", ""), "final_status": task_status[t],
                  "evidence_utterance_keys": ";".join(task_evidence[t]), "source": "Meeting Extracted",
                  "annotator": ANNOTATOR} for t, v in tasks.items()]
    return scenario, split, rows, decision_rows, task_rows, transcripts, counts, status


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    scripts = sorted((MOCK / "scripts").glob("S*.txt"), key=lambda p: int(p.stem[1:]))
    if not scripts:
        raise SystemExit("No scenario scripts found.")
    (MOCK / "transcripts").mkdir(exist_ok=True)
    stats = {"scenarios": {}, "totals": {}}
    for script in scripts:
        scenario, split, rows, decision_rows, task_rows, transcripts, counts, status = build(script)
        write_csv(MOCK / f"{scenario}_utterances.csv", rows)
        write_csv(MOCK / f"{scenario}_decisions.csv", decision_rows)
        if task_rows:
            write_csv(MOCK / f"{scenario}_tasks.csv", task_rows)
        for meeting_id, lines in transcripts.items():
            (MOCK / "transcripts" / f"{meeting_id}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        counts["meetings"] = len(transcripts)
        counts["final_status"] = {s: list(status.values()).count(s) for s in sorted(set(status.values()))}
        stats["scenarios"][scenario] = {"split": split, **counts}
        for key, value in counts.items():
            if isinstance(value, int):
                stats["totals"][key] = stats["totals"].get(key, 0) + value
    (MOCK / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    totals = stats["totals"]
    print(json.dumps(totals, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
