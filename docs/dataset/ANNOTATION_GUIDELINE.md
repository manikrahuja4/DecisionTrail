# DecisionTrail Annotation Guideline

Version 1.0, 11 December 2026. Authors: DecisionTrail project team (Hooria Ali, Kamran Khan Rahuja).
Status: **released**. This version was used to label the AMI subset and the 30 mock meetings
(`docs/dataset/ami-labels/`, `docs/dataset/mock/`). Changes after review are recorded in the change log.

This guideline defines how meetings are labelled for DecisionTrail. The labels are the ground truth for
training (QLoRA fine-tuning), the prompted baseline and the evaluation in the proposal (Sections 8, 10 and 12).
It follows the proposal's decision record (Table 5), owner rules (Table 4), status definitions (Table 6) and
transition rules (Table 7). Where this document and the proposal differ, the proposal wins and this document
must be corrected.

---

## 1. Data, units and files

| Source | Unit labelled | File |
|---|---|---|
| AMI Meeting Corpus (public, CC BY 4.0) | AMI dialogue act (one speaker turn segment) | `labelling_subset/<series>_utterances.csv`, `_decisions.csv`, `_actions.csv` |
| DecisionTrail mock meetings | Scripted utterance (one speaker turn); after recording, the corrected transcript segment | `mock/<scenario>_utterances.csv`, `_decisions.csv`, `_tasks.csv` (built by `scripts/build_mock_dataset.py`) |
| New DecisionTrail meetings | Transcript segment (Whisper segment after manual correction) | export from `scripts/export_annotation_template.py` |

**Utterance window.** The labelled unit is one utterance (segment) shown with the **two preceding utterances
as context**. Labels always belong to the target utterance, never to the context lines. The proposal's target
of 1,500 labelled windows counts target utterances.

**Meeting order.** Meetings in a scenario are labelled in order (a, b, c, d / M1–M5). Never look at a later
meeting while labelling an earlier one: the labels must reflect what was known at that time.

**Speaker names.** In AMI, refer to people by role (`PM`, `ID`, `UI`, `ME`). In mock meetings, use the persona
names from the scenario sheet.

---

## 2. What is a decision?

A **decision** is a commitment the group accepts about what will (or will not) be done, by whom, or how. It
must be **agreed** (explicitly or by clear absence of objection followed by moving on) and **actionable or
binding** for the project.

| Label as decision (`is_decision = yes`) | Do **not** label as decision (`no`) |
|---|---|
| "OK, so we'll go with the rubber case." (agreement closing a discussion) | "Maybe we could use rubber?" (proposal still open) |
| "We will move to PostgreSQL by 30 March." | "PostgreSQL is faster than Oracle." (opinion / information) |
| "Let's drop the voice recognition feature." (decision to cancel) | "What do you think about voice recognition?" (question) |
| "The price stays at 25 euro." when confirming a constraint the team adopts | "The brief says 25 euro." when only reporting, unless the team adopts it |
| "Ahmed, can you lead it?" → "Yes, I'll handle it." (both turns: see 2.2) | "I finished the mock-up." (progress report, not a new decision; see Section 6) |

### 2.1 Decision-related utterances
Mark **every** utterance that states, proposes-and-is-accepted, or confirms the decision as decision-related, and
give them the same `decision_id`. Typically this is the proposal that gets accepted plus the acceptance
("Yeah, let's do that"). Do not mark the earlier alternatives that were rejected.

### 2.2 Accepted requests
"Can you lead the migration?" followed by "Sure" is a decision with an owner. Label both turns with the same
`decision_id`; the owner is the person who accepted (Section 3).

### 2.3 Hard cases
- **Tentative agreement** ("I guess that works… for now") → `yes`, add `notes: tentative`.
- **Decision deferred** ("Let's decide next meeting") → `no`; it is not a commitment yet.
- **Restating an earlier decision** in a later meeting without changing it → `no` for a new decision; label it as
  an update with `update_type = no_relation` only if it gives no new information, or `progress` if it reports progress.
- **Two decisions in one utterance** → give the utterance both IDs separated by `;`.
- **Jokes, hypotheticals, role-play asides** → `no`.

### 2.4 AMI pre-labels
In AMI files, `ami_decision_related = yes` means the AMI annotators linked the utterance to a sentence in
the meeting's human-written decision summary. **Treat it as a strong hint, not as your answer.** Fill
`is_decision` yourself. Disagreeing with AMI is allowed and useful; write the reason in `notes`.

---

## 3. Owner

Use the proposal's owner rules (Table 4):

