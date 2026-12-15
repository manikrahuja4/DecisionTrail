# DecisionTrail graph and data schema

Version 1.0, 11 December 2026. FYP-I Gantt item 6: "Preprocessing; database, task and graph schema".

This document describes three parts that are implemented and tested:

1. the preprocessing that turns a transcript into utterance windows (SRS REQ-13);
2. the SQLite tables for decision tracking (schema version 10); and
3. the graph projection with its Neo4j schema.

Code: `backend/app/preprocessing.py`, `backend/app/store.py`, `backend/app/graph.py`.
Tests: `backend/tests/test_domain_schema.py`.
Neo4j constraints and reference queries: `docs/graph/schema.cypher`.

## 1. Preprocessing (REQ-13)

| Step | Rule |
|---|---|
| Utterance | One Whisper segment or one imported transcript line. The segment ID, start and end times, and speaker label are kept. |
| Original text | Never changed. Decision evidence always quotes the original. |
| Inline speaker | Imported lines such as `Sara: ...` or `Project Manager: ...` give the speaker name when there is no diarization label. The name may be at most three capitalised words. |
| Cleaning | Removes hesitation fillers (*um, uh, erm, er, ah, eh, hmm*) and immediate word repeats ("we we"), then tidies spacing and punctuation. Back-channels (*mm-hmm, yeah, okay*) are kept because they can accept a decision. Discourse words (*like, I mean*) are kept. |
| Filler-only | An utterance that is empty after cleaning keeps its timestamps but is never used as context for another utterance. |
| Window | The target utterance plus the two preceding non-filler utterances, the same unit the annotation guideline labels. The API accepts 0 to 5 context utterances. |

Utterances are stored in the `utterances` table. That table is rewritten in the same transaction whenever a transcript is saved, imported, re-diarized or relabelled, so it always matches `meetings.segments`.

`GET /api/meetings/{id}/utterances?context=2` returns the windows to any project member. Each window has `segment_id`, `start`, `end`, `speaker_id`, `speaker_name`, `text`, `clean_text`, `filler_only`, `context` and `window_text`.

## 2. Relational schema (SQLite, version 10)

The relational schema follows the target model in `docs/ERD.md`, with two differences:

- Decisions and tasks reach their project through `meeting_id`, so `project_id` is not stored on them a second time.
- An utterance is identified by `(meeting_id, segment_id)` rather than a separate UUID, because segment IDs never change.

| Table | Purpose | Written by |
|---|---|---|
| `utterances` | Preprocessed copy of each segment, with original and cleaned text. | Transcript save, import, diarization and speaker edits |
| `evidence` | An immutable quote, with its timestamps and speaker, that supports a decision or task. | Decision creation |
| `decision_history` | Previous and new status, owner and deadline for each change, with the actor and the reason. | Decision creation and correction |
| `task_meetings` | Many-to-many link between tasks and the meetings that discussed them. | Task creation |
| `decision_dependencies` | Upstream and downstream decisions within one project. Self-links, links across projects and cycles are rejected. | Project Manager through the API |
| `review_items` | Queue for conflicting or unlisted automatic updates (open, accepted or rejected). | Schema only; populated by the FYP-II status engine |
| `audit_events` | Actor, time, previous and new values, and reason for every manual create, update, archive or delete. | All decision, task and dependency writes |
| `decisions.replacement_id` | The decision that supersedes this one. | Schema only; set by the FYP-II replacement rule |
| `tasks.archived_at` | Archive flag (REQ-55). | Task delete |

**History rules**

- A decision's first `decision_history` row (`created`) points to the evidence row for its source utterance.
- A later correction records the changed fields in `change_type` (for example `deadline` or `owner+deadline`).
- Earlier history rows are never modified.

**Task deletion (REQ-55)**

- A manual task that has never been changed and has no evidence is deleted.
- Any other task is archived. It is hidden from task lists and the API but kept with its audit trail.

**Meeting deletion**

Deleting a meeting removes everything derived from its recording:

- its utterances, evidence, history, task links and dependencies;
- review items and audit rows that refer to it; and
- its decisions and tasks.

