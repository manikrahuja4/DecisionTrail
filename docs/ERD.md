# DecisionTrail Entity-Relationship Diagram

This document describes the persistence boundary as of 11 December 2026.

> **Schema version 10 (11 December 2026)** implements the target tables
> `UTTERANCES`, `EVIDENCE`, `DECISION_HISTORY`, `TASK_MEETINGS`,
> `DECISION_DEPENDENCIES`, `REVIEW_ITEMS` and `AUDIT_EVENTS`, plus
> `DECISIONS.replacement_id` and `TASKS.archived_at`. Column-level detail,
> write rules and the graph projection are in [GRAPH_SCHEMA.md](GRAPH_SCHEMA.md).
> Differences from the target diagram below: decisions and tasks reach their
> project through `meeting_id`, and an utterance is keyed by
> `(meeting_id, segment_id)`. The implemented diagram below predates version 10.

- **Implemented schema** is the SQLite database used by the current local
  transcription milestone.
- **Target domain schema** is conceptual planning for the complete
    decision-tracking milestones. Immutable evidence/history, dependency reasoning, review items, and audit events are
    not implemented. Meeting-level manual decisions and tasks are implemented in
    a simpler SQLite form.

The current SQLite implementation does not declare foreign-key constraints.
The relationship lines in the implemented diagram represent application-level
ownership and lookup checks in `backend/app/auth.py` and
`backend/app/store.py`.

## Implemented SQLite schema

```mermaid
erDiagram
    USERS {
        TEXT id PK
        TEXT name
        TEXT email UK
        TEXT password_hash
        INTEGER created_at
    }

    SESSIONS {
        TEXT token_hash PK
        TEXT user_id FK
        INTEGER expires_at
    }

    PROJECTS {
        TEXT id PK
        TEXT name
        TEXT description
        TEXT created_by FK
        TEXT created_at
    }

    PROJECT_MEMBERS {
        TEXT project_id PK, FK
        TEXT user_id PK, FK
        TEXT role
        TEXT added_at
    }

    SPEAKERS {
        TEXT meeting_id PK, FK
        TEXT speaker_id PK
        TEXT name
        TEXT member_user_id FK
        TEXT updated_at
    }

    MEETINGS {
        TEXT id PK
        TEXT project_id FK
        TEXT owner_id FK
        TEXT title
        TEXT filename
        TEXT created_at
        TEXT status
        TEXT stage
        REAL progress
        INTEGER size_bytes
        REAL duration
        REAL processing_seconds
        TEXT error
        TEXT model
        TEXT language
        TEXT source_type
        TEXT segments
        TEXT started_at
        TEXT finished_at
    }

    DECISIONS {
        TEXT id PK
        TEXT meeting_id FK
        TEXT owner_id FK
        TEXT text
        TEXT owner
        TEXT owner_user_id FK
        INTEGER needs_reassignment
        TEXT deadline
        TEXT reason
        INTEGER evidence_segment_id
        TEXT evidence_text
        REAL evidence_start
        REAL evidence_end
        TEXT status
        TEXT source
        TEXT created_at
    }

    TASKS {
        TEXT id PK
        TEXT meeting_id FK
        TEXT owner_id FK
        TEXT decision_id FK
        TEXT title
        TEXT description
        TEXT assignee
        TEXT assignee_user_id FK
        INTEGER needs_reassignment
        TEXT due_date
        TEXT status
        TEXT source
        TEXT created_at
        TEXT updated_at
    }

    AUTH_LIMITS {
        TEXT bucket PK
        INTEGER count
        INTEGER window_start
    }

    AUTH_SETTINGS {
        TEXT key PK
        TEXT value
    }

    SERVICE_STATE {
        TEXT name PK
        TEXT updated_at
    }

    PENDING_DELETIONS {
        TEXT id PK
    }

    USERS ||--o{ SESSIONS : authenticates
    USERS ||--o{ PROJECT_MEMBERS : "belongs to"
    PROJECTS ||--o{ PROJECT_MEMBERS : has
    PROJECTS ||--o{ MEETINGS : contains
    USERS ||--o{ MEETINGS : uploads
    MEETINGS ||--o{ SPEAKERS : "labels"
    USERS o|--o{ SPEAKERS : "mapped to"
    USERS o|--o{ TASKS : "assigned"
    USERS o|--o{ DECISIONS : "owner
    MEETINGS ||--o| PENDING_DELETIONS : "awaits file cleanup"
    MEETINGS ||--o{ DECISIONS : contains
    USERS ||--o{ DECISIONS : "created by"
    MEETINGS ||--o{ TASKS : contains
    USERS ||--o{ TASKS : "created by"
    DECISIONS o|--o{ TASKS : "optional same-meeting parent"
```

### Storage notes

- `MEETINGS.segments` contains the timestamped transcript segment array.
  Audio files are intentionally stored on disk under the configured data
  directory rather than as database BLOBs.
- `PENDING_DELETIONS` is a durable cleanup queue keyed by the deleted meeting
  ID. It is not a user-facing record.
- `SERVICE_STATE` records the worker heartbeat. `AUTH_LIMITS` and
  `AUTH_SETTINGS` support local authentication and installation setup.
- `DECISIONS` stores user-entered meeting decisions and a snapshot of the
    selected transcript segment's ID, text, and times. It does not represent
    automatic extraction or cross-meeting decision history.
- `TASKS` stores manual tasks for one meeting with an optional decision link.
    `assignee_user_id` references a project member when one is chosen;
    `assignee` keeps the display name (or a typed outside name).
    `needs_reassignment` is set when that member is removed from the project. Since schema
    version 10, task changes are written to `AUDIT_EVENTS` and a task with
    history is archived (`archived_at`) instead of deleted; meeting deletion
    removes linked tasks, decisions and every derived row in one transaction.