| Case | Example | Owner |
|---|---|---|
| First-person commitment | "I'll handle it." / "Leave it with me." | The speaker |
| Request followed by acceptance | "Ahmed, can you lead it?" — "Sure." | The person who accepts within the next few turns |
| Named in third person | "Hamza will do the testing." | The named person |
| Collective or vague | "We'll sort it out." / "Someone should check." | `Unassigned` |
| Later reassignment | "Hamza will take over from Ahmed." | New owner; label as `update_type = change` (T13) |

- Owner is the person **responsible**, not whoever spoke most. Attendance does not imply ownership.
- If the owner is only inferable from long-range context, write the owner and add `notes: inferred`.
- AMI: write roles (`PM`, `ID`, `UI`, `ME`). In AMI action files, `draft_owner_role` is a pattern match on the
  summary sentence; confirm or correct it in `owner`. Never copy the draft without reading the evidence.

## 4. Deadline

- Write deadlines as ISO dates `YYYY-MM-DD`, resolved against the meeting date (`meeting_date` column; AMI uses `DD-MM-YY` or
  `DD-MM-YYYY`). "This Friday" in a meeting on Tuesday 8 Dec 2026 → `2026-12-11`. Check a calendar; do not guess. If a
  phrase is ambiguous ("next Friday" could mean the 11th or the 18th), write the phrase in quotes and add `notes: ambiguous`.
- Relative, unresolvable deadlines ("by the next meeting", "before launch") → write the phrase in quotes,
  for example `"next meeting"`. AMI meetings are usually one session apart; do not invent dates for them.
- No deadline stated → leave blank. Do not infer a deadline from a typical project schedule.

## 5. Reason, tasks and dependencies

- **Reason**: why the decision was taken, only if stated ("…because the client wants it cheaper"). Paraphrase
  briefly. Blank if not stated.
- **Task**: a concrete piece of work needed to carry out a decision ("Sara will draw the circuit diagram").
  Tasks can exist without a decision. In the decisions file, list tasks briefly in `tasks` (or in AMI, in the
  actions file with `linked_decision_id`).
- **Dependency**: a person, system, approval or other decision that this decision needs ("depends on the DBA",
  "after the migration"). For a decision-to-decision dependency write the other `decision_id`.

---

## 6. Cross-meeting updates

From the second meeting of a series onward, check whether an utterance **refers to an earlier decision**. If it
does, fill `linked_decision_id` with that decision's ID and choose **one** `update_type`:

| update_type | Meaning | Example |
|---|---|---|
| `progress` | Work is going normally | "I've started the schema conversion." |
| `risk` | Possible problem, work not stopped | "The DBA might not be available next week." |
| `blocker` | Something prevents work | "The DBA is on leave, so we can't start." |
| `postponement` | Later date or explicit delay | "Let's push the migration to 30 April." |
| `completion` | Explicitly finished | "The migration is done." |
| `cancellation` | Dropped, nothing replaces it | "We're dropping the legacy adapter." |
| `change` | Owner, scope or deadline edited without postponement | "Hamza will take over from Ahmed." |
| `replacement` | A different decision replaces it | "Instead of PostgreSQL we'll use MySQL." |
| `no_relation` | Mentions the topic, no new information | "Remember we chose PostgreSQL." |

