# Prompt 1: plan a project series

Use this once per project, in a new Claude chat. It plans 4 meetings of one software team, so
decisions can be made in one meeting and updated, delayed, blocked or completed in later ones.
Keep the same chat open for Prompt 2.

Change the three values in the first lines before you send it. Use a different project, team
and speakers for every series.

---

```
I am building a labelled dataset of software-team meetings to train and test a decision-extraction
system. You will write realistic meeting scripts that my friends will act out and record. First,
plan one project series. Do not write any script yet.

SERIES ID: P1
PROJECT: <for example: a clinic appointment app for three private clinics in Lahore>
SPEAKERS: <3 or 4 first names, for example: Ayesha, Bilal, Hamza, Sana>

Rules for the plan:
- 4 meetings, held one week apart. Give each a date (YYYY-MM-DD) starting on a Monday in 2026.
- The team has 3 or 4 people (the speakers above). Give each a role (Project Manager, backend
  developer, mobile developer, QA, designer, client liaison...). Exactly one is the Project Manager.
- Plan 18 to 26 decisions across the 4 meetings, 4 to 8 per meeting. Give each a stable ID
  (P1-D1, P1-D2, ...), the meeting where it is made, an owner (one of the speakers, or "none" for
  2 or 3 of them), and a deadline where one is natural (about two thirds of them).
- Plan how earlier decisions change in later meetings. Across meetings 2 to 4 include at least:
  2 Completed, 2 Delayed (new deadline), 1 Blocked, 1 At Risk, 1 Cancelled, 1 Superseded
  (replaced by a new decision), and 2 decisions that depend on another decision.
- Plan 10 to 16 tasks (P1-T1, ...): work someone is asked to do, with an assignee and usually a
  due date. Most tasks belong to a decision.
- Keep it realistic for a small Pakistani or international software team: budgets, clients,
  hosting, testing, deadlines slipping, people on leave, vendor problems.

Output the plan as a table per meeting: decisions made, updates to earlier decisions, tasks.
Then stop and wait. I will ask for each meeting script separately.
```
