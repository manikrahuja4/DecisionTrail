# DecisionTrail roadmap

## Milestone 1 — Midterm

Audio upload, local English speech recognition, saved jobs and transcripts, timestamps, playback, export, error handling, and demonstrable evaluation. This milestone is the input module for the larger project.

Local account registration, login, revocable sessions and per-account meeting access have been added. Public deployment still needs HTTPS, email verification/recovery, quotas and account administration; project/team sharing remains a later milestone.

## Milestone 2 — Speaker and transcript quality

Add diarization, speaker naming and merging, transcript correction with immutable original versions, reference transcript import, and measured WER/speaker attribution. Keep original utterance identities and timestamp provenance.

## Milestone 3 — Decisions and tasks

Add project membership and permissions, PostgreSQL migration, structured local LLM extraction with evidence spans, decision detail/history, and manual task CRUD with assignment and traceable meeting links. Never equate task completion with decision completion.

## Milestone 4 — Cross-meeting lifecycle

Build embedding retrieval and verification, seven-state rule engine, review queue, chronological updates, separate overdue flag, cancellation and supersession. Store direct status separately from derived risk causes. Avoid overwriting manual corrections silently.

## Milestone 5 — Graph and research evaluation

Add Neo4j projection, dependency propagation, impact queries, dashboards and alerts. Complete committed QLoRA extraction training, DeBERTa verifier experiments, scenario-separated dataset evaluation, ablations and usability study. Keep real private meeting data local; only public/mock training data may be used on approved training services.
