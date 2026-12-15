# DecisionTrail roadmap

The complete target is cross-meeting decision status tracking with explainable evidence. See `PROJECT_SPEC.md` for the proposal's exact rules and research commitments, and `UI_SCOPE.md` for screen coverage. Meeting-level speaker mapping and local extraction adapters are now connected; global intelligence screens remain previews until their services are implemented. UI presence does not mean a module is complete.

## Milestone 1 — Midterm

Audio upload, local English speech recognition, saved jobs and transcripts, timestamps, playback, export, error handling, and demonstrable evaluation. This milestone is the input module for the larger project.

Local account registration, login, revocable sessions and project-scoped meeting access have been added. Public deployment still needs HTTPS, email verification/recovery, quotas and account administration.

## Milestone 2 — Speaker and transcript quality

Speaker-label persistence, naming/merge API and UI, timestamp alignment, local sherpa-onnx diarization with checksum-verified model download (pyannote as a comparison back end), speaker-count hints, re-identification jobs, per-utterance speaker corrections, multi-clip playback, speaker names in transcripts and exports, a DER/attribution evaluation script, and transcript import are implemented. Still required: install and run the diarization models on real audio and measure DER/attribution on AMI, transcript correction with immutable original versions, reference transcript workflow, and measured WER/speaker attribution on approved labels. Keep original utterance identities and timestamp provenance.

## Milestone 3 — Decisions and tasks

The loopback-only Ollama extraction adapter now generates schema-validated decision/owner/deadline/task/dependency drafts with exact segment evidence; the meeting UI requires human review. Meeting-level manual task CRUD and evidence-linked decisions are implemented. Project workspaces, membership, Project Manager/Team Member roles and member-linked assignment are implemented (9 December). Still required: install and test the local LLM/model, PostgreSQL migration, decision history, and task audit/archive policy. Never equate task completion with decision completion.

## Milestone 4 — Cross-meeting lifecycle

Build embedding retrieval and verification, seven-state rule engine, review queue, chronological updates, separate overdue flag, cancellation and supersession. Store direct status separately from derived risk causes. Avoid overwriting manual corrections silently.

## Milestone 5 — Graph and research evaluation

Add Neo4j projection, dependency propagation, impact queries, dashboards and alerts. Complete committed QLoRA extraction training, DeBERTa verifier experiments, scenario-separated dataset evaluation, ablations and usability study. Keep real private meeting data local; only public/mock training data may be used on approved training services.
