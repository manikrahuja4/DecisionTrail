# DecisionTrail

DecisionTrail is a system for **cross-meeting decision status tracking with explainable evidence**. The complete project follows decisions, owners, deadlines, tasks and dependencies across later meetings, retaining the source sentence behind each status change. All inference on confidential meeting content stays local.

The working application provides audio upload, local English transcription, TXT/SRT transcript import, saved meeting history, timestamped playback and transcript downloads, plus local account access. Meeting-level Decisions and Tasks tabs support evidence-linked records. Completed meetings also have persistent speaker naming/merge controls for diarized labels and a local LLM extraction action that returns evidence-checked decision, task and dependency drafts for human review. Diarization and extraction require separately installed local runtimes and model weights; neither silently falls back to hosted inference. Global project-wide tracking, lifecycle updates, graph reasoning, alerts and review remain labelled previews.

The workspace provides direct record panels, linked example decision/task/meeting context, browser Back navigation, and Ctrl+K search over loaded records and pages. Meeting links can be reopened from their URL; filters and view choices stay in memory while the account is signed in. Background refresh slows to 30 seconds when idle and resumes more frequently for queued/processing work; private UI caches clear when the signed-in workspace unmounts.

The account screens and sidebar use the approved DecisionTrail logo, with a matching D/path favicon and loading mark. Artwork and implementation notes are in [docs/branding](docs/branding/logo-design.md).

Account pages have explicit `#login` and `#register` URLs. Signing out replaces the workspace URL with `#login`; browser history cannot reopen a private workspace while signed out. A successful login after explicit logout opens Overview. A protected link opened before login, or a page interrupted by session expiry, can resume through an in-memory return route; a known different account starts at Overview. Reloading the login page discards that in-memory return route. Server sessions and ownership checks remain authoritative.

For development in a new chat, read [the complete project specification](docs/PROJECT_SPEC.md), [UI implementation boundaries](docs/UI_SCOPE.md), [current status](docs/STATUS.md) and [delivery roadmap](docs/ROADMAP.md), along with `AGENTS.md`. The specification captures the supplied proposal's scope, decision rules, research commitments and evaluation plan.

For midterm preparation, use the [study and viva guide](docs/MIDTERM_STUDY_GUIDE.md), [demo checklist](docs/MIDTERM_DEMO.md) and [line-by-line code companion](docs/MIDTERM_SOURCE_COMPANION.html). Open the HTML companion in a browser for source search, function navigation and guided traces. After changing code, rebuild it with `.\.venv\Scripts\python.exe scripts\build_study_companion.py`; use `--check` to detect a stale snapshot. Rebuilding requires Node.js and the installed frontend TypeScript package.

## Run on this machine

From PowerShell in `D:\DecisionTrail`:

```powershell
.\start.ps1
```

Open http://127.0.0.1:8000 and keep the terminal open. Ctrl+C stops the API and its worker. If PowerShell blocks the script, use a process-only execution policy for this reviewed local script: `powershell -ExecutionPolicy Bypass -File .\start.ps1`.

On first launch, create your account using the one-time code in `data/owner-setup-code.txt`. Read it locally with `Get-Content .\data\owner-setup-code.txt`; do not share it. The code holder receives the existing meeting library. The code is consumed after registration. Subsequent accounts have their own empty libraries. Use the same browser hostname consistently (`127.0.0.1` and `localhost` have separate cookies).

## Set up another machine

Install Python 3.12, Node.js 22.12+ (Node 24 and 26 also work) and the Microsoft Visual C++ Redistributable x64 (`winget install Microsoft.VCRedist.2015+.x64`; fresh Windows installs lack it and CTranslate2 cannot load without it), then run:

```powershell
.\setup.ps1
.\start.ps1
```

Use `setup.ps1 -Python 'C:\path\to\python.exe'` if Python is not on PATH. Internet is required for initial package/model downloads. The default model is `base.en`, running on an NVIDIA GPU with CUDA and FP16 computation. `setup.ps1` installs the CUDA 12 runtime, cuBLAS and cuDNN 9 into `.venv` from NVIDIA's pip packages (about 1 GB), so only a current NVIDIA driver is needed; a system-wide CUDA 12 installation also works. Use `.\setup.ps1 -CpuOnly` to skip them, then set `WHISPER_DEVICE=cpu`. Audio transcription uses local model files only and makes no hosted transcription calls. Setup downloads the model into `data/models/`. GPU is required by default; there is no automatic CPU fallback.