This keeps the existing promise that deleting a meeting removes its content.

**Upgrade**

Opening a version 9 database backfills these rows from the saved records:

- utterances;
- one evidence row and one `created` history row per decision; and
- one meeting link per task.

Reopening the database does not add anything twice.

## 3. Graph schema

The graph is a projection of the SQLite records. It does not infer new facts.

### Nodes

| Node | ID | Properties |
|---|---|---|
| Meeting | `meeting:<uuid>` | label (title), created_at, source_type |
| Decision | `decision:<uuid>` | label (text), status, owner, deadline, needs_reassignment |
| Person | `person:<user uuid>` for members; `person:name:<name>` for typed names | label, user_id, member, role |
| Task | `task:<uuid>` | label (title), status, assignee, due_date |
| Utterance | `utterance:<meeting>:<segment>` | label (quote), start, end |
| Dependency | reserved | Non-decision upstream (a person or system). Defined for FYP-II linking. |

"Unassigned" owners and assignees produce no Person node and no edge.

### Edges

| Edge | From → To | Meaning |
|---|---|---|
| TAKEN_IN | Decision → Meeting | Meeting where the decision was made |
| OWNED_BY | Decision → Person | Responsible owner |
| HAS_TASK | Decision → Task | Task grouped under the decision |
| ASSIGNED_TO | Task → Person | Task assignee |
| RELATED_TO_MEETING | Task → Meeting | Each meeting that discussed the task |
| DEPENDS_ON | Decision → Decision | Downstream needs upstream |
| EVIDENCE_FOR | Utterance → Decision | Source statement |
| SPOKEN_IN | Utterance → Meeting | Where the evidence was said |
| SUPERSEDES | Decision → Decision | Replacement → replaced decision |

### Reasoning implemented now

- **Cycle check.** Adding *B depends on A* is rejected when A already depends on B, directly or through a chain. The check runs inside the same database transaction as the insert.
- **Derived risk.** When an upstream decision is Blocked, Cancelled or Superseded, every open decision downstream of it (Active, At Risk, Blocked or Delayed) receives a derived **At Risk** warning that names its cause.
  - The warning is reported in `derived_risk` and the stored status is not changed. Direct evidence always takes precedence, and derived risk is never stronger than At Risk.
  - Completed, Cancelled and Superseded decisions receive no warning.
- **Impact query.** `?person_id=person:<uuid>` returns the open decisions the person owns, plus every open decision that depends on them.

### API

| Method and path | Access | Returns |
|---|---|---|
| `GET /api/projects/{id}/graph[?person_id=]` | Project member | `node_types`, `edge_types`, `nodes`, `edges`, `derived_risk` and, with `person_id`, `impact` |
| `GET /api/projects/{id}/dependencies` | Project member | Dependency rows |
| `POST /api/projects/{id}/dependencies` | Project Manager | 201 on success; 409 for a cycle or a duplicate; 422 for a self-link or a decision from another project |
| `DELETE /api/projects/{id}/dependencies?upstream_decision_id=&downstream_decision_id=` | Project Manager | 204 |
| `GET /api/decisions/{id}/history` | Project member | Decision, history rows (with actor and evidence quote) and evidence rows |
| `GET /api/projects/{id}/audit` | Project Manager | The latest 200 audit events |

A non-member receives 404 from every endpoint in this table.

### Neo4j

1. Run `docs/graph/schema.cypher` once to create the constraints and indexes.
2. Load a projection with the MERGE statements from `graph.cypher_statements(graph)`.

The reference queries in that file match the Python implementation of impact, derived risk, the cycle check and the evidence trail. Neo4j is not running in the prototype; FYP-II adds it as the reasoning store, as the proposal plans.

## Not yet done (FYP-II)

- A status engine that writes `review_items` and status changes from meeting evidence. Status changes are not available through the API yet.
- Automatic dependency and replacement linking across meetings.
- The interactive Cytoscape view on the graph endpoint. The graph page is still a preview.
- Loading the projection into a running Neo4j instance.