- **Problem resolved**: a statement that a risk or blocker is gone ("approval came in yesterday", "the tablets
  arrived") is `progress`, and the status returns to Active (T3 from At Risk, T6 from Blocked, T8 from Delayed).
  Ordinary progress on an Active decision leaves the status unchanged.
- **Pronouns** ("it", "that thing") are resolved from the preceding utterances, like coreference.
- **Several updates in one meeting**: label each; the latest in time decides the status (proposal, Conflicts rule).
- **Silence is never completion.** If a decision is not discussed, it keeps its status.
- **Task completion is not decision completion.** "The circuit diagram is finished" completes a task; the decision
  is `Completed` only if someone says the decision itself is done.
- A **replacement** creates a new decision record (new `decision_id`) and the old decision becomes `Superseded`.

## 7. Status

After each meeting, record the status of every decision discussed in it (`status` column), using Table 6:

| Status | Assign when |
|---|---|
| Active | Decision taken; no problem reported |
| At Risk | A possible problem is mentioned but work has not stopped |
| Blocked | A dependency prevents work from continuing |
| Delayed | A postponement or a later date is stated in the meeting |
| Completed | Explicitly stated finished (final) |
| Cancelled | Dropped with nothing replacing it (final) |
| Superseded | Replaced by a new decision (final) |

- In the **utterances** file, `status` is the status of each listed decision *after* that utterance, in the same
  order as `decision_id` followed by `linked_decision_id` (values separated by `;`).
- In the **decisions** file, `status` (AMI) or `final_status` (mock) is the status at the end of the series or
  scenario; the mock files also keep the per-meeting `status_history` with transition IDs.
- Only **direct** evidence in the transcript is labelled. Do **not** label derived (propagated) At Risk; the
  system computes it from dependencies.
- **Overdue is not a status.** A deadline passing without discussion leaves the status unchanged.
- Allowed transitions are T1–T15 in the proposal. If the evidence implies a transition that is not allowed
  (for example Completed → Blocked), label what was said, set `notes: invalid-transition`, and raise it at adjudication.

---

## 8. Columns, values and formatting

| Column | Values |
|---|---|
| `is_decision` | `yes` / `no` |
| `decision_id` | AMI: the ID in `_decisions.csv` (for example `ES2002a.D01`). Mock: `<scenario>-D<nn>` (for example `S3-D04`). Multiple IDs separated by `;` |
| `owner` | Role (AMI) or persona name (mock), or `Unassigned` |
| `deadline` | `YYYY-MM-DD`, a quoted relative phrase, or blank |
| `reason`, `tasks`, `dependencies` | Short free text; dependencies may contain decision IDs |
| `linked_decision_id` | Earlier decision ID, or blank |
| `update_type` | One of the nine values in Section 6, or blank |
| `status` | One of the seven values in Section 7, or blank |
| `annotator` | `HA` or `KKR` for team labels; `CLAUDE` for labels produced by Claude (Anthropic's model) following this guideline. A team member who checks a `CLAUDE` row appends their initials (`CLAUDE+KKR`) and corrects any label they disagree with |
| `notes` | `tentative`, `inferred`, `ambiguous`, `invalid-transition`, `disagree-AMI: …`, or free text |

Never edit `text`, timestamps, IDs or AMI columns. If the transcript itself is wrong (mock meetings), fix it in the
transcript correction step, not in the annotation file.

## 9. Process

1. **Pilot.** Both annotators label the same meeting (AMI `ES2002a` and mock `S1-M1`) independently, compare,
   discuss every difference, update this guideline and log the change below.
2. **Main labelling.** Each annotator labels their assigned series (see `docs/dataset/LABELLING_PLAN.md`).
3. **Double annotation.** At least 20% of meetings are labelled by both annotators independently. Do not discuss
   them before both are finished.
4. **Agreement.** Run `scripts/annotation_agreement.py` (Cohen's kappa for `is_decision`, `update_type`,
   `status`; exact-match rate for `owner`, `deadline`, `linked_decision_id`). Report the numbers as they are.
5. **Review of `CLAUDE` labels.** Each `CLAUDE`-labelled file is checked by a team member against this
   guideline; the reviewer appends their initials to `annotator` on every row they confirm or correct.
   `CLAUDE` labels are not a second annotator for agreement: kappa is computed between `HA` and `KKR` only.
6. **Adjudication.** Discuss each disagreement, agree a final label, and keep both original files unchanged. The
   adjudicated file is the gold standard.
7. **Splits.** Train/validation/test are assigned by **series or scenario**, never by meeting, so test meetings are
   never seen in training.

## 10. Worked example (from the proposal)

| Meeting | Utterance | Labels |
|---|---|---|
| M1 | Sara: "We will move from Oracle to PostgreSQL by 30 March. Ahmed, can you lead it?" | `is_decision=yes`, `decision_id=S0-D01`, deadline `2026-03-30`, dependency `DBA` |
| M1 | Ahmed: "Yes, I'll handle it." | `is_decision=yes`, `decision_id=S0-D01`, owner `Ahmed`, status `Active` |
| M1 | Sara: "Once that's done we'll release the reporting module." | `is_decision=yes`, `decision_id=S0-D02`, dependency `S0-D01`, status `Active` |
| M2 | "The DBA might not be available next week." | `linked_decision_id=S0-D01`, `update_type=risk`, status `At Risk` |
| M3 | "The DBA is on leave this month, so the migration cannot start." | `linked_decision_id=S0-D01`, `update_type=blocker`, status `Blocked` (S0-D02 is **not** labelled; its At Risk is derived) |
| M4 | Sara: "Let's push the migration to 30 April." | `linked_decision_id=S0-D01`, `update_type=postponement`, deadline `2026-04-30`, status `Delayed` |

## Change log

| Version | Date | Change |
|---|---|---|
| 1.0-draft | 2026-12-09 | First draft from the proposal's Tables 4–7 |
| 1.0 | 2026-12-11 | Released. Added the problem-resolved rule (T3/T6/T8), the meaning of `status` in each file, the mock-meeting files, and the `CLAUDE` annotator value with its review step |
