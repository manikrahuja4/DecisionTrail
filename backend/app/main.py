from pathlib import Path
import os
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Depends, Request
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import DATA_DIR, EXTENSIONS, MAX_UPLOAD_BYTES, MODEL, DEVICE, ROOT, prepare_data
from .store import Store
from .auth import Auth, Credentials, Registration, COOKIE_NAME, SESSION_SECONDS


def timestamp(seconds, srt=False):
    millis = round(seconds * 1000)
    hours, rest = divmod(millis, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}" + (f",{ms:03}" if srt else "")


def create_app(data_dir=None):
    directory = Path(data_dir) if data_dir else DATA_DIR
    for folder in ("uploads", "audio", "models"):
        (directory / folder).mkdir(parents=True, exist_ok=True)
    store = Store(directory / "decisiontrail.db")
    auth = Auth(store)
    app = FastAPI(title="DecisionTrail", version="0.2.0", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.auth = auth
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])
    secure_cookie = os.environ.get("DECISIONTRAIL_SECURE_COOKIE", "0") == "1"
    allowed_origins = {"http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:5173", "http://localhost:5173", "https://127.0.0.1:8000", "https://localhost:8000"}
    if os.environ.get("DECISIONTRAIL_ORIGIN"):
        allowed_origins.add(os.environ["DECISIONTRAIL_ORIGIN"])

    @app.middleware("http")
    async def protect_request(request, call_next):
        if request.url.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if request.headers.get("x-decisiontrail-request") != "1" or (origin and origin not in allowed_origins):
                return JSONResponse({"detail": "Request origin could not be verified. Reload the page and try again."}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Never echo submitted credentials back in validation responses.
        return JSONResponse({"detail": "Check your details. Use a valid email, a name of 1–80 characters, and a password of 12–128 characters when registering."}, status_code=422)

    def require_user(request: Request):
        user = auth.current_user(request.cookies.get(COOKIE_NAME))
        if not user:
            raise HTTPException(401, "Please sign in to continue.")
        return user

    def signed_in(user, request, response):
        token = auth.new_session(user["id"], request.cookies.get(COOKIE_NAME))
        response.set_cookie(COOKIE_NAME, token, httponly=True, secure=secure_cookie,
                            samesite="strict", max_age=SESSION_SECONDS, path="/")
        return user

    @app.get("/api/auth/status")
    def auth_status():
        return {"setup_required": auth.setup_required()}

    @app.get("/api/auth/me")
    def me(user=Depends(require_user)):
        return user

    @app.post("/api/auth/register", status_code=201)
    def register(data: Registration, request: Request, response: Response):
        auth.throttle("register:" + request.client.host, limit=10)
        return signed_in(auth.register(data), request, response)

    @app.post("/api/auth/login")
    def login(data: Credentials, request: Request, response: Response):
        auth.throttle("login-ip:" + request.client.host, limit=30)
        auth.throttle("login-email:" + data.email, limit=10)
        return signed_in(auth.login(data), request, response)

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        auth.logout(request.cookies.get(COOKIE_NAME))
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True, secure=secure_cookie, samesite="strict")
        return {"ok": True}

    def find(meeting_id, user):
        try:
            UUID(meeting_id)
        except ValueError:
            raise HTTPException(404, "Meeting not found")
        meeting = store.get(meeting_id)
        if not meeting or meeting["owner_id"] != user["id"]:
            raise HTTPException(404, "Meeting not found")
        return meeting

    @app.get("/api/health")
    def health(user=Depends(require_user)):
        return {"status": "ok", "worker_online": store.worker_alive(), "model": MODEL,
                "device": DEVICE, "max_upload_mb": MAX_UPLOAD_BYTES // 1024 // 1024,
                "language": "English"}

    @app.get("/api/meetings")
    def meetings(user=Depends(require_user)):
        return store.list(user["id"])

    @app.post("/api/meetings", status_code=202)
    async def upload(file: UploadFile = File(...), title: str = Form(""), user=Depends(require_user)):
        # Only server-generated IDs are ever used as filesystem paths.
        filename = (file.filename or "recording").replace("\\", "/").rsplit("/", 1)[-1]
        if Path(filename).suffix.lower() not in EXTENSIONS:
            await file.close()
            raise HTTPException(415, "Choose WAV, MP3, M4A, FLAC, OGG, WebM, AAC, or MP4 audio.")
        title = title.strip() or Path(filename).stem
        if len(title) > 120:
            await file.close()
            raise HTTPException(422, "Meeting title must be 120 characters or fewer.")
        meeting_id = str(uuid4())
        path = directory / "uploads" / meeting_id
        size = 0
        try:
            with path.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "This file exceeds 100 MB. Upload a smaller recording.")
                    output.write(chunk)
            if not size:
                raise HTTPException(422, "The file is empty. Choose a recording containing speech.")
            return store.create(meeting_id, title, filename[:255], size, MODEL, user["id"])
        except Exception:
            path.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

    @app.get("/api/meetings/{meeting_id}")
    def detail(meeting_id: str, user=Depends(require_user)):
        return find(meeting_id, user)

    @app.post("/api/meetings/{meeting_id}/retry", status_code=202)
    def retry(meeting_id: str, user=Depends(require_user)):
        find(meeting_id, user)
        if not store.retry(meeting_id):
            raise HTTPException(409, "Only a failed transcription can be retried.")
        return find(meeting_id, user)

    @app.get("/api/meetings/{meeting_id}/audio")
    def audio(meeting_id: str, user=Depends(require_user)):
        meeting = find(meeting_id, user)
        path = directory / "audio" / f"{meeting_id}.wav"
        if meeting["status"] != "completed" or not path.is_file():
            raise HTTPException(409, "Audio playback is available after transcription finishes.")
        return FileResponse(path, media_type="audio/wav")

    @app.get("/api/meetings/{meeting_id}/export")
    def export(meeting_id: str, format: str = "txt", user=Depends(require_user)):
        meeting = find(meeting_id, user)
        if meeting["status"] != "completed":
            raise HTTPException(409, "Wait for transcription to finish before exporting.")
        if format not in {"txt", "srt"}:
            raise HTTPException(422, "Choose txt or srt format.")
        if format == "srt":
            content = "\n\n".join(f"{i+1}\n{timestamp(s['start'], True)} --> {timestamp(s['end'], True)}\n{s['text']}"
                                    for i, s in enumerate(meeting["segments"]))
        else:
            content = meeting["title"] + "\n\n" + "\n".join(f"[{timestamp(s['start'])}] {s['text']}" for s in meeting["segments"])
        return Response(content + "\n", media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="decisiontrail-{meeting_id[:8]}.{format}"'})

    frontend = ROOT / "frontend" / "dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()
