# DecisionTrail: midterm study and viva guide

Updated from this repository on **20 October 2026**. Read alongside [the line-by-line source companion](MIDTERM_SOURCE_COMPANION.html) and [the live demo checklist](MIDTERM_DEMO.md). This guide covers authentication and account routes, branding, the full proposal UI, connected navigation, polling and meeting deletion. Validation results are attributed to their runs in `STATUS.md`; the guide itself is not an accuracy evaluation.

Use this guide in three passes: understand the project and its boundaries; trace the working upload/transcription/delete flows; then use the companion to explain the actual source. Source line numbers belong to the companion's frozen snapshot. Rebuild it after later code changes using the instructions in section 15.

## 1. Your opening explanation

> DecisionTrail is a two-semester project intended to trace decisions across meetings. For the midterm, we have implemented its evidence collection foundation: a local, account-protected meeting transcription workspace. A user uploads an English recording, a background worker transcribes it locally, and the user can search timestamped segments, listen to the corresponding audio, and export the transcript. We preserve the original recording so later decision and task extraction can refer back to evidence. Speaker attribution, decision extraction, and cross-meeting reasoning are planned increments, not implemented midterm features.

Be able to say this without reading it. The project name describes the larger objective; the current code implements its input pipeline.

### What exists versus what is planned

| Implemented in source | Not implemented; planned where specified |
|---|---|
| Local registration, login, logout, per-account access | Verified email, account recovery, team sharing |
| Owner-only deletion, cancellation checkpoints and durable file cleanup | Encrypted storage; no forensic-erasure or instant-stop guarantee |
| Audio upload and validation | Named text transcript import |
| English transcription with local Whisper | Speaker diarization and speaker naming |
| Timestamped transcript segments | Word-level alignment and transcript correction history |
| Durable queue, restart recovery, retry | Distributed job processing |
| Library, substring search, playback, TXT/SRT | Semantic search and embedding retrieval |
| SQLite persistence | PostgreSQL migration and Neo4j projection |
| WER evaluation helper | Completed representative meeting accuracy study |
| Original recordings retained | Decision extraction, task CRUD, lifecycle inference, alerts |

Original recordings are retained until their owner explicitly deletes a meeting. Deleting a recording is a storage action; the future decision lifecycle state **Cancelled** means a decision was dropped and its evidence/history is retained. Do not confuse these operations.

### Place this milestone inside the actual proposal

The full title is **DecisionTrail — AI-Based Cross-Meeting Decision Status Tracking with Explainable Evidence**. The intended contribution is to connect later meeting statements to earlier decisions and explain each status change through its source evidence. A transcript is the input to that system.

The proposal's pipeline is: audio or named text transcript → transcription and speaker mapping where needed → structured decisions/owners/deadlines/tasks/dependencies → candidate retrieval → link verification → lifecycle rules → evidence history, alerts and dependency impact. Only the audio/transcript/account portion currently has a working backend. Text import and speaker mapping also remain previews.

The UI represents all major modules, with isolated examples in `project-data.ts`. The sample decision trail continues through Meetings 1–4; the graph illustrates Meeting 3. These are authored examples, never results of uploading a recording. Preview forms can open and accept input but their Save actions are disabled.

Memorize the seven proposed decision states: **Active, At Risk, Blocked, Delayed, Completed, Cancelled, Superseded**. Overdue is a separate date flag. Direct evidence overrides derived warnings; propagation is capped at At Risk. Task completion does not prove decision completion. These are specification rules illustrated by the UI, not implemented inference algorithms. Use `PROJECT_SPEC.md` for the complete transition table and evaluation commitments.

## 2. Technology stack: names, roles, and reasons

Versions in dependency files describe the repository's declared or pinned environment; they are not a fresh inspection of every installed package.

| Layer | Technology | What it does here | Why this choice fits |
|---|---|---|---|
| Browser UI | React 19 family | Components, local state, rendering and lifecycle effects | Reuses UI pieces and updates views as jobs change |
| Frontend language | TypeScript ~5.7.3 | Describes Meeting, Segment and User shapes; checks types before build | Catches many integration mistakes during development |
| Build/dev tooling | Vite ^6.1.0 | Development server, React transformation, production bundle, API proxy | Small setup and fast local development |
| Styling | Plain CSS | Layout, color, typography, responsive breakpoints | No separate CSS framework is needed |
| Icons | lucide-react ^0.468.0 | React SVG icon components | Consistent UI symbols |
| Backend language | Python 3.12 setup target | API, storage, worker, audio processing, evaluation | Integrates naturally with speech inference libraries |
| HTTP framework | FastAPI, lock 0.143.2 | Routes, validation, dependency injection, responses | Typed request handling and Python ecosystem |
| ASGI server | Uvicorn, lock 0.54.0 | Accepts HTTP connections and runs FastAPI | Framework and server have separate responsibilities |
| Validation | Pydantic, lock 2.14.1 | Registration/login request validation | Backend enforces rules independently of the UI |
| HTTP foundation | Starlette | Middleware, static files, response machinery | Used beneath FastAPI |
| Form parsing | python-multipart | Parses uploaded files and title fields | File uploads use multipart form data, not JSON |
| Database | Python sqlite3 + SQLite | Meetings, job states, accounts, sessions and heartbeat | Local file database with transactions; no database server |
| Speech inference | faster-whisper 1.2.1 | Runs Whisper and returns transcript segments | Optimized local inference |
| Model execution | CTranslate2 4.8.3 | Executes converted neural-network weights | Supports CPU INT8 inference |
| Audio decoding | PyAV 19.0.1 | Decodes audio containers and resamples frames | Accepts several recording formats |
| Audio arrays | NumPy 2.5.4 | Converts PCM bytes to float waveform | Supplies the model with an array |
| WAV I/O | Python wave | Writes normalized WAV and reads PCM | Standard-library support for the chosen intermediate format |
| Worker exclusion | filelock | Prevents two workers using the same data directory | Makes restart recovery safe within the one-worker design |
| Tests | pytest, HTTPX/TestClient, Playwright | Backend tests and real browser workflow | Covers both API contracts and integration |
| Scripts | PowerShell | Creates environment, installs packages, starts services | Matches the current Windows development machine |

No Node server is needed to serve the production UI: FastAPI serves the built frontend. Node/npm are used for frontend development and builds. No Docker, Redis, PostgreSQL server, Neo4j server, hosted AI endpoint, or GPU is required by the current milestone.

Live Zoom/Teams integration, voice biometrics and autonomous task assignment are outside the supplied proposal's scope. They should not be presented as promised next features.

## 3. AI models: the exact answer

