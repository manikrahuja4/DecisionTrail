# Answer key format

Every meeting has two files with the same name:

| File | Content |
|---|---|
| `P1-M2.script.txt` | The script, one spoken turn per line: `L001 \| Ayesha \| Okay, let's start.` |
| `P1-M2.answer.json` | The answer key below: what was decided, changed, assigned, and what only *sounded* like a decision. |

`P1` is the project series, `M2` the second meeting of that series. Decision and task IDs stay the
same across a series, so `P1-D3` made in meeting 1 can be `Delayed` in meeting 3.

## Fields

| Field | Meaning |
|---|---|
| `series_id`, `meeting_id`, `meeting_number` | `P1`, `P1-M2`, `2` |
| `title`, `meeting_date` | Meeting title; date as `YYYY-MM-DD` (relative deadlines are counted from it) |
| `participants` | 3 or 4 `{name, role}`; exactly one `Project Manager` |
| `decisions` | Decisions **first made** in this meeting |
| `decisions[].evidence_lines` | Script lines where the group commits to it (plus the proposal line if the agreement alone doesn't say what was decided) |
| `decisions[].owner` | A participant's name, or `none` when nobody was clearly given it |
| `decisions[].deadline`, `deadline_text` | `YYYY-MM-DD` and the words used (`next Friday`), or `null` |
| `decisions[].depends_on` | IDs of decisions this one depends on |
| `updates` | Changes to decisions from **earlier** meetings: `new_status` is one of Active, At Risk, Blocked, Delayed, Completed, Cancelled, Superseded |
| `updates[].superseded_by` | For `Superseded`: the new decision that replaces it |
| `tasks` | Work someone is asked to do: `assignee` (name or `none`), `due`, `decision_id` |
| `non_decisions` | Lines that could be mistaken for decisions, with a `type`: proposal, tentative, question, postponed, rejected, status_report, opinion, hypothetical |

## Example (meeting 2, shortened)

```json
{
  "series_id": "P1",
  "meeting_id": "P1-M2",
  "meeting_number": 2,
  "title": "Clinic app weekly sync",
  "meeting_date": "2026-03-09",
  "participants": [
    {"name": "Ayesha", "role": "Project Manager"},
    {"name": "Bilal", "role": "Backend developer"},
    {"name": "Hamza", "role": "Mobile developer"},
    {"name": "Sana", "role": "QA"}
  ],
  "decisions": [{
    "id": "P1-D7",
    "text": "Use the local SMS gateway instead of Twilio for appointment reminders.",
    "evidence_lines": ["L088", "L091"],
    "owner": "Bilal",
    "deadline": "2026-03-20",
    "deadline_text": "by the twentieth",
    "reason": "Twilio is too expensive for Pakistani numbers.",
    "depends_on": []
  }],
  "updates": [{
    "decision_id": "P1-D2",
    "new_status": "Delayed",
    "evidence_lines": ["L140"],
    "new_deadline": "2026-03-27",
    "superseded_by": null,
    "explanation": "The database migration moves a week because the DBA is on leave."
  }],
  "tasks": [{
    "id": "P1-T5",
    "title": "Get API keys from the SMS gateway",
    "assignee": "Bilal",
    "due": "2026-03-12",
    "decision_id": "P1-D7",
    "evidence_lines": ["L093"]
  }],
  "non_decisions": [
    {"lines": ["L052"], "type": "proposal", "note": "Hamza suggests Flutter web; nobody agrees."},
    {"lines": ["L075"], "type": "postponed", "note": "The colour change is left for next week."},
    {"lines": ["L102"], "type": "status_report", "note": "Login screen is done; nothing decided."}
  ]
}
```