The current environment was recreated on 10 December 2026 after a Windows reinstall, from Python 3.12.10 installed with the Python install manager (`py install 3.12`). Virtual environments are machine-specific: recreate `.venv` with setup on another machine or if that runtime is removed. Copy the source repository, not the virtual environment.

## Features

- Account registration, sign-in, sign-out.
- Project workspaces: create projects, add registered users by email as Project Manager or Team Member, change roles, remove members or leave. Meetings, decisions and tasks belong to a project and are visible only to its members. Every account starts with a "Personal workspace" project. Switch projects from the sidebar; manage them under Team & access.
- Upload WAV, MP3, M4A, FLAC, OGG, WebM, AAC, or MP4 with audio.
- Maximum uploaded file size: 100 MB. Maximum decoded duration: 60 minutes.
- Saved meeting library with title search and status filters.
- Meeting deletion by a Project Manager from the library or meeting page, with confirmation.
- Durable queue processed by one separate local worker.
- Failed-job retry and recovery of interrupted jobs on worker restart.
- English transcription with timestamped segments and normalized WAV playback.
- Transcript search, timestamp seeking, TXT and SRT downloads.
- Import UTF-8 TXT or SRT transcripts as saved meetings. Existing timestamps are preserved; plain text receives no invented timestamps, and text-only meetings have no audio playback.
- Manual decision records linked to a selected timestamped transcript segment, including owner, deadline and reason.
- Local speaker identification (sherpa-onnx with pyannote segmentation-3.0, CPU) with anonymous labels aligned to Whisper segments; per-label clips, mapping to project members, merges, per-utterance corrections and re-identification are saved per meeting. No voice biometrics are used.
- Local-only Ollama extraction drafts for decisions, owners, deadlines, reasons, tasks and dependencies. Every suggestion cites existing timestamped segment IDs; suggestions are never saved automatically, and no hosted fallback is used.
- Optional decision line step (System Settings → "Decision line model", off by default): before extraction, the fine-tuned `decisiontrail-focused3-ep2` model is asked about every line whether a decision is settled there (`backend/app/decision_lines.py`). Marked lines within 3 lines of each other form one passage; only those passages go to the extraction model, and passages it writes nothing for go to the review queue as possible decisions. Lines it is unsure about (0.4 to 0.5, "Review cut-off") go to the review queue instead; only one decision is kept per passage, and possible decisions that repeat a saved one are left out. It replaces the ONNX detector while set, and takes about 1 second per line on a 4 GB GPU. On 10 untouched AMI test meetings with full decision marking, the marked passages were right 63% of the time and covered 63% of decisions (cut-off 0.5); the decisions written from them have not been scored end to end.
- `scripts/evaluate_tracking.py` scores cross-meeting tracking on the team's scripted meetings (statement-by-statement or one check per decision, any local model).
- `scripts/score_recording.py` scores a processed recording of ours against its `.answer.json` (script aligned to the transcript by words).
- Optional task step (System Settings → "Task model", off by default): after decision extraction, a separate local pass reads each 20-line window for work people are given or promise, checks every item again with one narrow question, and saves the kept ones as To Do tasks with their source line (`backend/app/task_extraction.py`). Choose the fine-tuned `decisiontrail-focused3-ep2` model, exported with `scripts/export_finetuned_to_ollama.ps1`. On 23 untouched AMI test meetings this method found 71% of tasks at 48% precision, measured on the last quarter of each meeting only ([docs/FYP1_RESULTS.md](docs/FYP1_RESULTS.md)).
- Manual tasks scoped to a meeting, with status, due date, description, optional link to a decision from that meeting, and an assignee chosen from project members (or a typed name for someone outside the project). Team Members create tasks and edit tasks assigned to them; Project Managers edit and delete any task. Removing a member keeps their tasks and decisions and flags them for reassignment. Task changes are audited; deleting a task that has history archives it instead (REQ-55).
- Transcript preprocessing (REQ-13): every transcript is mirrored into cleaned utterance windows (fillers removed, original kept, target plus two preceding utterances with speaker and timestamps), served by `GET /api/meetings/{id}/utterances`.
- Decision history and audit: decision creation stores immutable evidence and a history row; owner/deadline corrections keep previous values; Project Managers can read the project audit log.
- Project graph API: Meeting/Decision/Person/Task/Utterance projection with cycle-checked decision dependencies, derived At Risk warnings and a person-impact query; Neo4j schema in `docs/graph/schema.cypher`. See [docs/GRAPH_SCHEMA.md](docs/GRAPH_SCHEMA.md). The graph screen in the UI is still a preview.
- Extraction evaluation tools: `scripts/run_extraction_baseline.py` (prompted local-LLM baseline over the labelled AMI and mock data), `scripts/evaluate_owner_rules.py` (rule-based owner identification, `backend/app/owners.py`), and QLoRA fine-tuning (`scripts/build_finetune_data.py`, `scripts/train_qlora.py`, separate `.venv-train` from `backend/requirements-training.txt`). Results: [docs/EXTRACTION_BASELINE.md](docs/EXTRACTION_BASELINE.md). Every model and method tried, including failures: [docs/EXPERIMENT_LOG.md](docs/EXPERIMENT_LOG.md). Results to quote for FYP-1: [docs/FYP1_RESULTS.md](docs/FYP1_RESULTS.md).
- Export selected completed transcripts as unlabeled, provenance-preserving annotation templates; see the [FYP1 dataset workflow](docs/FYP1_DATASET.md).
- Convert the AMI Meeting Corpus annotations into labelling CSVs (`scripts/convert_ami.py`) and measure inter-annotator agreement (`scripts/annotation_agreement.py`); guideline, scenarios and datasheet are in [docs/dataset/](docs/dataset/).
- Empty-speech and invalid-audio handling.

