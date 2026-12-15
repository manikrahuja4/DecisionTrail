# DecisionTrail midterm rehearsal

## Start here

“Teams make decisions in meetings, but later updates are scattered across recordings and minutes. DecisionTrail is designed to connect a later statement to the original decision, track what changed, and show the sentence and timestamp that justify the change. For this midterm, we can demonstrate the evidence foundation: uploading English audio, transcribing it locally, saving the transcript, and playing the recording from a transcript timestamp.”

Spend 20 minutes on that story and the slide corrections below, 25 minutes on the SRS and diagrams, 25 minutes tracing the working pipeline, and 20 minutes on a timed demo and mock questions. If you have only 30 minutes, rehearse slides 3, 5, 6, 8 and 9 and run the demo once.

## What to say on each MidEval slide

| Slide | Rehearse aloud |
|---|---|
| 1. Title | “Cross-meeting” means tracking the same decision as later meetings add evidence. “Explainable evidence” means the source utterance, speaker where known, meeting and timestamp behind an update. |
| 2. Problem | A summary can record what was said in one meeting. The project addresses what happens to the same commitment later, who is responsible, and which other decisions are affected. Describe this as the gap your project addresses rather than claiming every existing tool lacks it. |
| 3. Proposed solution | Follow the migration story below. Upload and local transcription work. Speaker mapping and subsequent decision processing describe the proposed pipeline. The proposal schedules some of this work later in FYP-I, so the entire unfinished pipeline should not be described as exclusively FYP-II. |
| 4. Architecture | React and FastAPI are running. The current AI layer runs speech recognition locally. PostgreSQL and Neo4j are target components. The current store is SQLite, with one separate Python worker. Say “same machine” for the current loopback deployment. |
| 5. Use-case diagram | These are target user roles and interactions. Correct the built-so-far caption aloud. “UC-01 and the audio portion of UC-03 work in the local prototype. UC-04 and UC-13 have interface previews.” |
| 6. Sequence diagram | The slide shows the target transcription and speaker mapping flow. Walk through the actual sequence separately: browser upload, API saves the original and queues the job in SQLite, worker runs Whisper, API returns updated state on polling, browser displays saved segments. Current Whisper output has timestamps and text. Speaker labels require diarization. |
| 7. ERD | Trace one path from a decision to status history to an evidence utterance and its meeting. Explain the two join tables. The supplied PDF is the target model. The running SQLite schema is in ERD.md. |
| 8. Frontend | Audio upload and transcript review work with real data. Speaker naming, task CRUD, assignment and task-to-record links shown on this slide are designs illustrated with sample data. Task writes are disabled. |
| 9. Demo | Replace the spoken steps with sign in, upload, processing, transcript, timestamp playback, TXT/SRT, refresh history. Optionally open one clearly labeled preview after the working flow. Delete only a disposable example if demonstrating meeting deletion. |
| 10. Next steps | First improve and evaluate the speech foundation, then add speaker mapping, extraction and task persistence. Cross-meeting linking, the state engine, propagation and formal evaluation follow. Use the proposal for the semester breakdown. |

## Explain the proposal using one example

In meeting 1, the team agrees to move Oracle to PostgreSQL by 30 March. The planned extractor would create an Active decision with its source sentence, deadline and owner if supported by evidence. In meeting 2, “the DBA might be unavailable” signals At Risk. In meeting 3, “the DBA is on leave and we cannot proceed” supports Blocked. A downstream deployment decision receives a derived At Risk warning and records the upstream cause. If the deadline passes while the decision is open, Overdue is an independent flag. If a later meeting explicitly postpones work, the evidence can justify Delayed if the transition is permitted. Keep the old deadline in history.

For ownership, “I will do it” resolves to the mapped speaker. A request followed by acceptance resolves to the person accepting. A named assignment can resolve through project participants. “Someone should do it” stays Unassigned or goes for review. Diarization produces anonymous speaker labels. Mapping assigns names with human help. Those are separate steps.

The planned matching pipeline embeds a later statement with Sentence-BERT, retrieves candidates by vector similarity using FAISS, and verifies each statement–decision pair. Retrieval finds plausible candidates. Verification checks whether they really refer to the same decision and identifies the update. For example, two projects can both discuss “database migration” without sharing a decision. Ambiguity goes to review. The rule engine applies permitted transitions and saves the evidence with each change.

