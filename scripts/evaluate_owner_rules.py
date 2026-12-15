"""Score rule-based owner identification against the gold owners (Gantt row 10).

Owner identification is evaluated on the gold decisions, so detection errors do
not hide owner errors: for every evidence-backed decision the rules see its
evidence utterances plus the next three turns, and predict a name or
Unassigned. Results are reported per dataset and split, and by gold-owner type
(named vs Unassigned).

Usage: python scripts/evaluate_owner_rules.py [--out outputs/owner_rules.json]
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.app.owners import owner_for  # noqa: E402
from run_extraction_baseline import ROLE_NAMES, load_ami, load_mock  # noqa: E402

AMI_ALIASES = {
    "project manager": "Project Manager", "industrial designer": "Industrial Designer",
    "user interface designer": "User Interface Designer", "interface designer": "User Interface Designer",
    "marketing expert": "Marketing Expert", "marketing": "Marketing Expert",
}


def norm(value):
    value = (value or "").strip()
    return None if value.lower() in ("", "unassigned") else value


def evaluate():
    meetings = {**load_ami(), **load_mock()}
    totals = defaultdict(lambda: defaultdict(int))
    examples = []
    for meeting_id, meeting in meetings.items():
        segments = sorted(meeting["segments"], key=lambda item: item["id"])
        position = {item["id"]: index for index, item in enumerate(segments)}
        utter = [{"speaker": item["speaker_name"], "text": item["text"]} for item in segments]
        people = sorted({item["speaker"] for item in utter})
        aliases = AMI_ALIASES if meeting["dataset"] == "ami" else {}
        for decision in meeting["decisions"]:
            indexes = sorted(position[sid] for sid in decision["segments"] if sid in position)
            evidence = [utter[i] for i in indexes]
            following = utter[indexes[-1] + 1: indexes[-1] + 4]
            predicted = owner_for(evidence, following, people, aliases)
            gold = norm(decision["owner"])
            kind = "named" if gold else "unassigned"
            correct = predicted == gold
            for key in (meeting["dataset"], f"{meeting['dataset']}/{meeting['split']}",
                        f"{meeting['dataset']}/{kind}"):
                totals[key]["total"] += 1
                totals[key]["correct"] += correct
            examples.append({"meeting": meeting_id, "decision": decision["id"], "gold": gold,
                             "predicted": predicted, "correct": correct})
    report = {key: {"accuracy": round(value["correct"] / value["total"], 3), **value}
              for key, value in sorted(totals.items())}
    return report, examples


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "owner_rules.json")
    args = parser.parse_args()
    report, examples = evaluate()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"report": report, "examples": examples}, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