An upload reaching 100% means it has transferred, not that transcription is finished. During inference, percentage reflects the audio timeline processed; model loading and silence may keep it stationary. GPU speed depends on hardware and recording length.

## Architecture

React/TypeScript/Vite -> FastAPI -> SQLite job and meeting store -> local Python worker -> faster-whisper and local sherpa-onnx speaker diarization (optional pyannote.audio back end). The meeting API can call an explicitly configured Ollama service on loopback for structured extraction drafts. Transcript evidence is retained with stable segment IDs and timestamps; original uploads are preserved.

The API serves the built frontend from `frontend/dist`. No Docker, Redis, PostgreSQL server, or external LLM API is required for this milestone. NVIDIA GPU inference is the default; set `WHISPER_DEVICE=cpu` explicitly only if you intend to run on CPU. SQLite provides local persistence; the persistence boundary is `backend/app/store.py` for later PostgreSQL migration.

The implemented and planned persistence relationships are documented in the
[entity-relationship diagram](docs/ERD.md). The current SQLite diagram is
authoritative for this milestone; the target decision-tracking diagram is
labelled conceptual because those modules remain preview-only.

```
backend/app/       API, persistence, decoding, transcription worker
backend/tests/     Isolated API and processing tests
frontend/src/      Application interface and responsive styles
frontend/tests/    Browser workflow test with real inference
scripts/           Explicit model downloads, WER, extraction evaluation
docs/              Status, demo instructions, and roadmap
data/              Private local recordings, database, models (Git-ignored)
work/              Logs, test samples and screenshots (Git-ignored)
```

## Development

Run these in separate terminals from the project root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
.\.venv\Scripts\python.exe -m backend.app.worker
```

For frontend hot reload, run `npm run dev` inside `frontend/` and open http://127.0.0.1:5173. Vite proxies `/api` to port 8000. To rebuild the UI served by FastAPI, run `npm run build` inside `frontend/` and restart the API if `dist/` did not exist when it started.

## Optional Local Models

The extraction adapter defaults to `http://127.0.0.1:11434` and `qwen2.5:1.5b`. Install Ollama separately, then explicitly download a model:

```powershell
.\scripts\setup_local_llm.ps1
$env:DECISIONTRAIL_OLLAMA_MODEL = 'qwen2.5:1.5b'
.\start.ps1
```

The model must fit available RAM; this environment currently has 7.4 GB total RAM and less than 1 GB free, so local LLM inference has not been run here. `POST /api/meetings/{id}/extract` returns an unavailable error if Ollama or the configured model is missing. Inference is loopback-only, proxies are disabled, and extracted suggestions require human approval.

### Speaker identification (diarization)

