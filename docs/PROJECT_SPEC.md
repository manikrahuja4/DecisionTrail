# DecisionTrail project specification

Source: **DecisionTrail — AI-Based Cross-Meeting Decision Status Tracking with Explainable Evidence**, supplied proposal dated 7 October 2026. This file captures the proposal's scope for development across chats. Proposal requirements describe the target system; implementation status is in `STATUS.md`. The UI boundary for the current increment is in `UI_SCOPE.md`.

## Purpose and contribution

DecisionTrail follows decisions after a meeting ends. It connects statements in later meetings to earlier decisions, infers lifecycle changes, retains the exact evidence for each change, and identifies knock-on risks through dependencies. Transcription is the input module. A summary or a task list alone does not deliver the proposed contribution.

The intended user is a project team member or manager who needs to know what was decided, who owns it, when it is due, what it depends on, and why its condition changed. Meeting audio, transcripts and all real-meeting model inference remain local.

## Complete workflow

1. Upload meeting audio or a text transcript. English is the initial language. A named text transcript skips transcription and speaker mapping.
2. Transcribe audio locally with Whisper; diarize into anonymous speaker labels. Preserve source audio and stable timestamped utterances.
3. Map speaker labels to names using 5–10 second clips and sample sentences; allow merging labels. Voice biometrics are outside scope.
4. Preprocess text into utterance windows retaining meeting, timestamp and speaker provenance. Preserve original evidence despite cleaning.
5. Extract decisions, owner, deadline, reason, tasks and dependencies into a validated structured schema with a local model.
6. Save decision records, their source evidence, task links and graph relationships.
7. Retrieve earlier open decisions/tasks/dependencies using embeddings; verify candidate links and classify the update. Uncertain matches enter review.
8. Apply the permitted status/attribute changes with sentence, speaker, meeting, timestamp and confidence. Recheck dependencies and compute overdue flags independently.
9. Display dashboard counts, alerts, decision history, tasks and an interactive graph. Support authorized manual corrections with audit history.

## Decision records and ownership

Each record contains a stable decision ID, decision text, source meeting and timestamp, owner or Unassigned, deadline, reason, linked tasks, dependencies, status, direct/derived source, replacement decision ID when applicable, and chronological history. Retain previous deadlines and attribute values.

Owner resolution must handle first-person commitment (the speaker), request followed by acceptance (the accepter in nearby turns), third-person named responsibility (participant name matching), collective/vague commitment (Unassigned, flagged), and later reassignment (attribute change with evidence). Low-confidence owner suggestions require confirmation. Speaker mapping supplies identity; automatic voice recognition does not.

## Decision lifecycle

| State | Meaning |
| --- | --- |
| Active | Decision taken; work progressing without a reported problem. |
| At Risk | Possible problem without confirmed stoppage, or derived dependency warning. |
| Blocked | An identified dependency prevents progress. |
| Delayed | A verified postponement or later date is stated. |
| Completed | Explicitly reported finished; final. |
| Cancelled | Dropped with no replacement; final. |
| Superseded | Replaced by a separate new decision; final. |

Allowed automatic transitions from the proposal:

| ID | Transition | Trigger |
| --- | --- | --- |
| T1 | New → Active | Decision extracted. |
| T2 | Active → At Risk | Possible problem or supported propagation. |
| T3 | At Risk → Active | Risk resolved. |
| T4 | At Risk → Blocked | Risk now stops work. |
| T5 | Active → Blocked | Direct blocker. |
| T6 | Blocked → Active | Blocker removed. |
| T7 | Active → Delayed | Postponement/later date. |
| T8 | Delayed → Active | Work resumes on the new plan. |
| T9 | Blocked → Delayed | Blocked work formally rescheduled. |
| T10 | At Risk → Delayed | Risk becomes a postponement. |
| T11 | Active → Completed | Explicit completion. |
| T12 | Delayed → Completed | Explicit completion. |
| T13 | Open state unchanged | Attribute changed without postponement. |
| T14 | Any open → Cancelled | Explicit cancellation without replacement. |
| T15 | Any open → Superseded | Replacement creates a new Active record. |

Unlisted transitions enter review; final decisions are reopened manually only. Multiple updates are processed in utterance order. Direct evidence overrides derived warnings. Silence and task completion cannot establish decision completion.

**Overdue is a separate date flag:** deadline passed and status is not Completed, Cancelled or Superseded. It does not change status. Delayed needs meeting evidence; update the date and preserve the previous date. A non-postponement owner/scope/deadline correction keeps the open status.

Cancellation keeps the record. Replacement keeps both records with a SUPERSEDES relationship; dependent decisions are relinked only after confirmation.

## Tasks, assignment and manual audit

Task fields: stable ID, project ID, title, description, creator, assignee, due date, task status, creation source (Manual or Meeting Extracted), related meeting IDs, optional parent decision ID, timestamps and archive flag. Linked evidence retains speaker and timestamp. Audit history retains actor, time, previous values and reason.

Task states are **To Do, In Progress, Blocked, Completed and Cancelled**, distinct from decision states. Support create/view/edit, assignment/reassignment to authorized project members, deadlines, progress, standalone tasks that can be linked later, and navigation between task, meetings and decision. An assignee need not have attended the meeting. Linking a manually created task never changes its source to extracted.

