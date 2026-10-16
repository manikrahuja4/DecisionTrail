# DecisionTrail

A private meeting transcription workspace. Upload English audio, watch its processing status, review a timestamped transcript, listen to the recording, and export TXT or SRT.

## Run on this machine

From PowerShell in `D:\DecisionTrail`:

```powershell
.\start.ps1
```

Open http://127.0.0.1:8000 and keep the terminal open. Ctrl+C stops the API and its worker. If PowerShell blocks the script, use a process-only execution policy for this reviewed local script: `powershell -ExecutionPolicy Bypass -File .\start.ps1`.

On first launch, create your account using the one-time code in `data/owner-setup-code.txt`. Read it locally with `Get-Content .\data\owner-setup-code.txt`; do not share it. The code holder receives the existing meeting library. The code is consumed after registration. Subsequent accounts have their own empty libraries. Use the same browser hostname consistently (`127.0.0.1` and `localhost` have separate cookies).

## Set up another machine

Install Python 3.12 and Node.js 22.12+ (Node 24 also works), then run:

```powershell
.\setup.ps1
.\start.ps1
```

Use `setup.ps1 -Python 'C:\path\to\python.exe'` if Python is not on PATH. Internet is required for initial package/model downloads. The default model is `base.en`, running on CPU with INT8 computation. Audio transcription uses local model files only and makes no hosted transcription calls. Setup downloads the model into `data/models/`.

The current environment was created using the Codex bundled Python 3.12 runtime. Virtual environments are machine-specific: recreate `.venv` with setup on another machine or if that runtime is removed. Copy the source repository, not the virtual environment.

## Features

- Account registration, sign-in, sign-out, and a private meeting library per account.
- Upload WAV, MP3, M4A, FLAC, OGG, WebM, AAC, or MP4 with audio.
- Maximum uploaded file size: 100 MB. Maximum decoded duration: 60 minutes.
- Saved meeting library with title search and status filters.
- Durable queue processed by one separate local worker.
- Failed-job retry and recovery of interrupted jobs on worker restart.
- English transcription with timestamped segments and normalized WAV playback.
- Transcript search, timestamp seeking, TXT and SRT downloads.
- Empty-speech and invalid-audio handling.

An upload reaching 100% means it has transferred, not that transcription is finished. During inference, percentage reflects the audio timeline processed; model loading and silence may keep it stationary. CPU speed depends on hardware and recording length.

## Architecture

React/TypeScript/Vite -> FastAPI -> SQLite job and meeting store -> local Python worker -> faster-whisper. The worker normalizes audio with PyAV before inference. Original uploads are preserved, and normalized recordings are used for browser playback.

The API serves the built frontend from `frontend/dist`. No Docker, Redis, PostgreSQL server, external LLM API, or GPU is required for this milestone. SQLite provides local persistence; the persistence boundary is `backend/app/store.py` for later PostgreSQL migration.

```
backend/app/       API, persistence, decoding, transcription worker
backend/tests/     Isolated API and processing tests
frontend/src/      Application interface and responsive styles
frontend/tests/    Browser workflow test with real inference
scripts/           Explicit model download and WER evaluation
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

## Configuration

Set environment variables in the terminal before launching:

| Variable | Default | Meaning |
|---|---|---|
| `DECISIONTRAIL_DATA_DIR` | repository `data/` | Database, uploads, normalized audio and model cache |
| `WHISPER_MODEL` | `base.en` | Model name; run the download script for each new model |
| `WHISPER_DEVICE` | `cpu` | Explicit compute device; CUDA needs compatible NVIDIA libraries |
| `WHISPER_COMPUTE_TYPE` | `int8` | Inference precision |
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

Browser tests require an isolated, fresh data directory under `work/`, Microsoft Edge, downloaded model weights, and `work/jfk.wav` (see `docs/MIDTERM_DEMO.md`). Do not run them against your personal library. In the server terminal set `DECISIONTRAIL_DATA_DIR` to that directory, `DECISIONTRAIL_ORIGIN` to `http://127.0.0.1:8001`, and `WHISPER_MODEL` to the absolute path of the downloaded model snapshot. Start uvicorn on port 8001 and a worker with the same data directory in another terminal. In the browser-test terminal set `DECISIONTRAIL_TEST_DATA` to that directory, then run `npx playwright test` inside `frontend/`. Each browser run requires a new directory: it tests first-account registration, real inference, playback, export, logout, and login. API tests use temporary databases and a stub inference engine.

## Data and limitations

This remains a loopback-only application, now with account authentication and per-account authorization on meeting lists, uploads, details, retry, playback and exports. Passwords use individually salted PBKDF2-HMAC-SHA256 (600,000 iterations). Opaque, revocable sessions last 12 hours and use HttpOnly, SameSite=Strict cookies; only session hashes are stored. Write requests require a custom header and trusted origin, login attempts are rate limited, and API responses are not cached.

Do not expose it to the internet or a shared network. Public deployment, HTTPS configuration, email verification, password recovery, account administration, quotas and storage encryption still need implementation. Email is currently a login identifier, not a verified identity. Recordings, transcripts and backups remain unencrypted on disk; someone with filesystem access can read them. Login protects application access, not access by the machine administrator. Use OS disk encryption and protect backups for confidential recordings.

Speaker naming/diarization, decisions, tasks, cross-meeting linking, alerts and graph reasoning are not implemented yet. The interface does not fabricate these features. English is fixed for this milestone. Automatic transcripts can be wrong; verify important statements against the recording.

Back up `data/` when the app is stopped. Never commit real meeting recordings, transcripts or model weights. There is no delete UI in this milestone. See `docs/STATUS.md` for validation results and `docs/ROADMAP.md` for planned increments.

## Troubleshooting

- Worker offline: start with `start.ps1`; inspect `work/worker-error.log`.
- Missing model: run `.\.venv\Scripts\python.exe -m scripts.download_model`, then retry the failed job.
- Invalid recording: export as WAV/MP3, then upload again.
- Port 8000 busy: stop the previous DecisionTrail terminal before starting another instance.
- Slow transcription: use a shorter recording or `tiny.en` after downloading it; check accuracy on your own recordings.
- If the local Codex sandbox cannot access `.git`, inspect its diagnostic log and ownership. Avoid changing broad filesystem permissions.

Implementation references: [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [FastAPI uploads](https://fastapi.tiangolo.com/tutorial/request-files/), [Vite](https://vite.dev/guide/).