`setup.ps1` installs local speaker identification unless run with `-NoSpeakers`. To add it to an existing install:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-diarization.txt
.\.venv\Scripts\python.exe scripts\download_diarization_model.py
.\start.ps1
```

It uses sherpa-onnx on the CPU: pyannote's segmentation-3.0 model exported to ONNX (MIT) plus an English speaker-embedding model (default 3D-Speaker CAM++ trained on VoxCeleb; `--embedding wespeaker-en` or `titanet-small-en` are alternatives). No PyTorch or Hugging Face account is needed. The downloader checks every file against a pinned SHA-256 and installs into `data\models\diarization`, which the worker uses automatically after a restart. The original pyannote.audio pipeline remains available for comparison (`backend\requirements-pyannote.txt`, `.\scripts\download_diarization_model.ps1 -Pyannote`, `DIARIZATION_MODEL_DIR` pointing at its folder); its gated weights need a Hugging Face token, which the script asks for securely and never writes to files.

How it works in the app:

- Speakers are identified after transcription. With the optional "Number of speakers" on upload, each transcript sentence is given its own voice embedding and the sentences are clustered into that many speakers. This catches quick replies ("Sure.", "Fine by me.") that the turn-segmentation model merges into the previous speaker when there is no pause. Sentences under 0.3 s stay unlabelled, and a sentence containing two speakers gets one label, so move it by hand. Without a count, speaker turns are detected first and a distance threshold (`DIARIZATION_THRESHOLD`) decides how many speakers there are; that estimate still finds a few too many (5–10 speakers for 4 in six AMI recordings), so **enter the number of speakers when you know it**.
- Labels are anonymous (`SPEAKER_00`, `SPEAKER_01`…). In the Speakers tab a person plays up to three 5–10 second clips per label and maps it to a project member or a typed name. There is no voice recognition or biometrics.
- Wrongly attributed utterances can be moved to another label, a new label or no speaker; two labels can be merged. Text, timestamps and segment IDs never change.
- "Identify speakers again" re-runs diarization on the stored recording without re-transcribing. It replaces labels, names and corrections for that meeting, after a confirmation.
- If identification fails, the transcript is still saved and the Speakers tab shows the error with a retry. Text imports and meetings without diarization can be labelled by hand.
- Names appear in the transcript, in TXT/SRT exports and in the extraction prompt.

Measure accuracy on AMI with `scripts\evaluate_diarization.py` (DER with a 0.25 s collar and speaker-attribution accuracy; `--whisper base.en` scores the full pipeline). It downloads AMI audio only when given `--download-audio`.

## Configuration

Set environment variables in the terminal before launching:

| Variable | Default | Meaning |
|---|---|---|
| `DECISIONTRAIL_DATA_DIR` | repository `data/` | Database, uploads, normalized audio and model cache |
| `WHISPER_MODEL` | `base.en` | Model name; run the download script for each new model |
| `WHISPER_DEVICE` | `cuda` | Inference device; no automatic CPU fallback |
| `WHISPER_COMPUTE_TYPE` | `float16` | GPU inference precision |
| `DECISIONTRAIL_OLLAMA_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint; only loopback HTTP is accepted |
| `DECISIONTRAIL_OLLAMA_MODEL` | `qwen2.5:1.5b` | Explicitly downloaded local extraction model |
| `DECISIONTRAIL_OLLAMA_TIMEOUT` | `180` | Local extraction request timeout in seconds |
| `DIARIZATION_MODEL_DIR` | `data/models/diarization` if downloaded | Local diarization model folder (sherpa-onnx files or a pyannote pipeline); `off` disables it |
| `DIARIZATION_THRESHOLD` | `0.9` | Clustering distance threshold when the number of speakers is not given; higher finds fewer speakers |
| `DECISIONTRAIL_ORIGIN` | unset | Additional explicitly trusted browser origin, e.g. a local test port |
| `DECISIONTRAIL_SECURE_COOKIE` | `0` | Set to `1` only when serving over HTTPS |

Example for a potentially more accurate but slower model:

```powershell
$env:WHISPER_MODEL = 'small.en'
.\.venv\Scripts\python.exe -m scripts.download_model
.\start.ps1
```

