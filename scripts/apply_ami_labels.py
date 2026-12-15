"""Apply DecisionTrail team labels to the AMI labelling subset.

Reads the converted subset (work/datasets/decisiontrail-ami-v0.1/labelling_subset/, from
scripts/convert_ami.py) and the label specs in docs/dataset/ami-labels/specs/<series>.txt, and writes
the labelled files to docs/dataset/ami-labels/<series>_{utterances,decisions,actions}.csv.

Spec lines (fields separated by " | "; blank fields allowed):
  U <meeting> <segment> | is_decision | decision_id | linked_decision_id | update_type | status | notes
  DEC <decision_id> | owner | deadline | reason | dependencies | linked_decision_id | update_type | status | notes
  ACT <action_id> | owner | deadline | linked_decision_id | notes

Every selected utterance (label_this = yes) that has no U line is labelled is_decision = no.
Utterances outside the selection stay unlabelled. AMI columns and text are never changed.
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "work" / "datasets" / "decisiontrail-ami-v0.1" / "labelling_subset"
LABELS = ROOT / "docs" / "dataset" / "ami-labels"
ANNOTATOR = "CLAUDE"
UPDATE_TYPES = {"", "progress", "risk", "blocker", "postponement", "completion", "cancellation", "change",
                "replacement", "no_relation"}
STATUSES = {"", "Active", "At Risk", "Blocked", "Delayed", "Completed", "Cancelled", "Superseded"}


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def check(values, allowed, where):
    for value in values.split(";"):
        if value.strip() not in allowed:
            raise SystemExit(f"{where}: invalid value {value!r}")


def apply(series):
    spec = LABELS / "specs" / f"{series}.txt"
    utterances = read(SOURCE / f"{series}_utterances.csv")
    decisions = read(SOURCE / f"{series}_decisions.csv")
    actions = read(SOURCE / f"{series}_actions.csv")
    by_key = {(row["meeting_id"], row["segment_id"]): row for row in utterances}
    decision_ids = {row["decision_id"] for row in decisions}
    by_decision = {row["decision_id"]: row for row in decisions}
    by_action = {row["action_id"]: row for row in actions}
    for row in utterances:
        if row["label_this"] == "yes":
            row.update(is_decision="no", decision_id="", linked_decision_id="", update_type="", status="",
                       annotator=ANNOTATOR, notes="")
    seen = set()
    for number, raw in enumerate(spec.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        where = f"{spec.name}:{number}"
        head, *rest = [part.strip() for part in line.split("|")]
        kind, *ids = head.split()
        if kind == "U":
            key = (ids[0], ids[1])
            if key not in by_key:
                raise SystemExit(f"{where}: no utterance {key}")
            if key in seen:
                raise SystemExit(f"{where}: duplicate label for {key}")
            seen.add(key)
            is_decision, decision_id, linked, update, status, notes = (rest + [""] * 6)[:6]
            if is_decision not in ("yes", "no"):
                raise SystemExit(f"{where}: is_decision must be yes/no")
            for value in filter(None, (decision_id + ";" + linked).split(";")):
                if value not in decision_ids:
                    raise SystemExit(f"{where}: unknown decision {value}")
            if (is_decision == "yes") != bool(decision_id):
                raise SystemExit(f"{where}: is_decision=yes needs a decision_id and vice versa")
            if bool(linked) != bool(update):
                raise SystemExit(f"{where}: linked_decision_id and update_type go together")
            check(update, UPDATE_TYPES, where)
            check(status, STATUSES, where)
            by_key[key].update(is_decision=is_decision, decision_id=decision_id, linked_decision_id=linked,
                               update_type=update, status=status, annotator=ANNOTATOR, notes=notes)
        elif kind == "DEC":
            decision = ids[0]
            if decision not in by_decision:
                raise SystemExit(f"{where}: unknown decision {decision}")
            owner, deadline, reason, deps, linked, update, status, notes = (rest + [""] * 8)[:8]
            if linked and linked not in decision_ids:
                raise SystemExit(f"{where}: unknown linked decision {linked}")
            check(update, UPDATE_TYPES, where)
            check(status, STATUSES - {""}, where)
            by_decision[decision].update(owner=owner, deadline=deadline, reason=reason, dependencies=deps,
                                         linked_decision_id=linked, update_type=update, status=status,
                                         annotator=ANNOTATOR, notes=notes)
        elif kind == "ACT":
            action = ids[0]
            if action not in by_action:
                raise SystemExit(f"{where}: unknown action {action}")
            owner, deadline, linked, notes = (rest + [""] * 4)[:4]
            if linked and linked not in decision_ids:
                raise SystemExit(f"{where}: unknown linked decision {linked}")
            by_action[action].update(owner=owner, deadline=deadline, linked_decision_id=linked,
                                     annotator=ANNOTATOR, notes=notes)
        else:
            raise SystemExit(f"{where}: unknown line type {kind}")
    missing = [d["decision_id"] for d in decisions if not d.get("status")]
    if missing:
        raise SystemExit(f"{series}: decisions without labels: {missing}")
    missing = [a["action_id"] for a in actions if not a.get("annotator")]
    if missing:
        raise SystemExit(f"{series}: actions without labels: {missing}")
    write(LABELS / f"{series}_utterances.csv", utterances)
    write(LABELS / f"{series}_decisions.csv", decisions)
    write(LABELS / f"{series}_actions.csv", actions)
    selected = [row for row in utterances if row["label_this"] == "yes"]
    return {"series": series, "selected": len(selected),
            "decision_utterances": sum(row["is_decision"] == "yes" for row in selected),
            "update_utterances": sum(bool(row["linked_decision_id"]) for row in selected),
            "agree_with_ami": sum((row["is_decision"] == "yes") == (row["ami_decision_related"] == "yes")
                                  for row in selected),
            "decisions": len(decisions), "actions": len(actions),
            "final_status": {s: sum(d["status"] == s for d in decisions) for s in sorted({d["status"] for d in decisions})}}


def main():
    series = sys.argv[1:] or sorted(p.stem for p in (LABELS / "specs").glob("*.txt"))
    for name in series:
        print(apply(name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
