"""Check scripted-meeting files from the recording kit before they are recorded.

Usage:
    python scripts/check_recording_kit.py <folder>

The folder holds pairs of files per meeting: P1-M1.script.txt and P1-M1.answer.json
(see recording-kit/2-meeting-prompt.md). Errors must be fixed (ask Claude to correct them);
warnings are worth a look. Exit code 1 when any error is found.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

LINE = re.compile(r"^L(\d{3,4})\s*\|\s*([^|]+?)\s*\|\s*(\S.*)$")
STATUSES = {"Active", "At Risk", "Blocked", "Delayed", "Completed", "Cancelled", "Superseded"}
TASK_STATUSES = {"To Do", "In Progress", "Blocked", "Completed", "Cancelled"}
NON_DECISION_TYPES = {"proposal", "tentative", "question", "postponed", "rejected", "status_report",
                      "opinion", "hypothetical"}
WORDS_PER_MINUTE = 140          # conversational speaking rate
MIN_MINUTES, MAX_MINUTES = 20, 40


def read_script(path):
    lines, problems = {}, []
    expected = 1
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not raw.strip() or raw.startswith("---"):
            continue
        match = LINE.match(raw.strip())
        if not match:
            problems.append(f"script line {number} is not 'L001 | Name | text': {raw[:60]!r}")
            continue
        index = int(match.group(1))
        if index != expected:
            problems.append(f"line numbers jump from L{expected - 1:03d} to L{index:03d}")
        expected = index + 1
        lines[f"L{index:03d}"] = (match.group(2), match.group(3))
    return lines, problems


def is_date(value):
    if value is None:
        return True
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def check_meeting(script_path, key_path, known_decisions, known_tasks=frozenset()):
    errors, warnings = [], []
    lines, problems = read_script(script_path)
    errors += problems
    try:
        key = json.loads(key_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        return [f"answer key is not valid JSON: {exc}"], [], {}

    for field in ("series_id", "meeting_id", "meeting_number", "meeting_date", "participants",
                  "decisions", "updates", "tasks", "non_decisions"):
        if field not in key:
            errors.append(f"answer key has no '{field}'")
    if errors:
        return errors, warnings, {}

    names = {item.get("name") for item in key["participants"]}
    speakers = {speaker for speaker, _ in lines.values()}
    if not 3 <= len(names) <= 4:
        errors.append(f"{len(names)} participants; meetings need 3 or 4 speakers")
    if speakers - names:
        errors.append(f"speakers in the script but not in participants: {sorted(speakers - names)}")
    if names - speakers:
        warnings.append(f"participants who never speak: {sorted(names - speakers)}")
    if sum(1 for item in key["participants"] if item.get("role") == "Project Manager") != 1:
        warnings.append("there should be exactly one Project Manager")
    if not is_date(key["meeting_date"]):
        errors.append(f"meeting_date {key['meeting_date']!r} is not YYYY-MM-DD")

    words = sum(len(text.split()) for _, text in lines.values())
    minutes = words / WORDS_PER_MINUTE
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        errors.append(f"{words} words is about {minutes:.0f} minutes; it must be {MIN_MINUTES}-{MAX_MINUTES} "
                      f"minutes ({MIN_MINUTES * WORDS_PER_MINUTE}-{MAX_MINUTES * WORDS_PER_MINUTE} words)")
    for speaker in sorted(speakers):
        share = sum(1 for name, _ in lines.values() if name == speaker) / max(len(lines), 1)
        if share < 0.12:
            warnings.append(f"{speaker} speaks only {share:.0%} of the lines")

    def check_lines(owner, refs):
        if not refs:
            errors.append(f"{owner} has no evidence lines")
        for ref in refs or []:
            if ref not in lines:
                errors.append(f"{owner} points to {ref}, which is not in the script")

    def check_person(owner, value):
        if value not in names and value != "none":
            errors.append(f"{owner}: {value!r} is not a participant or 'none'")

    prefix = f"{key['series_id']}-"
    ids = set()
    for item in key["decisions"]:
        label = f"decision {item.get('id')}"
        if not str(item.get("id", "")).startswith(prefix + "D"):
            errors.append(f"{label} must be numbered {prefix}D…")
        if item.get("id") in known_decisions or item.get("id") in ids:
            errors.append(f"{label} is used twice in this series")
        ids.add(item.get("id"))
        if not (item.get("text") or "").strip():
            errors.append(f"{label} has no text")
        check_lines(label, item.get("evidence_lines"))
        check_person(label, item.get("owner"))
        if not is_date(item.get("deadline")):
            errors.append(f"{label} deadline {item.get('deadline')!r} is not YYYY-MM-DD or null")
    for item in key["decisions"]:
        for parent in item.get("depends_on") or []:
            if parent not in ids and parent not in known_decisions:
                errors.append(f"decision {item.get('id')} depends on unknown {parent}")

    for item in key["updates"]:
        label = f"update of {item.get('decision_id')}"
        if item.get("decision_id") not in known_decisions:
            errors.append(f"{label}: that decision was not made in an earlier meeting of this series")
        if item.get("new_status") not in STATUSES:
            errors.append(f"{label}: status {item.get('new_status')!r} is not one of {sorted(STATUSES)}")
        if item.get("new_status") == "Superseded" and item.get("superseded_by") not in ids | set(known_decisions):
            errors.append(f"{label}: Superseded needs superseded_by pointing to a decision")
        if not is_date(item.get("new_deadline")):
            errors.append(f"{label}: new_deadline is not YYYY-MM-DD or null")
        check_lines(label, item.get("evidence_lines"))

    for item in key["tasks"]:
        label = f"task {item.get('id')}"
        check_lines(label, item.get("evidence_lines"))
        check_person(label, item.get("assignee"))
        if not is_date(item.get("due")):
            errors.append(f"{label}: due is not YYYY-MM-DD or null")
        if item.get("decision_id") and item["decision_id"] not in ids and item["decision_id"] not in known_decisions:
            errors.append(f"{label} belongs to unknown decision {item['decision_id']}")

    task_ids = {item.get("id") for item in key["tasks"]}
    for item in key.get("task_updates") or []:
        label = f"task update of {item.get('task_id')}"
        if item.get("task_id") not in task_ids and item.get("task_id") not in known_tasks:
            errors.append(f"{label}: that task is not in this or an earlier meeting of this series")
        if item.get("new_status") not in TASK_STATUSES:
            errors.append(f"{label}: status {item.get('new_status')!r} is not one of {sorted(TASK_STATUSES)}")
        check_lines(label, item.get("evidence_lines"))

    for number, item in enumerate(key["non_decisions"], 1):
        label = f"non-decision {number}"
        check_lines(label, item.get("lines"))
        if item.get("type") not in NON_DECISION_TYPES:
            errors.append(f"{label}: type {item.get('type')!r} is not one of {sorted(NON_DECISION_TYPES)}")

    decision_lines = {ref for item in key["decisions"] for ref in item.get("evidence_lines") or []}
    overlap = decision_lines & {ref for item in key["non_decisions"] for ref in item.get("lines") or []}
    if overlap:
        errors.append(f"lines marked both as a decision and as a non-decision: {sorted(overlap)}")

    counts = (len(key["decisions"]), len(key["updates"]), len(key["tasks"]), len(key["non_decisions"]))
    if not 4 <= counts[0] <= 8:
        warnings.append(f"{counts[0]} decisions; aim for 4-8")
    if counts[3] < 10:
        warnings.append(f"only {counts[3]} non-decisions; aim for 10-16")
    if key["meeting_number"] == 1 and counts[1]:
        errors.append("meeting 1 cannot update earlier decisions")
    if key["meeting_number"] > 1 and not counts[1]:
        warnings.append("no updates to earlier decisions in a follow-up meeting")

    summary = {"meeting": key["meeting_id"], "minutes": round(minutes), "lines": len(lines),
               "speakers": len(speakers), "decisions": counts[0], "updates": counts[1],
               "tasks": counts[2], "non_decisions": counts[3]}
    return errors, warnings, {item.get("id"): key["meeting_id"] for item in key["decisions"]} | {
        "_summary": summary, "_tasks": [item.get("id") for item in key["tasks"]]}


def main(folder):
    folder = Path(folder)
    keys = sorted(folder.glob("*.answer.json"),
                  key=lambda path: (path.name.split("-M")[0], int(re.search(r"-M(\d+)", path.name).group(1))
                                    if re.search(r"-M(\d+)", path.name) else 0))
    if not keys:
        print(f"No *.answer.json files in {folder}")
        return 1
    failed = False
    decisions_by_series, tasks_by_series = {}, {}
    for key_path in keys:
        script_path = key_path.with_name(key_path.name.replace(".answer.json", ".script.txt"))
        series = key_path.name.split("-M")[0]
        known = decisions_by_series.setdefault(series, {})
        tasks = tasks_by_series.setdefault(series, set())
        print(f"\n== {key_path.name.replace('.answer.json', '')}")
        if not script_path.exists():
            print(f"  ERROR  missing {script_path.name}")
            failed = True
            continue
        errors, warnings, found = check_meeting(script_path, key_path, known, tasks)
        summary = found.pop("_summary", None)
        tasks.update(found.pop("_tasks", []))
        known.update(found)
        if summary:
            print("  " + ", ".join(f"{name} {value}" for name, value in summary.items() if name != "meeting"))
        for message in errors:
            print(f"  ERROR  {message}")
        for message in warnings:
            print(f"  warn   {message}")
        if not errors:
            print("  OK" + (" (with warnings)" if warnings else ""))
        failed |= bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