Know all seven states: Active, At Risk, Blocked, Delayed, Completed, Cancelled and Superseded. The last three are final. A cancellation keeps the record. Supersession links the old record to a separate replacement. Completion needs explicit evidence or an authorized manual update. Task completion and silence alone are insufficient. A dependency warning never propagates as Blocked. Preserve separate upstream causes, remove resolved causes and reject dependency cycles. Direct evidence takes precedence.

## Explain the SRS

The proposal explains why the project matters, the solution approach and the research plan. The SRS makes the intended behavior testable. A use case identifies an actor, trigger, preconditions, normal and alternate flows, and postconditions. A numbered REQ states required behavior. PR, SR, SE, QA and BR cover performance, safety, security, quality and business rules. The SRS Pending labels are a document baseline. Use STATUS and UI_SCOPE for implementation evidence.

| IDs | What to explain |
|---|---|
| UC-01, UC-02 | Sign up and log in, then project membership and roles. Local accounts work. Project-level membership and role enforcement are planned. |
| UC-03, UC-04 | Upload and transcribe, then map speakers. Named text can bypass speech and mapping in the target design. Current input is audio, and speaker mapping is preview-only. |
| UC-05, UC-06 | Extract structured decisions and verify which earlier records later statements refer to. |
| UC-07, UC-08 | Apply permitted status changes with evidence. Ask a manager to resolve uncertainty, invalid transitions and conflicts. |
| UC-09, UC-10 | Traverse dependencies to warn affected decisions. Evaluate overdue conditions and notify recipients. |
| UC-11, UC-12 | Search/filter the dashboard and explore relationships in the graph. Project data shown now is illustrative. |
| UC-13 | Create/edit/assign tasks, optionally attach decisions and meetings, and archive tasks with evidence or history. |
| UC-14, UC-15 | Administrator manages installed model settings and thresholds and performs backup/restore. Current model selection uses environment configuration. |

Examples of target versus current behavior worth memorizing:

- SRS upload supports up to 500 MB with text input and extra metadata. Current audio upload caps the original at 100 MiB and decoded duration at 60 minutes. Retry is user-triggered for failed jobs.
- SRS calls for a 30-minute idle session limit and a 15-minute lock after five failed logins. Current implementation uses a 12-hour session lifetime and request throttling. Passwords are salted with PBKDF2-HMAC-SHA256.
- SRS calls for HTTPS, encryption at rest, project RBAC and audit. Current app binds to loopback and enforces meeting ownership. Storage encryption and team roles remain future work.
- Target performance includes 60 minutes of transcription plus diarization within 15 minutes on a reference GPU and a three-second dashboard at the specified load. These are acceptance targets. Report the recorded real-inference smoke test as a pipeline check.

## Read the diagrams aloud

**Use case.** The boundary encloses the functions. A stick figure represents a role. The hollow triangle points from Project Manager to Team Member, so the manager inherits member interactions. The administrator configures models and backups. Local AI Services and System Clock represent supporting services and scheduled triggers. Include represents required behavior in its modeled flow. Extend represents conditional behavior, such as review for an uncertain link. The PDF uses include from UC-03 to UC-04 to depict the audio path. The SRS also specifies a named-text bypass, so the diagram simplifies the full branching flow.

**Sequence.** Read time downwards across vertical lifelines. Arrows are requests or calls, with dashed arrows showing returns. In the running app, an accepted upload returns 202 while work is queued. The worker runs independently of the HTTP request. React polls for state. The completed transcript comes from saved SQLite data and playback comes from a WAV file on disk.

**ERD.** A primary key identifies a row, a foreign key points to a related row, and a unique key prevents duplicate values. A circle means optional, a bar means one, and a crow's foot means many. ProjectMember joins users to projects and stores the role. Meeting has utterances and speakers. Decision links to its origin and owner and can link to its replacement. StatusHistory preserves old and new status and points to the evidence utterance. A Task may have a parent Decision, while TaskMeetingLink handles multiple meetings per task and multiple tasks per meeting. Dependency records what a decision relies on. Alert stores a notification, ReviewItem records a pending or resolved suggestion, and AuditLog records who changed what. The PDF uses integer IDs and evidence links to utterances. The conceptual Markdown ERD is another design representation with UUIDs and a separate Evidence entity. Neither describes the running schema.