The default speech-recognition model is **Whisper `base.en`**. `base` is the size family, and `.en` means English-only. It is pretrained; this repository does not train or fine-tune it. The original Whisper base family has approximately 74 million parameters. Whisper is an encoder-decoder Transformer: audio features are encoded, then text tokens are decoded. Architecture and size reference: [official Whisper repository](https://github.com/openai/whisper).

**Whisper is the model; faster-whisper is the implementation; CTranslate2 is the inference engine.** Do not describe them as three independent transcription models. faster-whisper also integrates **Silero VAD** for detecting speech regions; this application enables it with `vad_filter=True`. VAD determines where speech occurs, not who is speaking. References: [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [its VAD implementation](https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/vad.py).

| Setting in `transcription.py` | Explain it to the panel |
|---|---|
| `device='cpu'` by default | Inference runs on the computer's CPU |
| `compute_type='int8'` by default | Uses supported 8-bit quantized computation to reduce resource demands; this does not mean every intermediate is an 8-bit value |
| `cpu_threads=4` | Requests four CPU threads for model inference |
| `language='en'` | Fixes English; the application does not offer language detection or multilingual mode |
| `beam_size=5` | Decoding considers multiple candidate token sequences; it is not five models or five speakers |
| `vad_filter=True` | Filters non-speech regions using the library's speech activity detector |
| `condition_on_previous_text=False` | Avoids feeding prior-window text as the next window's prompt; may reduce repetition propagation, with a context tradeoff |
| `local_files_only=True` | Loading must use local weights; missing weights cause failure rather than a download or hosted fallback |
| Model cache dictionary | Reuses the loaded model for later jobs; clears it when a different model is needed |

`WHISPER_MODEL` can select another supported model, but it must be downloaded explicitly. Every upload stores its configured model, so changing the environment does not silently change an already queued job's model. The data record does not yet preserve a complete reproducibility manifest such as model checksum, compute type, all decoding settings, and package versions.

No decision-extraction LLM, embedding model, DeBERTa verifier, or diarization model is implemented. The proposal specifies a planned local quantized Qwen2.5-7B extraction direction, QLoRA fine-tuning, retrieval baselines and DeBERTa verifier comparisons; consult `PROJECT_SPEC.md` for commitments. These dependencies are not installed or called by the current pipeline. **QLoRA is a fine-tuning technique, not the name of the transcription model.** Planned model experiments are not completed results.

### Local versus offline

Setup needs internet for packages and weights. Once dependencies, weights and the frontend are available locally, the current transcription pipeline can operate without internet. The browser still makes HTTP requests to `127.0.0.1`; that is the same computer, not a cloud service. Account protection does not encrypt recordings on disk.

## 4. Draw and explain the architecture

```text
Browser: React + TypeScript
    | HTTP JSON / multipart upload / cookie
    v
Uvicorn -> FastAPI API -----------------> frontend/dist static files
    | authentication + owner checks
    v
SQLite: users, sessions, meetings/jobs, worker heartbeat
    ^                          |
    | progress and result      | atomically claim oldest queued job
    |                          v
    +------------------- Separate Python worker
                               |
                 original upload -> PyAV -> mono 16 kHz WAV
                               |
                 NumPy waveform -> local Whisper -> segments

Browser polls API -> transcript -> timestamp click -> local WAV playback
```

The worker is a separate operating-system process, not a FastAPI request handler. Closing the browser does not stop an accepted job. Closing the launcher stops the server and worker; a processing job is requeued on worker restart. Recovery starts processing that recording again; it does not resume from its last neural-network segment.

### Complete upload journey

1. `AuthGate` checks whether the browser's session identifies a user.
2. `UploadDialog` collects a file and optional title. Browser checks improve feedback but cannot be trusted as security checks.
3. `XMLHttpRequest` sends `FormData` to `POST /api/meetings`. XHR is used because it exposes upload progress events.
4. Middleware checks the custom write-request header and any supplied Origin. `require_user` resolves the session cookie.
5. The API strips path parts from the filename, checks its extension and title, generates a UUID, and streams content in 1 MiB chunks into `uploads/<uuid>`.
6. It enforces a limit of `100 * 1024 * 1024` bytes. The UI calls this 100 MB; technically it is 100 MiB. Empty uploads are rejected. Failed writes are cleaned up.
7. `Store.create` inserts a meeting owned by the authenticated user with default status `queued`. The API returns **202 Accepted**: processing has not finished.
8. The worker's `Store.claim` selects the oldest queued meeting inside a write transaction and changes it to `processing`.
9. PyAV decodes the first audio stream and resamples it to mono, 16 kHz, signed 16-bit PCM. Duration is checked by decoded sample count, not by trusting file metadata.
10. The worker reads the WAV samples into NumPy float32, divides by 32768, and calls the local speech model.
11. It iterates the segment generator. Nonempty segments become `{id, start, end, text}` dictionaries. A callback saves progress and stage in SQLite.
12. Only after the inference loop returns does the worker save the final segments and mark the job completed. This is polling progress, not live streaming transcript text.
13. React refreshes the library/health after approximately 2.5 seconds when jobs are active, or 30 seconds when idle. Library refresh pauses in a hidden tab and resumes on focus/visibility/upload events. An active selected job refreshes approximately 1.5 seconds after each detail response. These are scheduling delays after requests, not fixed end-to-end response guarantees.
14. The completed view offers substring search, timestamp buttons, browser audio playback, and TXT/SRT links.

### Job state machine

```text
upload -> queued -> processing -> completed
                         |
                         +------> failed -> retry -> queued

worker restart: processing -> queued

owner deletes from any state -> row removed + pending file cleanup
processing deletion -> worker stops at next checkpoint -> cleanup
```

Silence may produce `completed` with zero segments and the stage “No speech detected.” Invalid/corrupt audio produces `failed`. These are different outcomes.

## 5. Audio and model internals you must understand

**Container versus codec:** WAV, MP4 and WebM are file/container formats; the encoded audio inside must actually be decodable. An allowed extension is only an initial check. PyAV checks the actual content during processing.

**Mono:** one audio channel. Stereo may be mixed down; separate-channel speaker information is not retained in normalized playback, though the original upload is preserved.

**16 kHz:** 16,000 samples per second. This is sampling frequency, not bit depth. **16-bit PCM:** each stored normalized sample occupies two bytes. A one-minute normalized file is approximately `16000 * 2 * 60 = 1,920,000` bytes plus its header. Sixty minutes is approximately 115.2 MB decimal, so normalized audio can exceed the compressed upload size.

**Conversion line:**

```python
audio = np.frombuffer(recording.readframes(recording.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
```

Read all WAV frames; interpret bytes as little-endian signed 16-bit integers (`<i2`); cast to 32-bit float; scale integer amplitudes to approximately [-1, 1). This is amplitude scaling, not noise removal. The entire waveform is held in memory. At 60 minutes the float array alone is about 230.4 MB decimal, before model memory and temporary arrays.

The application performs decoding and resampling. Feature extraction and neural inference happen inside the speech library. It does not implement the Transformer from scratch. Passing the already normalized waveform also avoids the documented PyAV compatibility problem in faster-whisper's separate file decoder.

**Timestamps:** segment-level start/end offsets in seconds, rounded to three decimals for storage. Three decimal places are storage precision, not a guarantee of millisecond alignment accuracy. These are not speaker labels or word-level timestamps.

**Progress:** `min(99, segment.end / max(info.duration, 0.01) * 100)`. Numerator is the end of a processed segment, denominator is reported audio duration. The denominator guard prevents division by zero. Capping at 99 reserves 100 for the final saved result. Progress may stall during loading, decoding or silence. It is neither accuracy nor an ETA.

## 6. Persistence and database design

Audio files are stored on disk; metadata and transcript text are stored in SQLite. `Store` is the meeting/job persistence boundary. Be precise: authentication currently contains its own SQLite-specific SQL through `store.connection()`, so PostgreSQL migration would require adapting that code too. It is not a fully database-independent ORM or abstract interface implementation.

| Table | Main contents | Reason |
|---|---|---|
| `meetings` | UUID, owner, title, filename, times, status, stage, progress, size, duration, error, model, language, JSON segments | One row serves as both meeting record and durable job |
| `service_state` | Service name and last update time | Worker liveness |
| `users` | UUID, name, normalized unique email, password hash, creation time | Local accounts |
| `sessions` | Token hash, user ID, expiry | Revocable sessions |
| `auth_limits` | Hashed bucket key, count, window start | Persistent throttling |
| `auth_settings` | Setup hash | One-time first-owner initialization |
| `pending_deletions` | Deleted meeting UUID only | Retry removal of its two audio files after locks/restarts |

Logical relationships are user -> meetings and user -> sessions. The schema does not declare foreign-key constraints for these links. Ownership is enforced in application logic. Segment objects are serialized into a TEXT column using JSON, not stored in a separate relational segments table.

`Store.connection` opens a connection with a 30-second timeout, enables named row access, yields it, commits on success, rolls back on exception, and always closes it. Parameter placeholders bind values safely. `update` interpolates column names only after checking an explicit allowlist.

`WAL` means write-ahead logging. It helps readers and a writer coexist; it does not turn SQLite into a multi-writer distributed database. `BEGIN IMMEDIATE` acquires the write transaction early. In `claim`, selecting and updating a job occur in that transaction, avoiding separate workers claiming the same queued row within that operation. The overall worker design still enforces only one worker per data directory with a file lock.

The migration inspects columns, adds nullable `owner_id` if absent, adds an owner index, creates `pending_deletions` and sets `user_version=3`. This preserves legacy meetings. On first registration, setup verification, user insertion, legacy ownership assignment and setup-hash deletion share one transaction.

**Durability limits:** accepted database jobs survive restarts, but filesystem writes and database insertion are not one atomic transaction. A sudden crash between them could leave an orphaned upload. Restart recovery restarts inference. Do not promise exactly-once processing or perfect crash consistency across disk and database.

## 7. Authentication and authorization

**Authentication:** who is making this request? **Authorization:** may that user access this particular meeting?

Registration trims names, lowercases/trims email, checks simple email syntax and requires a 12–128 character password. Email is an identifier, not a verified address. The first user additionally proves possession of a one-time local setup code; subsequent users get separate empty libraries.

Passwords are not stored as plaintext or reversible encryption. `password_hash` creates a fresh random 32-byte salt and applies PBKDF2-HMAC-SHA256 with 600,000 iterations. The stored string includes algorithm, iteration count, salt and derived key. Verification recomputes the key and uses `hmac.compare_digest`. A dummy password hash makes unknown-account logins do comparable password work; it does not prove that every timing side channel is eliminated.

Successful login/registration creates a random opaque session token. The browser receives it as a cookie; SQLite stores only its SHA-256 hash. A high-entropy token can use a fast hash; a human password needs a deliberately expensive password KDF. The server joins session and user records and checks expiration on protected requests.

Sessions last 12 hours from issue, are not rolling sessions, and can be revoked. Logout deletes the current session row and cookie. Session renewal replaces the previous browser token; it does not automatically revoke every other device's session.

| Protection | Purpose and limitation |
|---|---|
| HttpOnly cookie | Browser JavaScript cannot read the token; does not eliminate all consequences of XSS |
| SameSite=Strict | Reduces cross-site cookie use |
| Optional Secure flag | HTTPS-only cookie transmission when configured; local default HTTP uses it off |
| Custom write header + allowed Origin | Rejects untrusted browser write requests; header is not a password or secret |
| TrustedHostMiddleware | Rejects unexpected Host headers; not a replacement for loopback binding |
| Owner check in `find` | Returns 404 for absent and other-user meetings |
| Owner-filtered list query | Keeps libraries separate |
| Rate limits | Fixed windows: registration 10/IP, login 30/IP and 10/email per 900 seconds |
| Generic validation errors | Avoids echoing credentials in validation responses; wording is broad even for some non-auth errors |
| No-store API responses | Instructs clients/caches not to retain API responses |

The write middleware allows a missing Origin if the required custom header is present, to support non-browser clients. It does not provide blanket CORS access. The Vite development proxy makes `/api` requests appear same-origin to the browser.

Account checks protect access through the application. Someone with filesystem access can read database contents and audio. No storage encryption, password reset, verified email, account administration, quotas or public deployment hardening exists yet.

## 8. API contract

| Method and route | Meaning | Access |
|---|---|---|
| GET `/api/auth/status` | Whether first-account setup is required | Public |
| GET `/api/auth/me` | Current public user fields | Signed in |
| POST `/api/auth/register` | Create user and session; 201 | Write protections; first user needs setup code |
| POST `/api/auth/login` | Verify credentials and issue session | Write protections and throttling |
| POST `/api/auth/logout` | Revoke current token and clear cookie | Write protections |
| GET `/api/health` | API status, heartbeat, configured model/device/limits | Signed in |
| GET `/api/meetings` | List current user's meetings, excluding segments from response | Signed in |
| POST `/api/meetings` | Upload and enqueue; 202 | Signed in; owner assigned by server |
| GET `/api/meetings/{id}` | Full meeting including segments | Owner |
| DELETE `/api/meetings/{id}` | Delete owned meeting; 204 with no JSON body | Owner; write protections; file cleanup may be deferred |
| POST `/api/meetings/{id}/retry` | Failed -> queued; 202 | Owner; fails with 409 if not failed |
| GET `/api/meetings/{id}/audio` | Normalized WAV after completion | Owner |
| GET `/api/meetings/{id}/export?format=txt` | Timestamped text file | Owner; completed |
| GET `/api/meetings/{id}/export?format=srt` | Numbered subtitle blocks | Owner; completed |

Know these status codes: 200 success; 201 created; 202 accepted for later processing; 204 success with no content; 400 invalid Host; 401 not authenticated/incorrect credentials; 403 rejected write origin/setup proof; 404 absent or inaccessible meeting; 409 invalid current state/duplicate account; 413 too large; 415 unsupported extension; 422 invalid input; 429 rate limited.

SRT uses `HH:MM:SS,mmm --> HH:MM:SS,mmm` and numbered blocks. TXT uses title and `[HH:MM:SS] text`. Export is formatting saved segments, not a second inference. The audio endpoint serves normalized playback; the original file is preserved on disk but there is no original-download endpoint.

## 9. Frontend concepts and component walkthrough

`index.html` contains the `root` element. `main.tsx` calls `createRoot(...).render(...)`. `AuthGate` surrounds `App`; the app key is the user ID so changing accounts recreates its state. `React.StrictMode` enables development checks and can rerun effect setup/cleanup in development; it does not mean two production workers.

### Syntax you should explain

| Syntax | Meaning here |
|---|---|
| `type Meeting = {...}` | Compile-time object shape, not a runtime validator or database table |
| `useState` | A component value plus a setter that schedules rendering |
| `useEffect` | Runs side effects after rendering; cleanup removes timers/listeners |
| `useRef` | Retains a reference, such as the actual audio element, without causing renders |
| `async` / `await` | Waits for asynchronous work without blocking browser execution |
| `Promise.all` | Starts independent requests together and waits for both |
| `?.` | Optional chaining: access only if the preceding value is not null/undefined |
| `!` after `getElementById` | TypeScript non-null assertion; no runtime guarantee |
| `...init` | Copies object properties; subsequent properties can override them |
| `<T>` on `api<T>` | Generic expected response type; does not validate incoming JSON at runtime |
| `.filter` | Selects matching items |
| `.map` | Transforms items, commonly into JSX rows |
| `.reduce` | Accumulates a total, such as completed audio duration |
| `condition ? a : b` | Selects one of two expressions |
| `condition && element` | Conditionally renders an element |
| `key={m.id}` | Helps React identify items across renders |
| `onClick={() => ...}` | Supplies a callback to run on interaction |
| `value` + `onChange` | Controlled input whose value lives in component state |

**AuthGate:** user `undefined` means still checking, `null` means signed out, and an object means authenticated. It fetches `/me` and `/status`, handles the custom `auth-expired` event, refreshes on window focus, and uses BroadcastChannel to synchronize account changes between same-origin tabs. Broadcasting refreshes browser state; server session checks enforce security.

**Account routes:** the displayed form and URL agree: #login or #register. AuthGate guards popstate/hashchange while signed out, so Back cannot display a private workspace under an old hash. Explicit logout replaces the current entry and discards its pending destination; the next login opens Overview. A protected link encountered during the initial session check, or a page interrupted by expiry, can be remembered only in memory. The same known account can resume it; a different known account starts at Overview. No return URL is stored in localStorage or accepted as an external redirect. Actual API session and ownership checks still protect the data.

**AuthScreen:** renders login/registration, checks password confirmation, sends JSON, clears sensitive fields on success, and displays errors. The decorative bars are deterministic CSS/JS artwork, not an audio waveform or inference visualization.

**App:** holds the real library, health, selected meeting, search/filter, preview visibility and dialogs. Effects refresh server data. `alive` flags ignore stale responses; AbortController additionally aborts the associated fetches on cleanup. In-memory transcript caching speeds reopening. `deletedIds` filters late list/detail responses so deleted meetings do not reappear. Library search is case-insensitive substring matching over title and filename in the browser.

**UploadDialog:** uses a native modal dialog, file input and drag/drop events. It checks size/extension/empty data, optionally derives a title from the filename, sends multipart form data with XHR, and disables duplicate submissions while busy. Upload progress measures transfer, not speech inference.

**MeetingDetail:** chooses queued/processing, failure, or finished content. Search filters saved segment text. Clicking a timestamp assigns `audio.currentTime` and calls `play()`. `onTimeUpdate` records current playback time; the segment whose interval contains it receives the `current` CSS class. Playback failures become user messages.

**Auth race handling:** `version.current` distinguishes older session checks from newer login/logout events. A late response cannot restore a signed-out session in UI state. A transient focus-check network error preserves an already authenticated workspace; a confirmed 401 clears it. Server authorization remains authoritative.

**Workspace navigation:** `workspace.tsx` parses hashes, updates browser history and manages contextual panel depth. Real meetings use `#meetings/<UUID>`; example records use a `record` query in the hash. Browser Back traverses records. Closing a panel returns to the underlying list. Hash routes select UI content and do not grant API access.

**Remembered views:** WorkspaceProvider owns a Map; `useViewState` retains decision filters, task board mode, graph choices and tabs across page navigation. This is account-lifetime memory, not database persistence or localStorage. App is keyed by user ID and unmounts on sign-out.

**CommandMenu and RecordDrawer:** Ctrl+K searches loaded meeting titles, page names and labelled sample decisions/tasks. It does not search every transcript semantically. The native modal side panel links example decision → task → example meeting while preserving the underlying page.

**ProjectScreen:** selects the proposal pages. Overview combines real meeting counts/recent recordings with clearly identified examples. Decisions, tasks, graph, alerts, review, speaker mapping, invitations and text import are interface previews. SVG graph selection/zoom is working interaction over fixed fixtures, not computed dependency propagation. Preview forms have no project API writes.

**Deletion UI:** library trash and meeting-page Delete open DeleteMeetingDialog. Cancel is initially focused. Duplicate confirmation is disabled while busy, errors remain visible, and successful 204 clears the row/cache and restores the library if needed. The generic API helper handles 204 without trying to parse absent JSON.

**Styles:** styles.css supplies the original workspace/transcript components; auth.css styles account screens; project.css styles proposal screens; workspace.css refines shell, panels, responsiveness and deletion. Explain CSS cascade and specificity when later rules override earlier declarations. CSS never enforces ownership.

**Branding:** BrandLogo in brand.tsx displays the approved transparent PNG through an SVG viewport that frames its margins. Its light variant uses a CSS filter on dark account/sidebar surfaces. BrandMark uses the matching D/path SVG favicon for account loading. This is presentation code, not an audio waveform or inference result.

## 10. Every source/config file and its responsibility

Open the source companion for exact source lines. It deliberately excludes private runtime data, third-party package source, model binaries, binary artwork and generated bundles. Blank lines and delimiters are also retained. Lockfile entries describe dependency resolution, not hand-written algorithms.

| File | Responsibility |
|---|---|
| `AGENTS.md` | Project constraints for contributors; not executed |
| `README.md` | Setup, use, configuration, testing and limitations |
| `.gitignore` | Excludes private data, environments, caches, builds and logs |
| `setup.ps1` | Creates venv if absent, installs locked Python dependencies, runs npm ci/build, explicitly downloads model |
| `start.ps1` | Checks prerequisites/port, starts hidden worker, runs loopback API, stops worker on exit |
| `backend/app/__init__.py` | Empty Python package marker |
| `backend/app/config.py` | Resolves root/data directory, model/device/precision, upload/duration/extension limits; creates directories |
| `backend/app/auth.py` | Credential models, password KDF, setup claim, throttling, accounts and sessions |
| `backend/app/store.py` | Schema/migration, transaction helper, meeting CRUD-like operations, queue and heartbeat |
| `backend/app/main.py` | App factory, middleware, auth and meeting HTTP endpoints, exports and static frontend mount |
| `backend/app/transcription.py` | Bounded decoding/resampling and local model wrapper |
| `backend/app/worker.py` | Single-worker lock, restart recovery, heartbeat thread, job loop and error handling |
| `backend/app/cleanup.py` | UUID-validated deletion of only the source and normalized WAV; durable retry after file locks |
| `backend/requirements.txt` | Direct dependency ranges, including development/test packages |
| `backend/requirements-lock.txt` | Exact dependency snapshot used by setup; transitive packages included |
| `backend/tests/test_api.py` | Upload, persistence, queue, stubbed processing, export, failures, timestamp and WER tests |
| `backend/tests/test_auth.py` | Accounts, sessions, migration, owner isolation, request protections and throttling tests |
| `backend/tests/test_delete.py` | Owner/write checks, deletion states, worker cancellation races and cleanup across restart |
| `frontend/package.json` | npm scripts and dependency declarations |
| `frontend/package-lock.json` | Machine-generated exact npm dependency graph, integrity and resolution metadata |
| `frontend/index.html` | HTML entry shell, viewport, title, favicon and module entry |
| `frontend/public/favicon.svg` | Forest-green tile with white D/path/nodes vector mark, also used during account loading |
| `frontend/public/brand/decisiontrail-logo.png` | Approved transparent wordmark artwork, identical to the original in docs/branding |
| `frontend/vite.config.ts` | React plugin and `/api` development proxy |
| `frontend/tsconfig.json` | Strict TypeScript checks, modern browser libs, JSX handling, no compiler emission |
| `frontend/playwright.config.ts` | Edge, one test worker, isolated server URL, viewport and timeout |
| `frontend/src/main.tsx` | App/library/upload/detail/help components and React entry point |
| `frontend/src/auth.tsx` | Auth gate, cross-tab account synchronization and forms |
| `frontend/src/brand.tsx` | Reusable approved wordmark and loading mark; SVG viewport frames the original PNG |
| `frontend/src/brand.css` | Responsive logo sizing and white treatment on dark surfaces |
| `frontend/src/workspace.tsx` | Hash routes, browser history, shared actions and memory for view choices |
| `frontend/src/workspace-ui.tsx` | Ctrl+K command menu and contextual record drawer |
| `frontend/src/project-data.ts` | Types, navigation and isolated illustrative decision/task/history fixtures |
| `frontend/src/project-ui.tsx` | Proposal pages and disabled preview forms; no project intelligence backend |
| `frontend/src/project.css` | Proposal screen, table, graph, board and form styling |
| `frontend/src/workspace.css` | Final shell/layout refinements, mobile navigation, dialogs and deletion feedback |
| `frontend/src/styles.css` | Workspace layout, components, modal, transcript, responsive rules and reduced motion |
| `frontend/src/auth.css` | Account screen layout and responsive account controls |
| `frontend/tests/workflow.spec.ts` | Browser registration, real upload/inference, playback, TXT download, history, logout/login and mobile checks |
| `frontend/tests/z-workspace.spec.ts` | Proposal preview boundaries, disabled saving and mobile page checks |
| `frontend/tests/zz-experience.spec.ts` | Connected records, Back, view memory, Ctrl+K and idle polling observation |
| `frontend/tests/auth-routing.spec.ts` | Real local auth routing, signed-out history guards, interrupted routes, different accounts, cross-tab logout and a deliberately delayed identity response |
| `scripts/download_model.py` | Explicit local model acquisition; disables Xet/telemetry defaults for that process |
| `scripts/evaluate.py` | Normalized word edit distance divided by reference word count |
| `scripts/build_study_companion.py` | Rebuild/check this revision's frozen HTML source snapshot; preparation tooling only |
| `docs/STATUS.md` | Recorded implementation/validation state |
| `docs/MIDTERM_DEMO.md` | Demo procedure, public fixture setup and evaluation guidance |
| `docs/ROADMAP.md` | Later speaker, extraction, lifecycle and graph milestones |
| `docs/MIDTERM_STUDY_GUIDE.md` | This explanation and presentation preparation |
| `docs/MIDTERM_SOURCE_COMPANION.html` | Numbered source snapshot with study notes; generated documentation, not application code |

Generated/runtime locations: `.venv` contains Python interpreter/packages; `frontend/node_modules` contains npm packages; `frontend/dist` contains browser build assets; `data/decisiontrail.db` stores private records; `data/uploads` stores original bytes; `data/audio` stores normalized WAV; `data/models` caches weights; `data/worker.lock` coordinates workers; the initial `data/owner-setup-code.txt` is consumed after first registration; `work` contains logs/test artifacts. SQLite WAL/SHM sidecars may exist while the database is active. Do not commit these or reveal setup codes during a presentation.

## 11. Tests and evaluation: what is actually proved

`docs/STATUS.md` records **29 passing backend cases, all seven browser workflows passing, and a passing TypeScript/Vite build** after the authentication-route fix. Earlier entries with 22 backend cases or three browser workflows describe earlier revisions. Backend processing tests use fake speech engines but real WAV decoding. Text returned by a test engine is a controlled fixture, not a real recognition result.

The status document separately records actual local inference on an approximately 11-second public speech fixture; an initial run took 9.05 seconds. This verifies an integrated path, not meeting accuracy. The audio browser workflow covers recognized text, playback, TXT export, history, authentication and deletion, including cancel/confirm and an old deleted URL. Other workflows exercise previews without project writes, navigation and mobile layout. A 6.5-second idle observation supports absence of the former 2.5-second library refresh in that window; it does not prove zero requests indefinitely. Tests do not comprehensively benchmark SRT usability or recognition quality.

The latest account-route regression tests use real local account/session endpoints, with one deliberately delayed identity response to exercise the stale-response guard. The existing audio workflow separately reran real local inference. Source-generator and reader checks are a different validation category, covering the documentation rather than model behavior. Do not convert a passing workflow into a representative accuracy claim or assume results transfer to a new machine/model.

### Word error rate

```text
WER = (substitutions + deletions + insertions) / number of reference words
```

Reference: “we will ship friday”; hypothesis: “we ship friday”. One deletion / four reference words = 25% WER. WER may exceed 100% if there are many insertions. Do not call `100 - WER` a universal accuracy score.

`evaluate.py` lowercases text and extracts word/apostrophe tokens, then uses dynamic programming. `row[j]` represents an edit-distance subproblem. For each new word pair, it takes the minimum of insertion, deletion and substitution/match costs. It stores only previous/current rows: O(reference_words * hypothesis_words) time and O(hypothesis_words) memory. An empty reference is rejected. Provide plain text without export title or timestamps, otherwise those extra tokens distort the metric.

### Evaluation plan to carry out before claiming accuracy

Use consented/public recordings with manually checked reference transcripts: clean speech, multiple speakers, and noisy speech, including accents and terminology relevant to your users. Keep a fixed test set and report settings. Measure WER, audio duration, processing duration, real-time factor, and preferably peak memory. Inspect names, dates, numbers, overlap and silence errors. Separate first-job cold model loading from later warm runs.

```text
Real-time factor (RTF) = processing seconds / audio seconds
RTF < 1 means faster than the recording's duration for that measured run.
```

Using the historical rounded fixture duration gives approximately `9.05 / 11 = 0.82`, but that is only an illustration from a short smoke test and is not a meeting throughput claim. `processing_seconds` begins before normalization and includes loading when necessary; it excludes queue waiting and upload time.

| Recording | Condition | Duration | Model/device | Processing | RTF | Reference words | WER | Main errors |
|---|---|---|---|---|---|---|---|---|
| A | Clean speech | To measure | base.en / CPU INT8 | To measure | To calculate | To count | To measure | To inspect |
| B | Multiple speakers | To measure | Same settings | To measure | To calculate | To count | To measure | To inspect |
| C | Background noise | To measure | Same settings | To measure | To calculate | To count | To measure | To inspect |

## 12. Presentation sequence and speaker notes

Adapt timing to the department's slot; this is an approximately 8–10 minute sequence.

1. **Problem and motivation, 45 seconds.** Meetings contain evidence but manually recovering what was said is slow. The broader objective is traceable decisions across meetings.
2. **Scope, 45 seconds.** Show implemented/future boundaries. Midterm delivers the recording-to-evidence foundation.
3. **Architecture, 60 seconds.** Draw browser -> API -> SQLite -> worker -> local model, then result back to browser. Explain why the worker is separate.
4. **Stack and model, 60 seconds.** Name React/TypeScript, FastAPI, SQLite, Whisper base.en via faster-whisper/CTranslate2, CPU INT8. Explain pretrained inference.
5. **Demo, 2–3 minutes.** Sign in, upload a short English recording, explain queued/processing, open completed segments, search, click a timestamp, download, refresh library.
6. **Engineering quality, 60 seconds.** Show account ownership and deletion confirmation on a disposable recording. Explain recovery and preservation of audio until explicit deletion.
7. **Evaluation, 60 seconds.** Distinguish stubbed backend tests, real-inference smoke test and pending representative WER study.
8. **Limitations and next milestone, 45 seconds.** English, CPU latency, no speakers/decisions yet; next add speaker/transcript quality while retaining provenance.

Do not read source line-by-line during the presentation. Use the source companion for viva questions and demonstrate a small number of important functions confidently.

### Demo checklist

- Start the application and confirm the worker indicator. This heartbeat indicates a recently running worker, not proof that a model is loaded or that inference cannot hang.
- Have model weights downloaded and a short recording already tested on the demonstration machine.
- Prepare a longer completed example and explicitly call it preprocessed.
- Keep an honest fallback: if inference fails, show queued state, the error/retry path and the preprocessed example; do not imply fresh inference succeeded.
- Keep credentials, setup codes, unrelated recordings and private logs off the projector.
- Use the same hostname consistently; `localhost` and `127.0.0.1` have distinct browser cookie origins.
- Demonstrate persistence with refresh/relogin. Restart recovery can be explained from code without risking the live demo.

## 13. Panel questions with defensible answers

**1. What is your contribution if Whisper already exists?** We integrate a local, persistent and access-controlled evidence workflow: ingestion, bounded normalization, durable processing, timestamped review, playback and exports. We do not claim to have invented ASR. The later research contribution must be demonstrated through decision lifecycle methods and evaluation; it is not established by this midterm pipeline alone.

**2. Why is it called DecisionTrail if it does not extract decisions yet?** This is the first milestone of a two-semester system. Reliable timestamped evidence is a prerequisite for linking later decisions back to what was actually said.

**3. Did you train your model?** No. We use pretrained English Whisper weights for inference. Training and future fine-tuning experiments are separate work.

**4. Why base.en?** It is the default CPU-oriented starting point chosen for resource practicality. We still need controlled comparisons on representative meetings before claiming it is optimal.

**5. Why not use the largest model?** Larger models can require more memory and processing time. We would compare quality, latency and resource use on the target hardware.

**6. Is faster-whisper a cloud API?** No. We instantiate a local model and pass a local waveform. Setup downloads weights explicitly; inference requires local files.

**7. Does your project use ChatGPT to transcribe?** No hosted transcription or LLM call appears in the runtime pipeline. The application uses local speech inference.

**8. What does INT8 do?** It uses quantized computation to reduce resource needs. It is a precision/runtime choice, not a smaller recording file or a change in language support. Any quality tradeoff needs measurement.

**9. Does VAD recognize speakers?** No. It detects speech activity. Diarization answers who spoke when and is future work.

**10. Why English only?** It bounds the current milestone and matches the default English-only model and fixed `language='en'`. Urdu/code-switching quality is not a supported claim.

**11. What accuracy did you achieve?** We have recorded a successful real-inference smoke test, but no representative meeting WER results in the repository. We should report measured results from a defined test set before claiming accuracy.

**12. What if several people speak at once?** Overlap can reduce transcription quality, and we do not separate speakers. This is a limitation to evaluate.

**13. Is it real-time transcription?** No. It is asynchronous processing of uploaded recordings. A short run completing faster than its duration does not turn it into a streaming system.

**14. What happens when the browser closes?** The separate worker continues accepted jobs while the application processes remain running. Results are saved for later retrieval.

**15. What happens on power loss?** Persisted jobs remain. On restart, processing jobs return to queued and are processed again. We do not claim segment-level checkpointing or atomicity between filesystem and database writes.

**16. Why use a background worker?** CPU-heavy inference should not occupy an upload request for minutes. The API accepts the upload and lets users poll persistent state while the worker processes it.

**17. Why not Celery and Redis?** A single local worker and SQLite queue meet this milestone with fewer services. Distributed execution would require a different concurrency/recovery design.

**18. Can two jobs run at once?** They can queue, but this worker processes one at a time. A file lock prevents another worker for the same data directory.

**19. How is duplicate claiming avoided?** Selection and status change share a `BEGIN IMMEDIATE` transaction. The separate file lock additionally enforces the single-worker deployment.

**20. Why SQLite?** It provides local persistence and transactions without a separate server. It is deliberate for this prototype. PostgreSQL migration requires adapting Store and authentication SQL, not merely changing a connection string.

**21. Where is audio stored?** Original bytes are stored under a server-generated UUID in uploads; normalized WAV is in audio. SQLite stores metadata and JSON segments.

**22. How do you prevent one account reading another meeting?** Lists filter by user ID, and details/retry/audio/export/delete call a shared lookup that compares the saved owner to the authenticated user. Delete also rechecks ownership inside its transaction. Hiding UI buttons alone would not be sufficient.

**23. Are passwords encrypted?** They are salted and hashed with PBKDF2, not reversibly encrypted. Verification derives a key and compares it.

**24. Why not use JWT?** Opaque server-side sessions suit this local application and support straightforward revocation. The database stores token hashes and expiry.

**25. Why does the first account need a setup code?** Existing unowned recordings must not be claimed by an arbitrary first visitor. Possession of the local one-time code authorizes the first claim.

**26. Are recordings encrypted?** No. Application accounts isolate API access, but storage and backups remain unencrypted. This is not a public deployment or encrypted vault.

**27. What is CSRF protection here?** Write requests require the custom header and reject an untrusted supplied Origin; SameSite cookies add protection. The header is not the authentication credential.

**28. Can a filename such as ../../secret overwrite files?** Storage paths use a fresh server-generated UUID, not the submitted filename. The displayed filename is stripped to its last component.

**29. How do you enforce duration?** We count decoded samples after resampling and stop beyond 3600 * 16000 samples. Compressed file size is not a reliable duration limit.

**30. Why preserve original audio after normalization?** It preserves source evidence and supports future reprocessing. Normalization may change channel structure and representation.

**31. How does clicking a timestamp work?** We set the browser audio element's currentTime to the segment start and call play. We do not run the model again.

**32. Are timestamps perfectly accurate?** No. They are model segment estimates. Three-decimal storage is not proof of millisecond accuracy.

**33. What does 100% upload mean?** Transfer finished. Transcription has its own queue/stage/progress and finishes later.

**34. How do you handle no speech?** Empty recognized segments can be a completed job with “No speech detected.” Corrupt audio is a failure with a retry path.

**35. How do you test without constantly running the model?** Backend tests substitute controlled engines to isolate application behavior. A separate browser test uses the actual local model. These prove different things.

**36. Is search AI-powered?** Current library/transcript search is case-insensitive substring filtering. Semantic retrieval is future work.

**37. What is the computational complexity of WER?** Dynamic programming takes O(NM) time for N reference and M hypothesis words, using O(M) memory with two rows.

**38. Can WER exceed 100%?** Yes, especially with many inserted words. It is normalized edit distance, not a bounded percentage of correct words.

**39. What are your main scaling limitations?** One worker, local model memory, SQLite writer serialization, no pagination/quotas, JSON transcript storage and browser-side filtering. These are acceptable constraints for the current bounded local milestone, not a scalable deployment claim.

**40. What would you improve next?** First evaluate representative audio, then add speaker/transcript quality features and correction provenance. Later build local structured extraction with evidence spans, cross-meeting linking and lifecycle evaluation.

**41. How will you prevent an AI decision from becoming an unsupported claim?** Planned extraction should retain links to source meeting, utterance and timestamp evidence, with verification and human review. That policy is a roadmap requirement, not functionality currently delivered.

**42. What is the difference between a task and a decision?** A decision is a chosen course of action; a task is work to implement or support it. Completing a task does not automatically prove the associated decision is completed or still valid.

**43. Which code would you show us?** `upload` in main.py, `claim` in store.py, `process_job` in worker.py, `normalize_audio` and `WhisperEngine.transcribe`, `find` for authorization, and `MeetingDetail` for timestamp playback.

**44. What if the worker indicator is green but transcription does not progress?** The indicator checks a recent heartbeat from a separate thread. It does not guarantee model readiness, valid weights or useful progress. We inspect job errors and worker logs.

**45. Did you use AI assistance to develop it?** Answer honestly according to your actual process and department policy. Distinguish tools that assisted development from models used inside the running application. Demonstrate ownership by explaining design choices, tests, limitations and code behavior; do not claim authorship or validation you did not perform.

**46. Does deleting an active job instantly stop the CPU?** No. The row disappears immediately, but the worker stops at a progress/processing checkpoint. Native decoding/model work may continue until that point. Cleanup is deferred to avoid racing a decoder or an open Windows handle.

**47. How can deleted recordings stay deleted after a restart?** Store.delete atomically adds a pending cleanup UUID and deletes the meeting row. The worker retries pending files between jobs and after restart. recover only requeues rows that still exist, and updates cannot insert deleted rows.

**48. Is deletion secure erasure?** No. It removes application records and the two audio paths, eventually if locked. It does not sanitize disk/SQLite free pages, remove independent backups, or revoke downloaded exports.

**49. Is the graph being calculated from my upload?** No. It is a labelled illustration from project-data.ts. The graph backend and extraction/linking/status inference have not been built yet.

**50. Why can I type in a task form but not save?** The complete UI illustrates the target workflow; persistence and authorization for tasks require a later milestone. Disabled saving prevents a preview being mistaken for a delivered feature.

**51. Why does the workspace feel faster now?** Reopening uses an in-memory detail cache; idle polling slows; unchanged data keeps the previous state object; contextual panels and remembered views avoid losing navigation context. These are design choices, not measured universal latency guarantees.

**52. What is the difference between the two state machines?** queued/processing/completed/failed are implemented transcription job states. The seven decision lifecycle states belong to the future reasoning system. A completed transcript does not mean every decision is Completed.

**53. What remains for the research evaluation?** Representative ASR WER; extraction, link and status metrics; evidence annotation; scenario-separated datasets; retrieval-versus-verification, typed-versus-ASR and prompted-versus-fine-tuned/classifier comparisons; and the proposal's usability evaluation. A successful UI test cannot replace these experiments.

## 14. Your preparation sequence

**First pass:** rehearse the opening, implemented/future table and architecture. Explain one upload all the way to playback without source open.

**Second pass:** study config -> store -> transcription -> worker -> cleanup -> main -> auth in the source companion. Explain why each function exists and what failure it handles.

**Third pass:** study frontend auth -> App -> UploadDialog -> MeetingDetail -> DeleteMeetingDialog -> workspace -> workspace-ui -> project-data/project-ui; then scripts, tests, configuration and CSS. For CSS, learn selector, property and responsive behavior rather than memorizing color hex values.

**Fourth pass:** rehearse the demo and answer the panel questions aloud. If you cannot answer a question, reopen the exact function and trace an example.

**Before claiming results:** complete the evaluation table with actual measurements. A statement such as “we have implemented the evaluation helper and still need representative meeting results” is stronger than an unsupported accuracy percentage.

### Ten facts to memorize

1. Current scope: local English recording-to-transcript evidence pipeline.
2. React/TypeScript -> FastAPI -> SQLite -> separate worker.
3. Whisper base.en via faster-whisper/CTranslate2; CPU INT8 by default.
4. No training, decision LLM or speaker diarization implemented.
5. Input limits: 100 MiB as coded, 60 minutes decoded duration.
6. Normalized audio: mono, 16 kHz, 16-bit PCM WAV.
7. Queue survives restarts; interrupted jobs restart inference.
8. Session authentication plus owner checks; storage is not encrypted.
9. Stubbed API tests and real inference smoke tests are different evidence.
10. WER needs reference transcripts; representative meeting accuracy remains to be measured.

## 15. Line-by-line code preparation

### Use the companion

Open `docs/MIDTERM_SOURCE_COMPANION.html` in a browser. It is a self-contained source reader, so reading it does not require the application, an account or internet. Select a file, search within its code/notes, jump to a physical line, or use the function index. A line link includes the file and line. The six study paths connect sign-in, upload, deletion, navigation, preview boundaries and evaluation across files. Long physical JSX/CSS lines expand without changing their original numbering. CSS notes break the line into selector/declaration groups. Paging shows 60 matching lines at a time; Print this file prints the current file's filtered lines.

The source text is exact for its snapshot. Function-purpose notes are curated; grammar and CSS notes are generated aids. Explain continuation lines as a complete statement rather than treating every physical line as an independent operation. Notes do not replace reading the code or proving behavior through tests.

To rebuild after an edit, use the project Python environment from the repository root. Node.js and `frontend/node_modules/typescript` must be available (normal setup installs them). The generator uses Python/TypeScript syntax trees to locate actual function boundaries and reads only an explicit source allowlist. It does not import/start FastAPI, inspect accounts, open a database or download models.

```powershell
.\.venv\Scripts\python.exe scripts\build_study_companion.py
.\.venv\Scripts\python.exe scripts\build_study_companion.py --check
```

The check compares the file inventory, byte hashes, physical source lines, notes and template with the saved HTML. If stale, rebuild and review the changed explanations. A matching snapshot is not a backend test or an inference result. The generator/template are preparation tools outside the application snapshot; their source remains in `scripts/` for review.

### For every statement, answer four questions

1. What data is read, and what type/value could it contain?
2. What value, state, database row, file or HTTP response changes?
3. Which caller uses the result, and what happens on failure?
4. Which invariant does this protect: ownership, bounded input, queue durability, local inference, evidence provenance or clear UI feedback?

For an import, identify its role and caller. For an `if`, trace both branches. For a loop, trace one iteration and its termination. For a SQL query, name the table, predicate, bound parameters and transaction. For an effect, name the trigger and cleanup. For JSX, identify the data source, condition and event callback. For CSS, explain the selector and visual effect; security is enforced in the backend.

### Backend reading order and likely follow-ups

| Stop in the source | Explain without reading a prepared sentence | Panel follow-up |
|---|---|---|
| config.py: module constants, prepare_data | Defaults come from environment; directories are created but model download is explicit | Does changing MODEL alter an already queued job? No: its row retains its model |
| store.py: connection | Yield one connection, commit/rollback/close | Why a context manager instead of leaving connections open? |
| store.py: create/get/list/record | A row stores JSON segments; library omits segments; get is internal and not owner-aware | Where is authorization actually enforced? main.find |
| store.py: update | Allowlist column names before string interpolation; bind data values | Why cannot a late update recreate a deleted row? SQL UPDATE is not INSERT |
| store.py: claim/recover/retry | Atomic claim; restart requeues; retry only failed | Is inference exactly once? No; interrupted work restarts |
| transcription.py: normalize_audio/write_frames | First audio stream → resampled frames → counted PCM bytes | Why flush resampler? Why count samples rather than trust duration metadata? |
| transcription.py: transcribe | Lazy model reuse, local-only weights, float waveform, generator iteration | Does calling transcribe mean all segments already exist? No; iteration performs inference work |
| worker.py: process_job | Normalize, report progress, infer, save completed result, handle failures | Does silence mean failure? No; zero speech can complete |
| worker.py: main | File lock, restart recovery, heartbeat thread, sequential jobs | Can heartbeat prove model readiness? No |
| auth.py: request schemas/hash verification | Registration and login validation differ; expensive salted password derivation | Why fast hashing for random session tokens but PBKDF2 for passwords? |
| auth.py: register/new_session/current_user | First-owner proof and legacy claim; hashed revocable sessions | Is email verified or disk encrypted? Neither |
| main.py: middleware/require_user/find | Write-origin protection, identity, then per-record ownership | Why 404 for another owner's ID? Avoid exposing its existence through this endpoint |
| main.py: upload | Multipart chunks, fresh UUID, limit/error cleanup, queued 202 | Can an allowed extension contain corrupt audio? Yes; decoding may fail later |
| main.py: audio/export/timestamp | Owner checks, completed guard, saved WAV and segments | Does TXT export transcribe again? No |
| main.py + store.py: delete | Authorization then atomic cleanup marker/row removal, empty 204 | What if delete races with claim? Shared write transaction ordering determines previous status |
| cleanup.py: both functions | Two paths, idempotent missing-file handling, durable retry | Why avoid cleanup racing a processing decoder? It may still create/open its WAV |
| tests/test_delete.py | Controlled thread events expose deletion races; monkeypatch simulates a lock | Are those transcript outputs genuine ASR? No, these are stub engines |
| scripts/evaluate.py: wer | Two DP rows; match/substitution/insertion/deletion recurrence | Work one small example and explain WER > 100% |

### Trace deletion completely

1. Library trash or meeting Delete selects a meeting for the confirmation dialog. Cancel closes it without an API write; confirm waits with a busy guard.
2. The API helper sends DELETE with the same session cookie/write header as other actions. Middleware, require_user and find apply existing access checks.
3. Store.delete begins an immediate transaction, rechecks the row's owner, saves its UUID in pending_deletions and removes its metadata/segments. It returns the previous job status.
4. If previously queued/completed/failed, the API attempts file cleanup immediately. A previously processing job is deferred so cleanup cannot race its decoder. A concurrently claimed job is seen as processing because claim/delete serialize.
5. The response is 204 with no body. The browser removes the row and cached transcript, records the deleted ID against stale responses and returns from a selected deleted meeting to the library.
6. The worker checks row existence before/after decoding, in progress callbacks and after model return. JobDeleted is a cancellation outcome. Late SQL updates affect no removed row; they never insert it again.
7. Finally/between jobs/after restart, cleanup retries source and WAV unlinking. A missing path is fine; an OSError keeps the pending entry. Only after both removals succeed is that entry removed.
8. Independent exports/backups remain. There is no restore feature, no promise of immediate native model interruption and no forensic disk erasure.

The workflow is deliberately different from future **Cancel decision**: a cancelled decision must retain its evidence/history under the proposal. Future extracted-record deletion/retention rules will need their own design when those records are implemented.

### Frontend reading order and likely follow-ups

| Stop in the source | Explain | Follow the connection |
|---|---|---|
| auth.tsx: AuthGate | undefined/null/User, latest-request version, focus and BroadcastChannel | Successful identity renders App keyed by user.id |
| auth.tsx: route helpers/guard | Explicit login/register URLs, history correction and in-memory return route | Explicit logout clears return state; a different known account starts at Overview |
| main.tsx: types, api, App state | Types are compile-time; 401 event; special-case 204; refs versus state | Trace one meeting from list metadata into full detail/cache |
| App library effect | Concurrent health/list requests, equality check, 2.5/30-second delay, hidden pause, abort cleanup | Contrast with selected-job 1.5-second detail refresh |
| UploadDialog | choose/submit, FormData, XHR callbacks, client checks and backend revalidation | onUploaded inserts queued row, closes dialog and opens meeting route |
| MeetingDetail | Pending/failed/completed branches, retry, text search, audio ref and seek | Saved segment.start becomes audio.currentTime |
| DeleteMeetingDialog and confirm callback | Native modal, Cancel autofocus, busy/error handling, cache eviction | Empty 204 succeeds; old deleted URL safely returns to library |
| workspace.tsx | parseLocation, go, closePanel, provider Map, useViewState | Route/history navigation versus data persistence |
| workspace-ui.tsx | CommandMenu filtering and RecordDrawer links | Example source conversation is not a real recording |
| project-data.ts | Authored records and status/type unions | Where sample graph/history text originates |
| project-ui.tsx | ProjectScreen dispatch, preview labels, forms with disabled Save | No extraction/task/invitation/status API calls exist |
| CSS files | Cascade, flex/grid, responsive layouts and focus/disabled styles | A hidden button cannot enforce backend access |

### Code exercises to rehearse aloud

Use these as paper traces or isolated tests; do not alter confidential data during practice.

1. Upload a 0-byte file, unsupported extension and corrupt WAV: distinguish immediate validation errors from later decoding failure.
2. Trace a failed row through retry. Name the reset fields and explain why completed jobs cannot retry through that endpoint.
3. Trace another account's request to details, audio, export and delete. Identify the shared guard and repeated transactional delete check.
4. Delete after the worker claims a job but before decoding; then delete after inference returns. Find both cancellation checkpoints in source.
5. Close the browser while a job runs; then stop/restart the worker. Explain the different consequences.
6. Open D-001 → linked task → sample source meeting, press Back, then Close. Explain history depth and remembered filters.
7. Sign out while a session check is pending. Explain why an old response cannot restore that workspace.
8. Explain why 100% upload, 100% transcription and a proposed Completed decision are three different concepts.
9. For a two-word reference and four unrelated hypothesis words, work the edit-distance recurrence and explain a result above 100%.
10. Find local_files_only, owner_id, BEGIN IMMEDIATE, deletedIds and useViewState using companion search. State the invariant each protects.

### Five revision sessions

| Session | Focus | Completion check |
|---|---|---|
| 1 | Proposal, current/future boundary, stack and architecture | Deliver the opening and draw the pipeline from memory |
| 2 | Store, normalization, ASR and worker | Trace queued → completed and one failure without skipping persistence |
| 3 | Authentication, ownership and deletion | Explain account isolation plus the full eight-step deletion trace |
| 4 | React, routes, previews, scripts and tests | Follow event → state/API → render, and identify every example-data boundary |
| 5 | Timed demo and viva | Answer the questions aloud; report only measured validation/evaluation results |

If time is short, prioritize the implemented pipeline, authorization, deletion and honest evaluation boundary. Read lockfile metadata and decorative CSS after you can explain the handwritten processing code. Keep the companion ready for an exact line question during practice, but present the product workflow during the exam.
