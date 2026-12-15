# Complete project UI and current implementation boundary

Updated 3 December 2026. Based on the supplied DecisionTrail proposal; see `PROJECT_SPEC.md` for the complete target system.

The current implementation includes audio transcription, UTF-8 TXT/SRT transcript import, local accounts, manual meeting-level decisions/tasks, persistent speaker naming and merge for diarized labels, and a loopback-only local extraction draft flow. Real diarization and LLM inference require optional runtimes and downloaded weights that are not installed in the current environment. Project-wide lifecycle tracking, task management, and graph reasoning remain previews. Authentication and meeting ownership remain working.

Subsequent authorized addition: owner-only meeting deletion is part of the working meeting feature. It includes confirmation, authenticated API deletion, removal of the source/normalized audio and transcript, and durable worker cleanup for in-progress or locked files. This does not connect any future decision/task/graph modules.

## Screen coverage

| Proposal area | Interface | Current behavior |
| --- | --- | --- |
| Decision status overview | Dashboard, real recent meetings, five example decision metrics, attention cards and recent decision links | Labelled example scenario; live meeting counts separate. |
| Audio/text input | Meeting library, audio upload, TXT/SRT import form | Audio upload and owner-scoped text import work. SRT and timestamped TXT preserve supplied times; plain TXT has no fabricated timestamps. Text imports have no audio playback. |
| Transcript evidence | Timestamped segments, search, audio, TXT/SRT | Existing real local transcription preserved. |
| Meeting decision entry | Meeting Decisions tab with decision text, owner, deadline, reason and evidence segment | Manual records are saved as Active and retain the selected transcript sentence and timestamp. Optional local LLM drafts cite existing segments and require review before use. |
| Speaker identification and naming | Meeting Speakers tab: identification status and "Identify speakers again" with an optional speaker count, labels with utterance counts and speaking time, up to three 5–10 second clips per label, member picker or typed display name, merge, per-utterance move to another, new or no label; speaker names in the transcript and exports; optional speaker count on upload | Names and corrections persist per meeting and never change segment IDs, text or timestamps. Labels come from local diarization (sherpa-onnx) or are created by hand. Real diarization inference has not yet been validated on this machine. |
| Extraction and records | Global decision register, seven states, owner/status/deadline filters, record detail, correction form; meeting-level extraction drafts | Global records remain illustrative. Meeting extraction calls the configured local Ollama endpoint and returns untrusted, evidence-checked drafts; a person reviews before saving. |
| Explainability/history | Decision evidence timeline, attribution, old/new deadline, source type | Example quotations and attributed utterances, never saved transcript output. |
| Task management | Global list/board and record forms; meeting-level task list and CRUD form | Global task screens remain illustrative. Meeting Tasks tab saves manual tasks with a project-member (or typed outside) assignee, date, five task statuses, and optional same-meeting decision link. Team Members edit only tasks assigned to them; Project Managers edit/delete any task. Removed members' tasks show Needs reassignment. No audit history or archive policy. |
| Cross-meeting linking | Meeting updates tab, decision timeline | Illustrative scenario only; no matching service. |
| Dependency reasoning | With examples hidden: **live** Cytoscape.js graph of the current project (`frontend/src/graph.tsx`) from `GET /api/projects/{id}/graph`. It includes a record picker, an inspector with decision history and evidence, derived At Risk outlines, a person-impact query, and adding or removing dependencies (Project Manager; cycles rejected by the API). With examples shown: the Meeting 3 illustration. | Live graph: real records only; status changes still need the FYP-II status engine. Illustration: hand-rendered fixture. |
| Alerts | All/Blocked/At Risk/Delayed/Overdue tabs with evidence links | Fixed example alerts; no background monitoring or mark-read writes. |
| Review | Owner/link/manual-conflict/final-transition cases, comparison, reason field | Confirm/keep controls disabled; no inference or review queue persistence. |
| Team and permissions | Sidebar project switcher, new-project dialog, Team & access screen with project details, member list, role changes, removal/leave and add-by-email | Connected. Projects, members and roles are real and enforced by the API (BR-1). The person must already have an account; no email invitation is sent. Project deletion is not implemented. |
| Privacy and settings | Workspace, local processing and privacy tabs | Read-only current account/worker/model/limitations; no configuration writes. |
| Full project context | Sign-in/register copy and help | Describes cross-meeting decision status tracking with evidence. |

## Example boundaries

Future-module screens identify the illustrative scenario with a compact Example decision data indicator; forms and actual-meeting preview tabs retain explicit preview notices. A Hide examples control removes sample decision/task/graph/alert/review/member content. Fixtures live in `frontend/src/project-data.ts` and are never sent to the API, attached to a user's recording, persisted to localStorage or used as inference results. Meeting preview tabs explicitly identify content as separate from the selected recording. The proposal's migration story is expanded with clearly illustrative records to display all seven states; extra examples are not actual meeting outputs.

The graph is explicitly a Meeting 3 snapshot (migration Blocked). The record timeline continues through Meeting 4 (migration Delayed). Overdue examples use the fixed scenario date 02 April 2026, not the machine clock. No confidence values or extraction accuracy are fabricated.

Browsing screens, tabs, filters, lists/boards, form inputs and graph selection/zoom work locally in React. Save/inference/invite/review actions in global preview modules remain unavailable. Meeting-level manual decision/task forms, speaker mapping, and TXT/SRT import use owner-checked API routes. Extraction is scoped to timestamped evidence and uses loopback Ollama only; real inference is unavailable until the local runtime and weights are installed. Real meeting data remains subject to existing authentication and ownership checks.

## Workspace interaction design

The overview now prioritizes real recent meetings and quick follow-through instead of a large promotional section. Global upload and Ctrl+K navigation are available from each page. A compact example-data indicator replaces a repeated full-width warning; actual meeting preview tabs retain their explicit separation from the recording.

Example records open in one persistent side panel over the current screen. Decision evidence opens the exact illustrative meeting; linked tasks open the exact task, which links directly to its parent decision. Replaced decisions link to their replacement. Panel record IDs and actual meeting IDs are represented in the hash URL, and browser Back restores the preceding record/page. Closing a panel returns to the original workspace context. No example is linked to an actual private recording.

Decision/task filters, list/board mode, decision tabs and graph selection/zoom are retained in account-scoped React memory while navigating. They are not persisted to localStorage. Mobile uses a menu and a bottom navigation bar instead of a long horizontally scrolling list of destinations. Menu and detail panels provide keyboard dismissal and focus handling.

API polling is 30 seconds for an idle library and 2.5 seconds while queued/processing jobs exist; selected processing jobs poll every 1.5 seconds. Library polling pauses when the document is hidden and refreshes on focus/visibility or upload. Completed transcript data is cached only in the current signed-in App instance, so revisiting a meeting can render while refreshing in the background. Transient session-check network errors do not destroy an already-open workspace; confirmed expiry and cross-tab authentication changes still clear it.

## Validation

Record current build/browser results in `STATUS.md`. Existing workflow tests continue to exercise actual local speech inference. The workspace test uses an isolated account, checks preview navigation and mobile widths, and confirms no API write requests are made by future-module UI interactions. Screenshots are QA output under ignored `work/`.
