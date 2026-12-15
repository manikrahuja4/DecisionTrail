from pathlib import Path
from datetime import date
from types import SimpleNamespace
import json
import os
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Depends, Request
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import DATA_DIR, DETECTOR_DIR, DIARIZATION_MODEL_DIR, EXTENSIONS, MAX_UPLOAD_BYTES, MAX_TRANSCRIPT_BYTES, MODEL, DEVICE, OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT, ROOT, prepare_data
from .store import Store, MembershipError, DependencyError
from .cleanup import cleanup_meeting
from .auth import Auth, Credentials, Registration, COOKIE_NAME, SESSION_SECONDS
from .transcript_import import assign_speakers, parse_transcript
from .graph import project_graph, impact_of_person, impact_of_decision
from .preprocessing import windows, window_text, split_speaker
from .tracking_store import pipeline_label, BUSY_PIPELINE
from . import status_engine
from .pipeline import has_anonymous_labels, notify_status
from .routes_tracking import register_tracking_routes


Role = Literal["manager", "member"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class MemberAdd(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Role = "member"


class MemberRole(BaseModel):
    role: Role


class DecisionCreate(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    evidence_segment_id: int = Field(ge=0)
    owner: str = Field(default="Unassigned", max_length=80)
    owner_user_id: str | None = Field(default=None, max_length=36)
    deadline: date | None = None
    reason: str | None = Field(default=None, max_length=1000)


class DecisionUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=500)
    reason: str | None = Field(default=None, max_length=1000)
    owner: str | None = Field(default=None, max_length=80)
    owner_user_id: str | None = Field(default=None, max_length=36)
    deadline: date | None = None
    status: str | None = Field(default=None, max_length=20)
    replacement_id: str | None = Field(default=None, max_length=36)
    change_reason: str | None = Field(default=None, max_length=1000)


TaskStatus = Literal["To Do", "In Progress", "Blocked", "Completed", "Cancelled"]


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    assignee: str = Field(default="Unassigned", max_length=80)
    assignee_user_id: str | None = Field(default=None, max_length=36)
    due_date: date | None = None
    status: TaskStatus = "To Do"
    decision_id: str | None = Field(default=None, max_length=36)


class ProjectTaskCreate(TaskCreate):
    meeting_ids: list[str] = Field(default_factory=list, max_length=20)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    assignee: str | None = Field(default=None, max_length=80)
    assignee_user_id: str | None = Field(default=None, max_length=36)
    due_date: date | None = None
    status: TaskStatus | None = None
    decision_id: str | None = Field(default=None, max_length=36)
    change_reason: str | None = Field(default=None, max_length=1000)


class DependencyCreate(BaseModel):
    upstream_decision_id: str = Field(min_length=1, max_length=36)
    downstream_decision_id: str = Field(min_length=1, max_length=36)


class SpeakerName(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    member_user_id: str | None = Field(default=None, max_length=36)


class SpeakerMerge(BaseModel):
    source_id: str = Field(min_length=1, max_length=80)
    target_id: str = Field(min_length=1, max_length=80)


class SegmentSpeaker(BaseModel):
    # An existing label, "new" for a new label, or null to leave the utterance unlabelled.
    speaker_id: str | None = Field(default=None, min_length=1, max_length=80)


MAX_SPEAKER_COUNT = 20


class SpeakerIdentify(BaseModel):
    speaker_count: int | None = Field(default=None, ge=1, le=MAX_SPEAKER_COUNT)


class MappingConfirm(BaseModel):
    # Labels the user explicitly marks as Unknown (REQ-17).
    unknown_ids: list[str] = Field(default_factory=list, max_length=MAX_SPEAKER_COUNT * 5)


def parse_meeting_date(value):
    value = (value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "Enter the meeting date as YYYY-MM-DD.") from exc


def parse_participants(value):
    """Participants from the upload form: comma- or newline-separated names."""
    names = [" ".join(part.split()) for part in re.split(r"[,\n;]", value or "")]
    names = [name for name in names if name]
    if len(names) > 50 or any(len(name) > 80 for name in names):
        raise HTTPException(422, "List up to 50 participants, each at most 80 characters.")
    return list(dict.fromkeys(names))


def parse_speaker_count(value):
    """Optional 'how many people spoke' hint from the upload form."""
    value = (value or "").strip()
    if not value:
        return None
    if not value.isdigit() or not 1 <= int(value) <= MAX_SPEAKER_COUNT:
        raise HTTPException(422, f"Number of speakers must be a whole number from 1 to {MAX_SPEAKER_COUNT}.")
    return int(value)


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
    # The detector of this data folder (another data folder, e.g. in tests, never uses the real one).
    detector_dir = DETECTOR_DIR if directory == DATA_DIR or os.environ.get("DECISIONTRAIL_DETECTOR_DIR") \
        else str(directory / "models" / "decision-detector")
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

    MAINTENANCE_OPEN = ("/api/auth/", "/api/admin/backups", "/api/admin/status")

    @app.middleware("http")
    async def maintenance_mode(request, call_next):
        # UC-15: while a restore runs, only sign-in and the backup screen respond.
        if (request.url.path.startswith("/api/") and not request.url.path.startswith(MAINTENANCE_OPEN)
                and store.get_flag("maintenance", False)):
            return JSONResponse({"detail": "DecisionTrail is in maintenance mode while a backup is restored. "
                                           "Try again in a few minutes."}, status_code=503)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Never echo submitted credentials back in validation responses.
        if request.url.path.startswith("/api/auth/"):
            return JSONResponse({"detail": "Check your details. Use a valid email, a name of 1–80 characters, and a password of 12–128 characters when registering."}, status_code=422)
        fields = sorted({str(error["loc"][-1]) for error in exc.errors() if error.get("loc")})
        return JSONResponse({"detail": "Check these fields: " + ", ".join(name.replace("_", " ") for name in fields) + "."
                             if fields else "Check the submitted details."}, status_code=422)

    def require_user(request: Request):
        # Background polling does not count as activity for the idle timeout (REQ-4).
        user = auth.current_user(request.cookies.get(COOKIE_NAME),
                                 touch=request.headers.get("x-decisiontrail-background") != "1")
        if not user:
            raise HTTPException(401, "Please sign in to continue.")
        return user

    def require_admin(user=Depends(require_user)):
        if not user.get("is_admin"):
            raise HTTPException(403, "Only a System Administrator can open system settings and backups.")
        return user

    def effective_settings():
        return store.get_settings({"whisper_model": MODEL, "extraction_model": OLLAMA_MODEL,
                                   "detector_dir": detector_dir})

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

    # Access model (SRS BR-1). Meetings belong to projects. Any project member may
    # view project data, upload meetings and create tasks; Team Members may map
    # speakers on their own uploads and edit tasks assigned to them. Project
    # Managers may do everything in their projects. Non-members always receive
    # 404 so the existence of another project's records is not revealed.
    ROLE_DENIED = "Your project role does not allow this action. Ask a Project Manager."

    def valid_id(value):
        try:
            UUID(value)
            return True
        except (ValueError, TypeError):
            return False

    def project_role(project_id, user):
        role = store.role(project_id, user["id"]) if valid_id(project_id) else None
        if role is None:
            raise HTTPException(404, "Project not found")
        return role

    def require_manager(project_id, user):
        if project_role(project_id, user) != "manager":
            raise HTTPException(403, ROLE_DENIED)

    def access(meeting_id, user):
        """Return (meeting, role) for a project member; 404 for anyone else."""
        meeting = store.get(meeting_id) if valid_id(meeting_id) else None
        role = store.role(meeting["project_id"], user["id"]) if meeting else None
        if role is None:
            raise HTTPException(404, "Meeting not found")
        return meeting, role

    def find(meeting_id, user):
        return access(meeting_id, user)[0]

    def find_as_manager(meeting_id, user):
        meeting, role = access(meeting_id, user)
        if role != "manager":
            raise HTTPException(403, ROLE_DENIED)
        return meeting

    def find_as_manager_or_uploader(meeting_id, user):
        meeting, role = access(meeting_id, user)
        if role != "manager" and meeting["owner_id"] != user["id"]:
            raise HTTPException(403, ROLE_DENIED)
        return meeting

    def target_project(project_id, user):
        """Resolve the project for a new meeting; default to the user's first project."""
        if project_id:
            project_role(project_id, user)
            return project_id
        default = store.default_project_id(user["id"])
        if default is None:
            raise HTTPException(409, "Create or join a project before adding meetings.")
        return default

    def project_member(project_id, user_id):
        if not valid_id(user_id):
            raise HTTPException(422, "Choose a member of this project.")
        member = store.get_member(project_id, user_id)
        if member is None:
            raise HTTPException(422, "Choose a member of this project.")
        return member

    def project_view(project):
        return {key: project[key] for key in
                ("id", "name", "description", "created_at", "role", "member_count", "meeting_count")}

    @app.get("/api/projects")
    def projects(user=Depends(require_user)):
        return [project_view(item) for item in store.list_projects(user["id"])]

    @app.post("/api/projects", status_code=201)
    def create_project(data: ProjectCreate, user=Depends(require_user)):
        name = data.name.strip()
        if not name:
            raise HTTPException(422, "Enter a project name.")
        return project_view(store.create_project(str(uuid4()), name, data.description.strip(), user["id"]))

    @app.get("/api/projects/{project_id}")
    def project_detail(project_id: str, user=Depends(require_user)):
        project_role(project_id, user)
        return project_view(store.get_project(project_id, user["id"]))

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: str, data: ProjectUpdate, user=Depends(require_user)):
        require_manager(project_id, user)
        fields = data.model_dump(exclude_unset=True)
        if "name" in fields:
            if fields["name"] is None or not fields["name"].strip():
                raise HTTPException(422, "Enter a project name.")
            fields["name"] = fields["name"].strip()
        if "description" in fields:
            fields["description"] = (fields["description"] or "").strip()
        if not fields:
            raise HTTPException(422, "Provide a project name or description to update.")
        store.update_project(project_id, fields)
        return project_view(store.get_project(project_id, user["id"]))

    @app.get("/api/projects/{project_id}/members")
    def members(project_id: str, user=Depends(require_user)):
        project_role(project_id, user)
        return store.list_members(project_id)

    @app.post("/api/projects/{project_id}/members", status_code=201)
    def add_member(project_id: str, data: MemberAdd, user=Depends(require_user)):
        require_manager(project_id, user)
        # Lookup by email reveals whether an account exists (UC-02 requires this
        # message), so it is limited to Project Managers and rate limited.
        auth.throttle("member-lookup:" + user["id"], limit=30)
        found = store.find_user_by_email(data.email.strip().lower())
        if found is None:
            raise HTTPException(404, "No registered user found with this email.")
        try:
            return store.add_member(project_id, found["id"], data.role)
        except MembershipError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.patch("/api/projects/{project_id}/members/{member_id}")
    def change_role(project_id: str, member_id: str, data: MemberRole, user=Depends(require_user)):
        require_manager(project_id, user)
        try:
            member = store.set_role(project_id, member_id, data.role) if valid_id(member_id) else None
        except MembershipError as exc:
            raise HTTPException(409, str(exc)) from exc
        if member is None:
            raise HTTPException(404, "Member not found")
        return member

    @app.delete("/api/projects/{project_id}/members/{member_id}")
    def remove_member(project_id: str, member_id: str, user=Depends(require_user)):
        role = project_role(project_id, user)
        if role != "manager" and member_id != user["id"]:
            raise HTTPException(403, ROLE_DENIED)
        try:
            result = store.remove_member(project_id, member_id) if valid_id(member_id) else None
        except MembershipError as exc:
            raise HTTPException(409, str(exc)) from exc
        if result is None:
            raise HTTPException(404, "Member not found")
        return result

    @app.get("/api/health")
    def health(user=Depends(require_user)):
        settings = effective_settings()
        return {"status": "ok", "worker_online": store.worker_alive(), "model": settings["whisper_model"],
                "device": DEVICE, "max_upload_mb": MAX_UPLOAD_BYTES // 1024 // 1024,
            "language": "English", "local_llm_model": settings["extraction_model"],
            "verifier_model": settings["verifier_model"],
            "diarization_configured": bool(DIARIZATION_MODEL_DIR), "is_admin": bool(user.get("is_admin"))}

    def listing_view(meeting):
        return {**meeting, "pipeline_label": pipeline_label(meeting)}

    @app.get("/api/meetings")
    def meetings(project_id: str | None = None, user=Depends(require_user)):
        if project_id:
            project_role(project_id, user)
        else:
            project_id = store.default_project_id(user["id"])
            if project_id is None:
                return []
        return [listing_view(item) for item in store.list(project_id)]

    @app.post("/api/meetings/import", status_code=201)
    async def import_transcript(file: UploadFile = File(...), title: str = Form(""), project_id: str = Form(""),
                                meeting_date: str = Form(""), participants: str = Form(""),
                                user=Depends(require_user)):
        try:
            project_id = target_project(project_id, user)
            meeting_date = parse_meeting_date(meeting_date)
            participants = parse_participants(participants)
        except HTTPException:
            await file.close()
            raise
        filename = (file.filename or "transcript.txt").replace("\\", "/").rsplit("/", 1)[-1]
        suffix = Path(filename).suffix.lower()
        if suffix not in {".txt", ".srt"}:
            await file.close()
            raise HTTPException(415, "Choose a .txt or .srt transcript.")
        title = title.strip() or Path(filename).stem
        if len(title) > 120:
            await file.close()
            raise HTTPException(422, "Meeting title must be 120 characters or fewer.")
        try:
            content = await file.read(MAX_TRANSCRIPT_BYTES + 1)
            if len(content) > MAX_TRANSCRIPT_BYTES:
                raise HTTPException(413, "Transcript files must be 10 MB or smaller.")
            if not content:
                raise HTTPException(422, "The transcript file is empty.")
            try:
                decoded = content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise HTTPException(422, "Save the transcript as UTF-8 text and try again.") from exc
            try:
                segments = parse_transcript(decoded, suffix)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            # "Sara: text" lines name their speaker: keep the name as a speaker label so the
            # Speakers tab, owner matching and evidence show it. The original file is kept as uploaded.
            segments, speaker_names = assign_speakers(segments)
            meeting_id = str(uuid4())
            (directory / "uploads" / meeting_id).write_bytes(content)
            # REQ-12: a text transcript skips transcription, and skips speaker mapping when
            # speakers are already named, so decision processing starts straight away.
            meeting = store.create_imported_transcript(
                meeting_id, title, filename[:255], len(content), segments, user["id"], project_id,
                meeting_date, participants, "extraction_queued" if segments else "processed",
                speaker_names=speaker_names,
            )
            return detail_view(meeting, store.role(project_id, user["id"]))
        except Exception:
            if "meeting_id" in locals():
                (directory / "uploads" / meeting_id).unlink(missing_ok=True)
            raise
        finally:
            await file.close()

    @app.post("/api/meetings", status_code=202)
    async def upload(file: UploadFile = File(...), title: str = Form(""), project_id: str = Form(""),
                     speaker_count: str = Form(""), meeting_date: str = Form(""), participants: str = Form(""),
                     user=Depends(require_user)):
        filename = (file.filename or "recording").replace("\\", "/").rsplit("/", 1)[-1]
        if Path(filename).suffix.lower() in {".txt", ".srt"}:
            # UC-03 accepts .txt transcripts through the same Upload Meeting action.
            return await import_transcript(file, title, project_id, meeting_date, participants, user)
        try:
            project_id = target_project(project_id, user)
            speaker_count = parse_speaker_count(speaker_count)
            meeting_date = parse_meeting_date(meeting_date)
            participants = parse_participants(participants)
        except HTTPException:
            await file.close()
            raise
        # Only server-generated IDs are ever used as filesystem paths.
        if Path(filename).suffix.lower() not in EXTENSIONS:
            await file.close()
            raise HTTPException(415, "Please upload an .mp3, .wav, .m4a or .txt file up to 500 MB "
                                     "(FLAC, OGG, WebM, AAC, MP4 audio and .srt are also accepted).")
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
                        raise HTTPException(413, f"This file exceeds {MAX_UPLOAD_BYTES // 1024 // 1024} MB. Upload a smaller recording.")
                    output.write(chunk)
            if not size:
                raise HTTPException(422, "The file is empty. Choose a recording containing speech.")
            # New jobs use the model chosen in System Settings (UC-14); running jobs keep theirs.
            return listing_view(store.create(meeting_id, title, filename[:255], size, effective_settings()["whisper_model"],
                                             user["id"], project_id, speaker_count, meeting_date, participants))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

    def detail_view(meeting, role):
        summary = meeting.get("linking_summary")
        return {**meeting, "viewer_role": role, "diarization_available": bool(DIARIZATION_MODEL_DIR),
                "pipeline_label": pipeline_label(meeting),
                "linking_summary": json.loads(summary) if summary else None}

    @app.get("/api/meetings/{meeting_id}")
    def detail(meeting_id: str, user=Depends(require_user)):
        meeting, role = access(meeting_id, user)
        return detail_view(meeting, role)

    @app.get("/api/meetings/{meeting_id}/decisions")
    def decisions(meeting_id: str, user=Depends(require_user)):
        find(meeting_id, user)
        return store.list_decisions(meeting_id)

    @app.get("/api/meetings/{meeting_id}/speakers")
    def speakers(meeting_id: str, user=Depends(require_user)):
        find(meeting_id, user)
        return store.list_speakers(meeting_id)

    def speakers_editable(meeting_id, user):
        """Speaker edits need the uploader or a Project Manager, and no running speaker job."""
        meeting = find_as_manager_or_uploader(meeting_id, user)
        if meeting["status"] != "completed":
            raise HTTPException(409, "Wait for the transcript to finish before mapping speakers.")
        if meeting.get("speaker_job") in ("queued", "processing"):
            raise HTTPException(409, "Speakers are being identified for this meeting. Wait for it to finish.")
        return meeting

    @app.post("/api/meetings/{meeting_id}/speakers/identify", status_code=202)
    def identify_speakers(meeting_id: str, data: SpeakerIdentify, user=Depends(require_user)):
        meeting = speakers_editable(meeting_id, user)
        if meeting["source_type"] != "audio":
            raise HTTPException(409, "Speaker identification needs an audio recording; this meeting is a text import.")
        if not DIARIZATION_MODEL_DIR:
            raise HTTPException(409, "Local speaker identification is not set up. Download its model, then restart DecisionTrail.")
        if not meeting["segments"]:
            raise HTTPException(409, "This recording has no transcript segments to label.")
        if not store.request_diarization(meeting_id, data.speaker_count):
            raise HTTPException(409, "Speaker identification is already queued for this meeting.")
        meeting, role = access(meeting_id, user)
        return detail_view(meeting, role)

    @app.patch("/api/meetings/{meeting_id}/segments/{segment_id}/speaker")
    def set_segment_speaker(meeting_id: str, segment_id: int, data: SegmentSpeaker, user=Depends(require_user)):
        speakers_editable(meeting_id, user)
        label = store.set_segment_speaker(meeting_id, segment_id, data.speaker_id)
        if label is False:
            raise HTTPException(404, "Utterance or speaker label not found")
        return {"segment_id": segment_id, "speaker_id": label, "speakers": store.list_speakers(meeting_id)}

    @app.patch("/api/meetings/{meeting_id}/speakers/{speaker_id}")
    def name_speaker(meeting_id: str, speaker_id: str, data: SpeakerName, user=Depends(require_user)):
        meeting = speakers_editable(meeting_id, user)
        if not any(item.get("speaker_id") == speaker_id for item in meeting["segments"]):
            raise HTTPException(404, "Speaker label not found")
        if data.member_user_id:
            member = project_member(meeting["project_id"], data.member_user_id)
            return store.map_speaker(meeting_id, speaker_id, member["name"], member["user_id"])
        name = data.name.strip() if data.name and data.name.strip() else None
        return store.map_speaker(meeting_id, speaker_id, name)

    @app.post("/api/meetings/{meeting_id}/speakers/confirm")
    def confirm_mapping(meeting_id: str, data: MappingConfirm, user=Depends(require_user)):
        """Save Mapping (UC-04 step 3): every label needs a name or Unknown, then extraction starts."""
        meeting = speakers_editable(meeting_id, user)
        speakers = store.list_speakers(meeting_id)
        unknown = set(data.unknown_ids)
        missing = [item["speaker_id"] for item in speakers if not item["name"] and item["speaker_id"] not in unknown]
        if missing:
            raise HTTPException(422, "Please assign a name to every speaker or mark it as Unknown: " + ", ".join(missing) + ".")
        for item in speakers:
            if not item["name"] and item["speaker_id"] in unknown:
                store.map_speaker(meeting_id, item["speaker_id"], "Unknown")
        if meeting.get("pipeline") in BUSY_PIPELINE:
            raise HTTPException(409, "Decisions are already being processed for this meeting.")
        store.request_extraction(meeting_id, mapping_saved=True)
        meeting, role = access(meeting_id, user)
        return detail_view(meeting, role)

    @app.post("/api/meetings/{meeting_id}/speakers/merge")
    def merge_speakers(meeting_id: str, data: SpeakerMerge, user=Depends(require_user)):
        speakers_editable(meeting_id, user)
        if not store.merge_speakers(meeting_id, data.source_id, data.target_id):
            raise HTTPException(422, "Choose two different speaker labels from this meeting.")
        return store.list_speakers(meeting_id)

    @app.post("/api/meetings/{meeting_id}/extract", status_code=202)
    def extract_meeting(meeting_id: str, user=Depends(require_user)):
        """Queue local extraction and cross-meeting linking (UC-05, UC-06) for the worker."""
        meeting = find_as_manager(meeting_id, user)
        if meeting["status"] != "completed":
            raise HTTPException(409, "Wait for the transcript to finish before extracting decisions.")
        if not meeting["segments"]:
            raise HTTPException(409, "This meeting has no transcript text to process.")
        if meeting.get("speaker_job") in ("queued", "processing"):
            raise HTTPException(409, "Wait for speaker identification to finish first.")
        if not store.request_extraction(meeting_id):
            raise HTTPException(409, "Decisions are already being processed for this meeting.")
        meeting, role = access(meeting_id, user)
        return detail_view(meeting, role)

    @app.post("/api/meetings/{meeting_id}/decisions", status_code=201)
    def create_decision(meeting_id: str, data: DecisionCreate, user=Depends(require_user)):
        meeting = find_as_manager(meeting_id, user)
        if meeting["status"] != "completed":
            raise HTTPException(409, "Wait for the transcript to finish before adding a decision.")
        text = data.text.strip()
        if not text:
            raise HTTPException(422, "Decision text cannot be blank.")
        segment = next(
            (item for item in meeting["segments"] if item["id"] == data.evidence_segment_id),
            None,
        )
        if segment is None:
            raise HTTPException(422, "Choose an evidence segment from this meeting.")
        owner, owner_user_id = data.owner.strip() or "Unassigned", None
        if data.owner_user_id:
            member = project_member(meeting["project_id"], data.owner_user_id)
            owner, owner_user_id = member["name"], member["user_id"]
        return store.create_decision(
            str(uuid4()), meeting_id, user["id"], text, owner,
            data.deadline.isoformat() if data.deadline else None,
            data.reason.strip() if data.reason and data.reason.strip() else None,
            segment, owner_user_id,
        )

    @app.patch("/api/decisions/{decision_id}")
    def update_decision(decision_id: str, data: DecisionUpdate, user=Depends(require_user)):
        """Manual correction by a Project Manager; every change is kept in the history (REQ-23, REQ-32)."""
        decision = store.get_decision(decision_id) if valid_id(decision_id) else None
        if decision is None:
            raise HTTPException(404, "Decision not found")
        try:
            meeting = find_as_manager(decision["meeting_id"], user)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(404, "Decision not found") from exc
            raise
        fields = data.model_dump(exclude_unset=True)
        reason = (fields.pop("change_reason", None) or "").strip() or None
        if not fields:
            raise HTTPException(422, "Provide a field to update.")
        update = {}
        if "text" in fields:
            if not (fields["text"] or "").strip():
                raise HTTPException(422, "Decision text cannot be blank.")
            update["text"] = fields["text"].strip()
        if "reason" in fields:
            update["reason"] = (fields["reason"] or "").strip() or None
        if "owner_user_id" in fields or "owner" in fields:
            if fields.get("owner_user_id"):
                member = project_member(meeting["project_id"], fields["owner_user_id"])
                update.update(owner=member["name"], owner_user_id=member["user_id"])
            else:
                update.update(owner=(fields.get("owner") or "").strip() or "Unassigned", owner_user_id=None)
            update["needs_reassignment"] = 0
            update["owner_flag"] = None if update["owner"] != "Unassigned" else "vague"
        if "deadline" in fields:
            update["deadline"] = fields["deadline"].isoformat() if fields["deadline"] else None
            update["deadline_unclear"] = 0
        new_status = fields.get("status")
        if new_status is not None:
            problem = status_engine.manual_change_allowed(decision["status"], new_status, True, reason)
            if problem:
                raise HTTPException(422, problem)
            if new_status == "Superseded":
                replacement = store.get_decision(fields.get("replacement_id") or "") if fields.get("replacement_id") else None
                if replacement is None or replacement["id"] == decision_id or \
                        store.get(replacement["meeting_id"])["project_id"] != meeting["project_id"]:
                    raise HTTPException(422, "Choose the replacing decision from this project.")
                update["replacement_id"] = replacement["id"]
            update["status"] = new_status
        if not update:
            raise HTTPException(422, "Provide a field to update.")
        updated = store.update_decision(decision_id, update, user["id"], reason)
        if new_status is not None:
            notify_status(store, meeting["project_id"], updated, None, f"{new_status} (manual): {reason}")
        elif "deadline" in update:
            notify_status(store, meeting["project_id"], updated)
        return updated

    @app.delete("/api/decisions/{decision_id}", status_code=204)
    def delete_decision(decision_id: str, reason: str = "", user=Depends(require_user)):
        decision, meeting, role = decision_access(decision_id, user)
        if role != "manager":
            raise HTTPException(403, ROLE_DENIED)
        store.delete_decision(decision_id, user["id"], reason.strip()[:1000] or None)
        return Response(status_code=204)

    def decision_access(decision_id, user):
        """Return (decision, meeting, role) for a project member; 404 for anyone else."""
        decision = store.get_decision(decision_id) if valid_id(decision_id) else None
        if decision is None:
            raise HTTPException(404, "Decision not found")
        try:
            meeting, role = access(decision["meeting_id"], user)
        except HTTPException as exc:
            raise HTTPException(404, "Decision not found") from exc
        return decision, meeting, role

    @app.get("/api/decisions/{decision_id}/history")
    def decision_history(decision_id: str, user=Depends(require_user)):
        decision, _, _ = decision_access(decision_id, user)
        return {"decision": decision, "history": store.decision_history(decision_id),
                "evidence": store.list_evidence(decision_id)}

    @app.get("/api/meetings/{meeting_id}/utterances")
    def meeting_utterances(meeting_id: str, context: int = 2, user=Depends(require_user)):
        """Preprocessed utterance windows (REQ-13): cleaned text plus preceding context."""
        meeting = find(meeting_id, user)
        if meeting["status"] != "completed":
            raise HTTPException(409, "Wait for the transcript to finish before preprocessing it.")
        if not 0 <= context <= 5:
            raise HTTPException(422, "Context must be between 0 and 5 utterances.")
        return [{**item, "window_text": window_text(item)}
                for item in windows(store.list_utterances(meeting_id), context)]

    def project_graph_for(project_id):
        return project_graph(
            store.list(project_id), store.list_project_decisions(project_id),
            store.list_project_tasks(project_id), store.list_dependencies(project_id),
            store.list_members(project_id), store.list_dependency_targets(project_id),
        )

    @app.get("/api/projects/{project_id}/graph")
    def graph(project_id: str, person_id: str | None = None, decision_id: str | None = None,
              user=Depends(require_user)):
        project_role(project_id, user)
        result = project_graph_for(project_id)
        if person_id is not None:
            result["impact"] = {"person_id": person_id, "decision_ids": impact_of_person(result, person_id)}
        if decision_id is not None:
            result["impact"] = {"decision_id": decision_id,
                                "decision_ids": impact_of_decision(result, f"decision:{decision_id}"
                                                                   if not decision_id.startswith("decision:") else decision_id)}
        return result

    @app.get("/api/projects/{project_id}/dependencies")
    def dependencies(project_id: str, user=Depends(require_user)):
        project_role(project_id, user)
        return store.list_dependencies(project_id)

    @app.post("/api/projects/{project_id}/dependencies", status_code=201)
    def add_dependency(project_id: str, data: DependencyCreate, user=Depends(require_user)):
        require_manager(project_id, user)
        try:
            return store.add_dependency(project_id, data.upstream_decision_id, data.downstream_decision_id, user["id"])
        except DependencyError as exc:
            raise HTTPException(409 if "cycle" in str(exc) or "already" in str(exc) else 422, str(exc)) from exc

    @app.delete("/api/projects/{project_id}/dependencies", status_code=204)
    def remove_dependency(project_id: str, upstream_decision_id: str, downstream_decision_id: str,
                          user=Depends(require_user)):
        require_manager(project_id, user)
        if not store.remove_dependency(project_id, upstream_decision_id, downstream_decision_id, user["id"]):
            raise HTTPException(404, "Dependency not found")
        return Response(status_code=204)

    @app.get("/api/projects/{project_id}/audit")
    def audit(project_id: str, user=Depends(require_user)):
        require_manager(project_id, user)
        return store.list_audit(project_id)

    def validate_decision_link(meeting_id, decision_id):
        if decision_id is not None and not any(
            decision["id"] == decision_id for decision in store.list_decisions(meeting_id)
        ):
            raise HTTPException(422, "Choose a decision from this meeting.")

    def validate_project_decision(project_id, decision_id):
        if decision_id is not None and not any(
            decision["id"] == decision_id for decision in store.list_project_decisions(project_id)
        ):
            raise HTTPException(422, "Choose a decision from this project.")

    def notify_assignee(project_id, task, actor):
        if task.get("assignee_user_id") and task["assignee_user_id"] != actor["id"]:
            store.raise_alert(project_id, "Task assigned", f"{actor['name']} assigned you “{task['title']}”.",
                              [task["assignee_user_id"]], task_id=task["id"])

    def resolve_assignee(project_id, assignee_user_id, assignee):
        """Return (display name, member id). A member id wins over a typed name."""
        if assignee_user_id:
            member = project_member(project_id, assignee_user_id)
            return member["name"], member["user_id"]
        return (assignee or "").strip() or "Unassigned", None

    @app.get("/api/meetings/{meeting_id}/tasks")
    def tasks(meeting_id: str, user=Depends(require_user)):
        find(meeting_id, user)
        return store.list_tasks(meeting_id)

    @app.post("/api/meetings/{meeting_id}/tasks", status_code=201)
    def create_task(meeting_id: str, data: TaskCreate, user=Depends(require_user)):
        meeting = find(meeting_id, user)
        if meeting["status"] != "completed":
            raise HTTPException(409, "Wait for the transcript to finish before adding a task.")
        title = data.title.strip()
        if not title:
            raise HTTPException(422, "Task title cannot be blank.")
        validate_decision_link(meeting_id, data.decision_id)
        assignee, assignee_user_id = resolve_assignee(meeting["project_id"], data.assignee_user_id, data.assignee)
        task = store.create_task(
            str(uuid4()), meeting_id, user["id"], data.decision_id, title,
            data.description.strip(), assignee,
            data.due_date.isoformat() if data.due_date else None, data.status, assignee_user_id,
            project_id=meeting["project_id"],
        )
        notify_assignee(meeting["project_id"], task, user)
        return task

    @app.get("/api/projects/{project_id}/tasks")
    def project_tasks(project_id: str, user=Depends(require_user)):
        project_role(project_id, user)
        meetings = {item["id"]: item["title"] for item in store.list(project_id)}
        return [{**task, "meetings": [{"id": item, "title": meetings.get(item)} for item in task["meeting_ids"]]}
                for task in store.list_project_tasks(project_id)]

    @app.post("/api/projects/{project_id}/tasks", status_code=201)
    def create_project_task(project_id: str, data: ProjectTaskCreate, user=Depends(require_user)):
        """Add Task (UC-13): standalone or linked to any meetings and a parent decision of the project."""
        project_role(project_id, user)
        title = data.title.strip()
        if not title:
            raise HTTPException(422, "Task title cannot be blank.")
        meeting_ids = list(dict.fromkeys(data.meeting_ids))
        for meeting_id in meeting_ids:
            meeting = store.get(meeting_id) if valid_id(meeting_id) else None
            if meeting is None or meeting["project_id"] != project_id:
                raise HTTPException(422, "Choose meetings from this project.")
        validate_project_decision(project_id, data.decision_id)
        assignee, assignee_user_id = resolve_assignee(project_id, data.assignee_user_id, data.assignee)
        task = store.create_task(
            str(uuid4()), meeting_ids[0] if meeting_ids else None, user["id"], data.decision_id, title,
            data.description.strip(), assignee, data.due_date.isoformat() if data.due_date else None,
            data.status, assignee_user_id, project_id=project_id, extra_meeting_ids=meeting_ids[1:],
        )
        notify_assignee(project_id, task, user)
        return task

    def task_access(task_id, user):
        """Return (task, project-scoped meeting stand-in, role) for a project member; 404 for anyone else."""
        task = store.get_task(task_id) if valid_id(task_id) else None
        role = store.role(task["project_id"], user["id"]) if task and task.get("project_id") else None
        if role is None:
            raise HTTPException(404, "Task not found")
        return task, {"project_id": task["project_id"], "id": task.get("meeting_id")}, role

    @app.get("/api/tasks/{task_id}")
    def task_detail(task_id: str, user=Depends(require_user)):
        task, _, role = task_access(task_id, user)
        meetings = {item["id"]: item for item in store.list(task["project_id"])}
        decision = store.get_decision(task["decision_id"]) if task.get("decision_id") else None
        return {"task": {**task, "meeting_ids": store.task_meeting_ids(task_id)},
                "meetings": [{"id": item, "title": meetings[item]["title"],
                              "meeting_date": meetings[item].get("meeting_date") or meetings[item]["created_at"][:10]}
                             for item in store.task_meeting_ids(task_id) if item in meetings],
                "decision": decision, **store.task_history(task_id), "viewer_role": role}

    @app.post("/api/tasks/{task_id}/meetings/{meeting_id}", status_code=201)
    def link_task_meeting(task_id: str, meeting_id: str, user=Depends(require_user)):
        task, _, role = task_access(task_id, user)
        if role != "manager" and task["assignee_user_id"] != user["id"]:
            raise HTTPException(403, "Team Members can edit only tasks assigned to them.")
        meeting = store.get(meeting_id) if valid_id(meeting_id) else None
        if meeting is None or meeting["project_id"] != task["project_id"]:
            raise HTTPException(422, "Choose a meeting from this project.")
        store.link_task_meeting(task_id, meeting_id, user["id"])
        return {"meeting_ids": store.task_meeting_ids(task_id)}

    @app.delete("/api/tasks/{task_id}/meetings/{meeting_id}")
    def unlink_task_meeting(task_id: str, meeting_id: str, user=Depends(require_user)):
        task, _, role = task_access(task_id, user)
        if role != "manager" and task["assignee_user_id"] != user["id"]:
            raise HTTPException(403, "Team Members can edit only tasks assigned to them.")
        if not store.unlink_task_meeting(task_id, meeting_id, user["id"]):
            raise HTTPException(404, "This task is not linked to that meeting.")
        return {"meeting_ids": store.task_meeting_ids(task_id)}

    @app.patch("/api/tasks/{task_id}")
    def update_task(task_id: str, data: TaskUpdate, user=Depends(require_user)):
        task, meeting, role = task_access(task_id, user)
        if role != "manager" and task["assignee_user_id"] != user["id"]:
            raise HTTPException(403, "Team Members can edit only tasks assigned to them.")
        fields = data.model_dump(exclude_unset=True)
        reason = (fields.pop("change_reason", None) or "").strip() or None
        if not fields:
            raise HTTPException(422, "Provide at least one task field to update.")
        if "status" in fields and fields["status"] is None:
            raise HTTPException(422, "Choose a valid task status.")
        if "title" in fields:
            if fields["title"] is None or not fields["title"].strip():
                raise HTTPException(422, "Task title cannot be blank.")
            fields["title"] = fields["title"].strip()
        if "description" in fields:
            fields["description"] = (fields["description"] or "").strip()
        if "assignee" in fields or "assignee_user_id" in fields:
            fields["assignee"], fields["assignee_user_id"] = resolve_assignee(
                meeting["project_id"], fields.get("assignee_user_id"), fields.get("assignee"),
            )
            # Any explicit assignment resolves a pending reassignment flag (REQ-8).
            fields["needs_reassignment"] = 0
        if "due_date" in fields:
            fields["due_date"] = fields["due_date"].isoformat() if fields["due_date"] else None
        if "decision_id" in fields:
            validate_project_decision(task["project_id"], fields["decision_id"])
        # REQ-56: completing a task never changes its parent decision.
        updated = store.update_task(task_id, fields, user["id"], reason)
        if "assignee_user_id" in fields and fields["assignee_user_id"] != task["assignee_user_id"]:
            notify_assignee(task["project_id"], updated, user)
        return updated

    @app.delete("/api/tasks/{task_id}", status_code=204)
    def delete_task(task_id: str, user=Depends(require_user)):
        _, _, role = task_access(task_id, user)
        if role != "manager":
            raise HTTPException(403, ROLE_DENIED)
        if not store.delete_task(task_id, user["id"]):
            raise HTTPException(404, "Task not found")
        return Response(status_code=204)

    @app.delete("/api/meetings/{meeting_id}", status_code=204)
    def delete_meeting(meeting_id: str, user=Depends(require_user)):
        find_as_manager(meeting_id, user)
        previous_status = store.delete(meeting_id)
        if previous_status is None:
            raise HTTPException(404, "Meeting not found")
        # The processing worker may still hold or create a WAV file. It owns
        # final cleanup after noticing cancellation; never race its decoder.
        if previous_status != "processing":
            cleanup_meeting(store, directory, meeting_id)
        return Response(status_code=204)

    @app.post("/api/meetings/{meeting_id}/retry", status_code=202)
    def retry(meeting_id: str, user=Depends(require_user)):
        find_as_manager_or_uploader(meeting_id, user)
        if not store.retry(meeting_id):
            raise HTTPException(409, "Only a failed transcription can be retried.")
        meeting, role = access(meeting_id, user)
        return detail_view(meeting, role)

    @app.get("/api/meetings/{meeting_id}/audio")
    def audio(meeting_id: str, user=Depends(require_user)):
        meeting = find(meeting_id, user)
        if meeting["source_type"] != "audio":
            raise HTTPException(409, "This meeting was imported from a text transcript and has no audio recording.")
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
        # Mapped names (or anonymous labels) prefix each line when speakers exist.
        names = {item["speaker_id"]: item["name"] or item["speaker_id"] for item in store.list_speakers(meeting_id)}

        def line(segment):
            speaker = names.get(segment.get("speaker_id"))
            return f"{speaker}: {segment['text']}" if speaker else segment["text"]

        if format == "srt":
            if any(
                segment["start"] is None or segment["end"] is None or segment["end"] <= segment["start"]
                for segment in meeting["segments"]
            ):
                raise HTTPException(409, "SRT export requires timestamp ranges; this transcript does not contain them.")
            content = "\n\n".join(f"{i+1}\n{timestamp(s['start'], True)} --> {timestamp(s['end'], True)}\n{line(s)}"
                                    for i, s in enumerate(meeting["segments"]))
        else:
            content = meeting["title"] + "\n\n" + "\n".join(
                f"[{timestamp(s['start'])}] {line(s)}" if s["start"] is not None else line(s)
                for s in meeting["segments"]
            )
        return Response(content + "\n", media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="decisiontrail-{meeting_id[:8]}.{format}"'})

    register_tracking_routes(app, SimpleNamespace(
        store=store, auth=auth, directory=directory, require_user=require_user, require_admin=require_admin,
        project_role=project_role, require_manager=require_manager, access=access, valid_id=valid_id,
        project_member=project_member, effective_settings=effective_settings, decision_access=decision_access,
        detail_view=detail_view, ollama_url=OLLAMA_BASE_URL,
    ))

    frontend = ROOT / "frontend" / "dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()
