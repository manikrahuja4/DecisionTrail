# Prompt 2: write one meeting script and its answer key

Send this in the same chat as Prompt 1, once for each meeting (change `MEETING` to 1, 2, 3, 4).
A 20-40 minute meeting is long, so Claude writes it in parts. After each part, reply
`continue` until it writes the answer key.

Save the result as two files:
- `P1-M1.script.txt`: every script line, exactly as written (with the `L001 | Name | text` format).
- `P1-M1.answer.json`: the JSON answer key, and nothing else.

Then run the checker (see README.md) before recording.

---

```
Write the script and answer key for MEETING 1 of series P1, following the plan above.

LENGTH AND SPEAKERS
- The meeting must take 20 to 40 minutes to speak: 2,800 to 5,600 words, about 200 to 400 lines.
- Only the 3 or 4 speakers in the plan talk. Every speaker talks regularly; the Project Manager
  leads but does not dominate.

SCRIPT FORMAT (exactly this, one spoken turn per line, numbered without gaps):
L001 | Ayesha | Okay, let's start. Is everyone here?
L002 | Bilal | Hamza's joining in a minute, he's parking.
- No stage directions, no narration, no headings inside the script, no blank lines.
- A turn is one to four sentences. Long explanations are split over several turns.

MAKE IT SOUND LIKE A REAL, PROFESSIONAL MEETING
- Friendly colleagues at work. Keep small talk short: 3 to 6 lines at the start, at most 2 or 3
  lines around a break in the middle, and a brief goodbye.
- Keep small talk light and not too personal: "how was your weekend?", the weather, traffic, a
  short "welcome back". No long stories, and nothing about family matters, health, money or
  relationships. Leave for a personal reason is mentioned in one line, with its dates.
- At most one or two light jokes in the whole meeting, and no teasing or slang.
- Someone may arrive late, leave early or take a short call, in one or two lines.
- If the meeting is too short, add more project discussion (questions, details, problems,
  trade-offs), never more small talk.
- Fillers and self-corrections ("um", "I mean", "sorry, no, Thursday"), people interrupting and
  agreeing with "yeah", "okay", "makes sense".
- Decisions are reached through discussion: someone proposes, others question or push back, then
  the group agrees. The agreement is often said by a different person than the proposer.
  Sometimes the decision spans 2 or 3 lines.
- Deadlines are spoken naturally and relative to the meeting date: "next Friday", "by the 20th",
  "end of the month", "before the client demo". Some decisions have no deadline.
- Owners are sometimes clear ("Bilal, you take this"), sometimes self-assigned ("I'll do it"),
  and sometimes vague ("someone should look at it") so the owner is "none".
- In meetings 2 to 4, earlier decisions come up again as described in the plan: progress reports,
  completions, delays with new dates, blockers, risks, cancellations and replacements. Refer to
  them naturally ("the Postgres move", "the SMS thing"), not by ID.

INCLUDE MANY THINGS THAT ARE NOT DECISIONS (this matters most)
Include 10 to 16 of these, spread through the meeting, worded so they could be mistaken for
decisions:
- proposals nobody agrees to ("maybe we should switch to Flutter?" ... "let's not"),
- tentative ideas ("we could perhaps try caching"),
- questions ("are we using Twilio for this?"),
- postponed choices ("let's decide that next week"),
- rejected options ("no, Firebase is too expensive"),
- status reports ("the login screen is done"),
- opinions and complaints ("honestly the old design was better"),
- hypotheticals ("if the client agrees, we'd move to AWS").

WRITE IN PARTS
Write the script in parts of about 120 lines. End each part with: "--- PART n ends (Lnnn). Reply
continue ---". When I say "continue", carry on from the next line number. After the last script
line write "--- SCRIPT ENDS ---".

ANSWER KEY
When the script is finished, write the answer key as one JSON object in a ```json code block,
following this structure exactly. Line references must use the script line numbers. Every
decision, update, task and non-decision must point to the lines where it is actually said.

{
  "series_id": "P1",
  "meeting_id": "P1-M1",
  "meeting_number": 1,
  "title": "short meeting title",
  "meeting_date": "YYYY-MM-DD",
  "participants": [{"name": "Ayesha", "role": "Project Manager"}],
  "decisions": [{
    "id": "P1-D1",
    "text": "one sentence stating what was decided",
    "evidence_lines": ["L045", "L047"],
    "owner": "Bilal or none",
    "deadline": "YYYY-MM-DD or null",
    "deadline_text": "the words used, e.g. next Friday, or null",
    "reason": "why, if said, else null",
    "depends_on": ["P1-D…"]
  }],
  "updates": [{
    "decision_id": "P1-D…",
    "new_status": "Active | At Risk | Blocked | Delayed | Completed | Cancelled | Superseded",
    "evidence_lines": ["L120"],
    "new_deadline": "YYYY-MM-DD or null",
    "superseded_by": "P1-D… or null",
    "explanation": "one sentence"
  }],
  "tasks": [{
    "id": "P1-T1",
    "title": "what must be done",
    "assignee": "name or none",
    "due": "YYYY-MM-DD or null",
    "decision_id": "P1-D… or null",
    "evidence_lines": ["L050"]
  }],
  "task_updates": [{
    "task_id": "P1-T…",
    "new_status": "To Do | In Progress | Blocked | Completed | Cancelled",
    "evidence_lines": ["L060"]
  }],
  "non_decisions": [{
    "lines": ["L030", "L031"],
    "type": "proposal | tentative | question | postponed | rejected | status_report | opinion | hypothetical",
    "note": "why this is not a decision"
  }]
}

Rules for the key:
- "evidence_lines" of a decision are the line(s) where the group commits to it: the agreement,
  plus the proposal line if the agreement alone ("yes, let's do that") does not say what was decided.
  Recap lines that repeat a decision or task are added to its evidence_lines too.
- No line can be both a decision's evidence and a non-decision.
- New decision and task IDs continue from the last ones used in earlier meetings.
- A decision is counted only in the meeting where it is first made. Later mentions go in "updates".
  A replacement is a new decision in "decisions" plus an update with "Superseded" for the old one.
- "updates" is empty for meeting 1. Progress on an earlier decision with no status change
  ("staging is 60% done") is an update with "Active". "task_updates" records progress said
  about tasks ("the wireframes are done" -> Completed).
- Use only the statuses listed. Dates are YYYY-MM-DD and must match what was said, counted from
  the meeting date.
- Do not invent anything that is not in the script.
```