## Target decision-tracking domain schema

The following diagram is a planned relational projection of the proposal. It
captures the relationships needed for speaker mapping, immutable explainable
evidence, decision history, project-level tasks, review, and dependency
propagation. It is not a description of current tables; the implemented
meeting-level decisions and tasks are simpler than these target entities.

```mermaid
erDiagram
    PROJECTS {
        UUID id PK
        TEXT name
        UUID created_by FK
        TIMESTAMP created_at
    }

    PROJECT_MEMBERS {
        UUID project_id PK, FK
        UUID user_id PK, FK
        TEXT role
        TIMESTAMP joined_at
    }

    USERS {
        UUID id PK
        TEXT name
        TEXT email
    }

    MEETINGS {
        UUID id PK
        UUID project_id FK
        UUID owner_id FK
        TEXT title
        TIMESTAMP recorded_at
        TEXT source_type
    }

    UTTERANCES {
        UUID id PK
        UUID meeting_id FK
        TEXT speaker_label
        UUID speaker_id FK
        REAL start_seconds
        REAL end_seconds
        TEXT text
    }

    SPEAKERS {
        UUID id PK
        UUID project_id FK
        UUID user_id FK
        TEXT label
        TEXT display_name
    }

    DECISIONS {
        UUID id PK
        UUID project_id FK
        UUID source_meeting_id FK
        UUID owner_id FK
        UUID replacement_id FK
        TEXT decision_text
        TEXT status
        DATE deadline
        TEXT source_type
        BOOLEAN overdue
    }

    DECISION_HISTORY {
        UUID id PK
        UUID decision_id FK
        UUID meeting_id FK
        UUID evidence_id FK
        UUID actor_id FK
        TEXT previous_status
        TEXT new_status
        DATE previous_deadline
        DATE new_deadline
        REAL confidence
        TIMESTAMP created_at
    }

    EVIDENCE {
        UUID id PK
        UUID meeting_id FK
        UUID utterance_id FK
        TEXT evidence_type
        TEXT quote
        REAL confidence
    }

    TASKS {
        UUID id PK
        UUID project_id FK
        UUID parent_decision_id FK
        UUID creator_id FK
        UUID assignee_id FK
        TEXT title
        TEXT description
        TEXT status
        TEXT source_type
        DATE due_date
        BOOLEAN archived
    }

    TASK_MEETINGS {
        UUID task_id PK, FK
        UUID meeting_id PK, FK
    }

    DECISION_DEPENDENCIES {
        UUID upstream_decision_id PK, FK
        UUID downstream_decision_id PK, FK
        UUID evidence_id FK
        TEXT source_type
    }

    REVIEW_ITEMS {
        UUID id PK
        UUID project_id FK
        UUID decision_id FK
        UUID evidence_id FK
        UUID created_by FK
        TEXT review_type
        TEXT status
        TEXT reason
        TIMESTAMP created_at
    }

    AUDIT_EVENTS {
        UUID id PK
        UUID project_id FK
        UUID actor_id FK
        TEXT entity_type
        UUID entity_id
        TEXT action
        TEXT previous_values_json
        TEXT new_values_json
        TIMESTAMP created_at
    }

    USERS ||--o{ PROJECTS : creates
    PROJECTS ||--o{ PROJECT_MEMBERS : contains
    USERS ||--o{ PROJECT_MEMBERS : joins
    PROJECTS ||--o{ MEETINGS : contains
    USERS ||--o{ MEETINGS : uploads
    MEETINGS ||--o{ UTTERANCES : contains
    PROJECTS ||--o{ SPEAKERS : maps
    USERS ||--o{ SPEAKERS : identifies
    MEETINGS ||--o{ DECISIONS : sources
    USERS ||--o{ DECISIONS : owns
    DECISIONS ||--o{ DECISION_HISTORY : changes
    MEETINGS ||--o{ DECISION_HISTORY : updates
    EVIDENCE ||--o{ DECISION_HISTORY : supports
    MEETINGS ||--o{ EVIDENCE : provides
    UTTERANCES ||--o{ EVIDENCE : quotes
    DECISIONS ||--o{ TASKS : groups
    USERS ||--o{ TASKS : creates
    USERS ||--o{ TASKS : assigned
    TASKS ||--o{ TASK_MEETINGS : discussed
    MEETINGS ||--o{ TASK_MEETINGS : includes
    DECISIONS ||--o{ DECISION_DEPENDENCIES : upstream
    DECISIONS ||--o{ DECISION_DEPENDENCIES : downstream
    EVIDENCE ||--o{ DECISION_DEPENDENCIES : justifies
    PROJECTS ||--o{ REVIEW_ITEMS : queues
    DECISIONS ||--o{ REVIEW_ITEMS : needs_review
    EVIDENCE ||--o{ REVIEW_ITEMS : explains
    PROJECTS ||--o{ AUDIT_EVENTS : records
    USERS ||--o{ AUDIT_EVENTS : performs
```

### Target-schema design decisions

- `EVIDENCE` points back to an immutable utterance and meeting timestamp so
  every automatic update remains explainable.
- `DECISION_HISTORY` stores old and new values instead of overwriting the
  previous state.
- `DECISION_DEPENDENCIES` is separate from task assignment and supports
  cycle-checking and derived risk propagation.
- `TASK_MEETINGS` is a many-to-many link because a task can be discussed across
  multiple meetings.
- `PROJECT_MEMBERS` keeps project access separate from the local account
  record, leaving room for PostgreSQL migration and team permissions.