New uploads record the configured model; existing jobs retain their original model. Keep API and worker environment variables consistent. `.env` files are not automatically loaded. Changing the data directory requires downloading models into its cache too.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend
npm run build
npx playwright test
```

Browser tests require an isolated, fresh data directory under `work/`, Microsoft Edge, downloaded model weights, and `work/jfk.wav` (see `docs/MIDTERM_DEMO.md`). Do not run them against your personal library. In the server terminal set `DECISIONTRAIL_DATA_DIR` to that directory, `DECISIONTRAIL_ORIGIN` to `http://127.0.0.1:8001`, and `WHISPER_MODEL` to the absolute path of the downloaded model snapshot. Start uvicorn on port 8001 and a worker with the same data directory in another terminal. In the browser-test terminal set `DECISIONTRAIL_TEST_DATA` to that directory, then run `npx playwright test` inside `frontend/`. Each run creates separate test accounts inside that isolated directory. The audio workflow tests first-account setup when needed, real inference, playback, export, logout and login; the other workflows cover project UI boundaries and connected navigation. API tests use temporary databases and a stub inference engine.

## Data and limitations

This remains a loopback-only application, now with account authentication and project-membership authorization on meeting lists, uploads, details, decisions, tasks, speakers, retry, playback, exports and deletion. Project roles follow SRS BR-1: Project Managers can do everything in their projects; Team Members view data, upload meetings, map speakers on their own uploads, create tasks and edit tasks assigned to them. Adding a member by email confirms whether that email has an account, so the lookup is limited to Project Managers and rate limited. No invitation email is sent; the person must already be registered on this installation. Passwords use individually salted PBKDF2-HMAC-SHA256 (600,000 iterations). Opaque, revocable sessions last 12 hours and use HttpOnly, SameSite=Strict cookies; only session hashes are stored. Write requests require a custom header and trusted origin, login attempts are rate limited, and API responses are not cached.

Do not expose it to the internet or a shared network. Public deployment, HTTPS configuration, email verification, password recovery, account administration, quotas and storage encryption still need implementation. Email is currently a login identifier, not a verified identity. Recordings, transcripts and backups remain unencrypted on disk; someone with filesystem access can read them. Login protects application access, not access by the machine administrator. Use OS disk encryption and protect backups for confidential recordings.

Speaker identification, naming, merging and per-utterance correction are implemented and tested with stub engines and a fake sherpa-onnx module; sherpa-onnx and local Ollama models are installed and have been measured on real AMI audio and transcripts; the measured results and their limits are in [docs/FYP1_RESULTS.md](docs/FYP1_RESULTS.md). The backend tests replace the models with stubs, so they check behaviour, not accuracy. The extraction screen produces drafts only; human review is required. The labelled dataset targets, double annotation, fine-tuning, representative evaluation, project-wide task management, cross-meeting linking, the automatic status engine, alerts and the interactive graph view are still outstanding (the graph API, dependency cycle check and derived-risk projection exist). English is fixed for this milestone. Automatic transcripts and model drafts can be wrong; verify important statements against the recording.

Delete a meeting using its trash icon in the library or Delete on the meeting page. Confirmation removes its stored transcript and record immediately and revokes audio/export access. Source and normalized audio are removed too; processing or locked files are cleaned up once the worker releases them. Pending file cleanup survives restart and is retried by the worker. A long inference operation stops at its next progress checkpoint, not necessarily instantly. Deletion cannot be undone in the app. It does not remove previously downloaded exports or separate backups, and it is not a forensic disk wipe.

Back up `data/` when the app is stopped. Never commit real meeting recordings, transcripts or model weights. See `docs/STATUS.md` for validation results and `docs/ROADMAP.md` for planned increments.

## Troubleshooting

- Worker offline: start with `start.ps1`; inspect `work/worker-error.log`.
- Missing model: run `.\.venv\Scripts\python.exe -m scripts.download_model`, then retry the failed job.
- Invalid recording: export as WAV/MP3, then upload again.
- Port 8000 busy: stop the previous DecisionTrail terminal before starting another instance.
- Slow transcription: use a shorter recording or `tiny.en` after downloading it; check accuracy on your own recordings.
- If the local Codex sandbox cannot access `.git`, inspect its diagnostic log and ownership. Avoid changing broad filesystem permissions.

Implementation references: [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [FastAPI uploads](https://fastapi.tiangolo.com/tutorial/request-files/), [Vite](https://vite.dev/guide/).

For presentation preparation, see the [midterm study and viva guide](docs/MIDTERM_STUDY_GUIDE.md) and [numbered source companion](docs/MIDTERM_SOURCE_COMPANION.html). Open the HTML companion in a browser to select files, search explanations, and jump to source lines. It is a dated source snapshot, not live application documentation.