In the running SQLite schema, Users relate to Sessions and owned Meetings by application checks. Meetings holds status, model and JSON segments. ServiceState records heartbeat, PendingDeletions supports durable audio cleanup, and AuthLimits/AuthSettings support login throttling and setup. The current schema does not declare foreign-key constraints. Use the full target ERD when explaining design and the SQLite diagram when describing the demo.

## Trace the code and justify the choices

| Component | Role and rationale |
|---|---|
| React, TypeScript, Vite | React renders stateful upload, processing and transcript views. Types describe API data at build time. Vite builds the static app served by FastAPI. |
| FastAPI and Uvicorn | FastAPI handles multipart inputs, sessions, routes and ownership checks. Uvicorn serves HTTP on loopback. |
| SQLite and Store | A local file database gives persistent jobs and transactions with no separate DB service. Store is the main persistence boundary. Auth also contains SQLite-specific SQL that must be migrated. |
| Worker and file lock | Inference runs outside the request. The lock keeps one worker per data directory, and a transaction claims a queued job. Interrupted jobs are requeued and processed again. |
| PyAV, WAV and NumPy | Decode and resample the first audio stream to 16 kHz mono 16-bit PCM. Check duration via sample count. Read samples into a float waveform for inference. Keep the original for future reprocessing. |
| Whisper base.en, faster-whisper, CTranslate2 | Pretrained English ASR, library wrapper and execution engine respectively. CPU INT8 is a resource choice. Weights download explicitly at setup and inference uses local files. VAD detects speech activity, which is separate from diarization. |
| Planned models and stores | pyannote.audio for diarization, Qwen2.5-7B-Instruct as the extraction candidate, QLoRA for efficient adaptation, Sentence-BERT/FAISS for retrieval, DeBERTa as a verifier experiment, PostgreSQL for relational records and Neo4j for graph traversal. These are proposal choices. |

Read `main.py` upload and ownership checks, `store.py` claim/recovery, `worker.py` processing, `transcription.py` normalization/model, and the upload/detail components in `frontend/src/main.tsx`. Then inspect `auth.py` and `cleanup.py`. The preview fixtures are in `project-data.ts` and their presentation is in `project-ui.tsx`. The existing study guide maps the remaining files. The HTML companion lets you jump to exact lines and follow guided traces.

## Questions to practice aloud

1. **What is the research contribution?** Tracking decision continuity with evidence and bounded dependency reasoning is the proposed contribution. Local transcription is the working prerequisite.
2. **Why keep the audio?** A reviewer can replay a timestamp, validate uncertain words, and run later models over the original recording.
3. **Why use both PostgreSQL and Neo4j later?** Relational storage represents authoritative records and history. A graph projection supports paths and impact queries. Synchronization and reconciliation would need implementation and testing.
4. **What has been evaluated?** STATUS records 29 backend tests, a frontend build and seven browser workflows including a real local inference flow. Stub engines cover backend behavior. Representative meeting WER and the proposed research experiments remain to be measured.
5. **How will you evaluate the final system?** Split AMI/mock examples by scenario so adjacent meetings do not leak between train and test. Report WER for speech, precision/recall/F1 for extraction and links, Recall@k for retrieval, macro-F1 for states, evidence review and scripted propagation cases. Compare keyword/BM25/rule baselines, retrieval with and without verification, reference versus ASR text, and prompted versus adapted models. The proposal targets at least eight scenarios and 1,500 labeled utterance windows, plus SUS and task success with 10–15 users.
6. **What happens if an AI suggestion conflicts with a manual change?** The target design queues it with evidence for review. The manager can accept, edit or reject it and leave an audit trail.
7. **Can you show speaker labels or create a task live?** Show the labeled interface preview if asked. Use recording upload, playback, export and persistence to demonstrate implemented behavior.

Run `./start.ps1` from the project root and open `http://127.0.0.1:8000`. Choose a short English recording with a phrase you can find and replay. Keep one completed example ready and identify it as preprocessed if you use it. Close with what the demo established and which proposal stages remain.