Tasks without linked evidence/history may be deleted; tasks with evidence/history are archived. Later meeting statements can update the context of the same task and parent decision without duplicating it. Conflicting automatic suggestions against manual updates enter review. Completing a task does not automatically complete its parent decision.

## Graph, propagation and impact

Nodes: Meeting, Decision, Person, Task and Dependency, with source statements represented for evidence relationships. Edges: TAKEN_IN, OWNED_BY, HAS_TASK, DEPENDS_ON, EVIDENCE_FOR, SUPERSEDES, ASSIGNED_TO and RELATED_TO_MEETING. Decision dependencies can resolve to another decision, a person or a system. Edges can come from validated extraction/linking or authorized manual input.

When an upstream decision becomes Blocked, Cancelled or Superseded, dependent open decisions, including downstream chains, receive a derived At Risk warning. Retain the upstream cause and its evidence. Derived risk never becomes stronger than At Risk. Direct evidence wins. Clear a derived cause when the upstream decision returns to Active or becomes Completed, retaining any other causes and direct evidence. Reject dependency cycles when adding edges.

Impact queries traverse ownership and dependency edges, e.g. which open decisions are affected if Ahmed is unavailable. The graph is a reasoning component as well as a visualization.

## Dashboard, alerts and review

Dashboard: total, active, completed, blocked and overdue counts; owner/status/date search and filters; unassigned owners; links to evidence and interactive graph. Alerts cover At Risk, Blocked, Delayed and overdue decisions. Clearly distinguish direct and derived causes and date flags.

Review handles low-confidence links, uncertain owners, unlisted/final-state transitions, conflicting manual/automatic updates, and confirmation of dependency relinking after replacement. Every automatic update must expose its supporting utterance and source context. Do not invent confidence values or measured accuracy.

## Architecture and model commitments

Presentation: React, charts and Cytoscape.js as proposed for the connected graph. API: Python/FastAPI. Target persistence: PostgreSQL for records, history, evidence and tasks; Neo4j Community for graph projection and reasoning. Current SQLite and hand-rendered preview graph are incremental implementation choices, not replacements for the research plan.

Local speech stack: faster-whisper and planned pyannote.audio. Local extraction: Qwen2.5-7B-Instruct primary; Llama 3.1 8B and Mistral 7B alternatives, 4-bit, served through Ollama or vLLM with constrained JSON. Retrieval: Sentence-BERT/cosine/FAISS. Verifier: local fine-tuned model, with DeBERTa-v3-base cross-encoder comparison. Baseline linking uses BM25.

Fine-tuning is committed work: prompted baseline, QLoRA adaptation using Transformers/PEFT/TRL/bitsandbytes, and lightweight update-type classifier. Tools may change with measured performance/hardware. Real meeting inference stays local. Public/mock data only may use Colab/Kaggle for training.

Security requirements include authentication, authorized project roles and encrypted storage. Current login/owner checks do not implement shared projects or disk encryption. Public deployment and recovery need separate work.

## Data and evaluation commitments

- AMI decision annotations plus at least 8 mock software-project scenarios across 3–5 consecutive meetings each (about 30 meetings). Prepare correct reference transcripts and decision/owner/deadline/dependency/link/status labels. Split by scenario to prevent leakage. Double-annotate a subset and measure agreement.
- Target at least 1,500 labelled utterance windows, including decisions and non-decisions. Human-check all synthetic training examples.
- Speech: WER and speaker attribution accuracy after mapping.
- Extraction: precision/recall/F1 and field accuracy. Owner accuracy by commitment/request-accept/named/vague cases.
- Linking: retrieval Recall@k and final link precision/recall/F1.
- Status: accuracy, macro F1 and confusion matrix over seven states.
- Evidence: support quality judged by two annotators. Propagation: scripted known chains.
- Tasks: CRUD/archive, assignment, permissions, persistence, audit and conflicts through functional scenarios.
- Baseline: keyword decision cues, BM25 links and keyword status rules on the same data; summarization-only case comparisons.
- E1: embeddings alone versus retrieval + verification. E2: typed reference versus Whisper transcripts. E3: prompted versus QLoRA versus DeBERTa, including inference time.
- Usability: 10–15 users, SUS and task success, including finding owner/evidence/affected decisions and manually assigning/linking a task.

## Delivery sequence and exclusions

FYP-I: requirements/design/data, speech processing and speaker mapping, extraction/owner identification with initial fine-tuning, task CRUD/assignment/linkage, initial evaluation and report. The panel's immediate midterm requirement is working audio upload and transcription. This does not reduce the final project to transcription.

FYP-II: cross-meeting linking/verifier, seven-state engine, overdue/cancel/replace rules, dependency graph/risk propagation, complete dashboard/alerts/task history, baseline and E1–E3 experiments, usability study and final thesis/demo.

Excluded: live meeting transcription, Zoom/Teams integrations, external project-management integrations, autonomous assignment of new tasks, and speaker voice biometrics. Mixed English–Urdu is a possible extension, not a current requirement.

## Continuing in a new chat

Read `AGENTS.md`, `README.md`, `STATUS.md`, this file, `UI_SCOPE.md` and `ROADMAP.md`. Inspect the working tree before edits. Preserve user changes, existing data, local inference, ownership checks, source provenance and the working transcription flow. Future screens currently use isolated illustrative UI fixtures; never treat them as extracted records, a working graph engine, or completed backend features. Update status and scope docs after implementing a module.
