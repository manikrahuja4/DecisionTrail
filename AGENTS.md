# DecisionTrail project instructions

DecisionTrail is a two-semester BSCS final-year project. Read README.md and docs/STATUS.md before changing it. For the complete proposal requirements read docs/PROJECT_SPEC.md; for the boundary between working transcription and preview-only project screens read docs/UI_SCOPE.md.

Current milestone: audio upload, local English transcription, saved meeting history, timestamped playback, and transcript downloads for the midterm. Preserve the path toward speaker mapping, decision extraction, cross-meeting linking, status inference, task management, and a dependency graph.

- All inference on meeting recordings must remain local. Download model weights explicitly during setup. Never silently switch to a hosted transcription or LLM API.
- Keep source audio and timestamped transcript segments for future evidence tracing. Never present synthetic or mocked transcripts as real transcription.
- React/TypeScript frontend; Python/FastAPI backend. SQLite is a deliberate initial prototype choice. Keep persistence behind the Store interface for PostgreSQL migration later.
- Run backend tests and frontend build after relevant changes. Test actual inference for transcription changes; distinguish mocked API tests from real inference results.
- Keep README.md and docs/STATUS.md accurate, including limitations and outstanding validation. Preserve data/ and ignore recordings, models, environments, logs, and generated builds in Git.
- This is a loopback-only application with local accounts and per-account meeting access. Preserve authentication and ownership checks on all meeting endpoints. Public multi-user deployment, account recovery and storage encryption need their own implementation milestone.
