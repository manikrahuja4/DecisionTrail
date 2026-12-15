"""Build a local, reproducible code-study snapshot without importing the application.

Run from the repository root: python scripts/build_study_companion.py [--check]
Only the explicit source allowlist is read; no data/, work/, credentials or weights.
Notes describe syntax and project intent. They are not proof that code was executed.
"""
import argparse
import ast
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/MIDTERM_SOURCE_COMPANION.html"
TEMPLATE = Path(__file__).with_name("study_companion_template.html")

# These purposes are curated study notes. Line positions are derived from source.
PURPOSES = {
    "brand.tsx": {
        "BrandLogo": "Display the approved PNG through an SVG viewport that frames its transparent margins; CSS optionally gives it a white treatment.",
        "BrandMark": "Display the matching native SVG D/path favicon as the account-loading mark.",
    },
    "config.py": {
        "prepare_data": "Create only the configured uploads/audio/models directories; do not initialize accounts or download weights.",
    },
    "store.py": {
        "now": "Return a timezone-aware UTC ISO timestamp for database records.",
        "Store": "Keep meeting/job persistence behind one SQLite boundary; authentication also uses its connection helper.",
        "__init__": "Create meeting, heartbeat and pending-deletion tables, preserve legacy rows, migrate ownership and set schema version 3.",
        "connection": "Open a connection, commit on success, roll back on exception and always close; callers share this transaction scope.",
        "record": "Convert a SQLite row to a dictionary and deserialize its JSON segments; missing rows become None.",
        "create": "Insert a queued meeting with the server-selected owner and model, then read the saved row back.",
        "get": "Look up a meeting by bound UUID; this internal method does not perform account authorization.",
        "list": "Return only this owner's meetings, newest first, omitting transcript segments from library responses.",
        "update": "Allowlist column names, serialize segment JSON and bind values; UPDATE cannot recreate a deleted row.",
        "claim": "In one immediate transaction select the oldest queued row and mark it processing; return None when idle.",
        "delete": "Atomically recheck owner, enqueue file cleanup and remove the row; serialize against worker claiming.",
        "pending_deletions": "Read UUIDs whose audio files still need deletion; no transcript is kept in this table.",
        "finish_deletion": "Remove a cleanup entry only after both audio paths are absent.",
        "recover": "Requeue existing processing rows after worker restart; inference restarts rather than resuming a segment.",
        "retry": "Reset only a failed row to queued and report whether exactly one row changed.",
        "heartbeat": "Persist a worker timestamp; this signals liveness, not successful model inference.",
        "worker_alive": "Consider a saved worker heartbeat recent for less than 20 seconds.",
    },
    "main.py": {
        "timestamp": "Convert seconds into clock text; SRT also includes comma-separated milliseconds.",
        "create_app": "Assemble directories, Store, Auth, security middleware, HTTP routes and optional built frontend.",
        "protect_request": "Require the write header and reject untrusted supplied origins; set response protection headers.",
        "validation_error": "Return broad validation feedback without echoing submitted credentials.",
        "require_user": "Resolve the session cookie or reject with 401; a dependency on protected endpoints.",
        "signed_in": "Issue a revocable session, set its HttpOnly cookie and return public user fields.",
        "auth_status": "Expose whether first-owner setup is still required, without returning the setup code.",
        "me": "Return the already authenticated public user.",
        "register": "Throttle registration, create the account and issue a session; first-owner proof is enforced in Auth.",
        "login": "Apply IP/email attempt limits, verify credentials and issue a session.",
        "logout": "Revoke the supplied current session and clear its browser cookie.",
        "find": "Validate UUID and ownership, returning the same 404 for missing and other-user meetings.",
        "health": "Expose model/device/limits and recent worker heartbeat to authenticated clients.",
        "meetings": "List only the authenticated owner's meeting metadata.",
        "upload": "Validate metadata, stream bounded bytes under a fresh UUID, create a durable queued row and return 202.",
        "detail": "Return the owner's full meeting and saved segments through the shared authorization lookup.",
        "delete_meeting": "Authorize, remove the row transactionally and return empty 204; processing-file cleanup belongs to the worker.",
        "retry": "Authorize and reset a failed job; reject other states with 409.",
        "audio": "Serve only the owner's completed normalized WAV, not the original upload.",
        "export": "Format saved segments as TXT or SRT; exporting never invokes speech inference.",
    },
    "worker.py": {
        "JobDeleted": "Internal cooperative cancellation signal, distinct from invalid audio or model failure.",
        "process_job": "Check cancellation, normalize, run local inference, save results/errors and finally clean deleted jobs.",
        "check_exists": "Stop at this checkpoint if the owner removed the row; cancellation is not instantaneous native-code interruption.",
        "progress": "Check deletion before persisting a stage/progress update.",
        "main": "Acquire the single-worker file lock, recover jobs, run a heartbeat thread and process one job at a time.",
        "heartbeat": "Refresh liveness every five seconds until the worker stop event is set.",
    },
    "cleanup.py": {
        "cleanup_meeting": "Validate UUID and unlink exactly uploads/UUID and audio/UUID.wav; retain pending entry if either path is locked.",
        "cleanup_pending": "Retry durable cleanup between jobs on the single worker, away from its decoder/inference.",
    },
    "transcription.py": {
        "AudioError": "Expected invalid/empty/overlong audio failure that can be shown to the user.",
        "normalize_audio": "Decode the first audio stream into mono 16 kHz signed 16-bit PCM, counting samples to enforce 60 minutes.",
        "write_frames": "Count resampled samples before writing PCM bytes; reject excessive duration independently of metadata.",
        "WhisperEngine": "Wrap local faster-whisper inference and reuse the loaded model for subsequent jobs.",
        "__init__": "Store model-cache path and compute settings; model loading is lazy, on the first job.",
        "transcribe": "Load only local weights, convert normalized PCM to float32, iterate English ASR segments and report timeline progress.",
    },
    "auth.py": {
        "digest": "SHA-256 for high-entropy session/setup tokens and throttle keys, not for human-password storage.",
        "password_hash": "Generate a random salt and derive a PBKDF2-SHA256 key with 600,000 iterations.",
        "password_matches": "Parse the stored password format, recompute its key and compare with compare_digest.",
        "Credentials": "Pydantic request schema for email/password; login accepts existing passwords down to one character.",
        "valid_email": "Trim/lowercase the identifier and check simple syntax; this is not email verification.",
        "Registration": "Extend credentials with name/setup proof and a stronger registration password requirement.",
        "valid_name": "Reject whitespace-only names and store the trimmed name.",
        "valid_password": "Require at least 12 characters when registering; the schema caps length at 128.",
        "Auth": "Manage local accounts, one-time first-owner setup, throttling and revocable opaque sessions.",
        "__init__": "Create auth tables and a one-time setup code if no user exists; make a dummy password hash for unknown-account checks.",
        "setup_required": "Check whether the installation has zero accounts.",
        "throttle": "Count fixed-window attempts in a transaction using a hashed bucket; return 429 after the configured limit.",
        "public_user": "Return only id/name/email; never send the stored password hash to the browser.",
        "register": "Check first-owner proof, insert account, adopt unowned legacy rows and consume setup proof atomically.",
        "login": "Read the account and verify its hash, doing dummy password work for unknown emails; use a generic failure.",
        "new_session": "Generate an opaque token, persist only its hash with 12-hour expiry and replace the previous browser token.",
        "current_user": "Join a nonexpired session hash to its user and return public fields, or None.",
        "logout": "Delete the current token's hashed session row.",
    },
    "main.tsx": {
        "api": "Fetch with the write header, signal 401 expiry, surface errors and handle empty 204 without JSON parsing.",
        "Badge": "Translate implemented transcription job states into readable UI labels.",
        "App": "Coordinate the real meeting library, account-lifetime caches, refresh effects, workspace routes and dialogs.",
        "navigate": "Change the workspace page through history and close mobile navigation.",
        "openPanel": "Open a labelled example record while retaining the underlying workspace route.",
        "shortcuts": "Toggle Ctrl/Cmd+K search and close the mobile menu on Escape.",
        "trap": "Keep keyboard Tab within the open mobile navigation drawer.",
        "refresh": "Refresh data inside this effect; read the enclosing library/detail effect for its distinct timing and cleanup.",
        "openMeeting": "Use a cached transcript when available and route to the real meeting ID.",
        "DeleteMeetingDialog": "Confirm irreversible meeting removal; focus Cancel, guard busy actions and preserve errors.",
        "UploadDialog": "Collect file/title and send FormData with XHR transfer progress; inference happens later in the worker.",
        "MeetingDetail": "Render job stage/failure or saved searchable segments with WAV playback and exports; other tabs remain previews.",
        "choose": "Validate a selected/dropped file before updating the form; the server revalidates input.",
        "submit": "Send multipart audio through XHR with the write header, progress and error callbacks; inference runs in the worker.",
        "seek": "Set the normalized WAV playback time and call play; catch browser playback errors.",
    },
    "auth.tsx": {
        "currentAuthPage": "Recognize the login/register hash that identifies the displayed account form.",
        "currentWorkspaceRoute": "Accept only a known local workspace page as an in-memory return route; this is not API authorization.",
        "writeRoute": "Push/replace the local hash and discard contextual panel state when crossing the account boundary.",
        "rememberRoute": "Keep an interrupted protected hash and its known account ID only in memory.",
        "enterWorkspace": "Resume a permitted pending/current route or Overview; discard another known account's pending destination.",
        "showAuth": "Make the login/register form state and browser hash agree.",
        "guardRoute": "Correct signed-out private hashes after Back/hash navigation; authenticated users leave account-only URLs.",
        "AuthGate": "Separate checking/signed-out/signed-in states and synchronize tabs; version checks reject stale session responses.",
        "refresh": "Read session/setup concurrently and retain an existing workspace on a transient connectivity error.",
        "broadcast": "Notify same-origin tabs that account state changed; the server still authorizes every request.",
        "signOut": "Revoke the server session before clearing private UI and broadcasting the change.",
        "AuthScreen": "Render controlled registration/login fields and submit JSON to local auth endpoints.",
        "submit": "Validate confirmation, guard duplicate submission, send credentials and clear sensitive fields on success.",
    },
    "workspace.tsx": {
        "parseLocation": "Read the hash into a known page, optional real meeting and optional labelled example panel.",
        "useWorkspaceLocation": "Synchronize React navigation with hashchange/popstate and browser Back.",
        "go": "Encode the route and panel, push/replace history, track panel depth and update local route state.",
        "closePanel": "Go back by panel depth or replace a directly opened panel URL with its underlying page.",
        "WorkspaceProvider": "Provide shared navigation actions and a Map of account-lifetime UI preferences.",
        "useWorkspace": "Read workspace context and fail clearly outside its provider.",
        "useViewState": "Keep local React state synchronized with the workspace Map; nothing is written to localStorage or the server.",
    },
    "workspace-ui.tsx": {
        "CommandMenu": "Search loaded meetings, pages and optional example records with keyboard selection; this is not semantic retrieval.",
        "choose": "Run the selected navigation callback and close command search.",
        "RecordDrawer": "Display linked illustrative decisions/tasks/meetings in a native modal side panel with history-aware closing.",
    },
    "project-ui.tsx": {
        "StatePill": "Display an example state and optional derived marker; does not infer or change status.",
        "PreviewNotice": "Label illustrative data and let the user hide examples.",
        "Heading": "Reuse consistent page heading and action layout.",
        "Unconnected": "Show an honest empty state when the future backend module is unavailable.",
        "Disabled": "Disable an unconnected action, or open its authorized preview callback when supplied.",
        "PreviewDialog": "Show an explorable form with disabled Save; no project record is persisted.",
        "TranscriptImportPreview": "Illustrate future named text import; does not upload, parse or store text.",
        "ProjectScreen": "Dispatch the current route to a proposal page; meeting processing remains in main.tsx.",
        "Overview": "Combine real recent-meeting counts with clearly identified illustrative decisions and tasks.",
        "DecisionFilters": "Control browser-side query, state and owner filters over fixture records.",
        "Decisions": "Filter and open illustrative decisions; overdue is separate from the seven lifecycle states.",
        "DecisionDetail": "Show authored evidence/history/linked tasks and a correction preview, not extracted evidence.",
        "TaskForm": "Illustrate create/edit fields without saving or assigning real tasks.",
        "Tasks": "Switch fixture tasks between list/board and remembered filters.",
        "Graph": "Render/select/zoom a fixed SVG dependency illustration and example impact path; no graph database or propagation engine.",
        "Alerts": "Display labelled sample alerts linked to illustrative decisions.",
        "ReviewQueue": "Illustrate unresolved evidence/link review with unconnected approval actions.",
        "Members": "Show the current account alongside optional sample members; invitations/roles are not implemented.",
        "Settings": "Show actual configured transcription context and clearly unconnected project settings.",
        "MeetingPreview": "Show future speaker/decision/task/cross-meeting tabs separate from the real transcript.",
        "ProjectGuide": "Explain available and planned workflows with navigation shortcuts.",
    },
    "evaluate.py": {"wer": "Tokenize/lowercase both texts and compute word edit distance with two DP rows; divide by nonempty reference count."},
    "download_model.py": {"main": "Explicit setup-time model download into the configured cache; never called silently during transcription."},
}

FILES = {
    "backend/app/config.py": "Configuration and bounded-input constants.",
    "backend/app/auth.py": "Authentication, local owner setup, sessions and throttling.",
    "backend/app/store.py": "SQLite persistence, durable queue and deletion transactions.",
    "backend/app/transcription.py": "Local audio decoding and actual speech-model wrapper.",
    "backend/app/worker.py": "Separate single-worker process and cooperative cancellation.",
    "backend/app/cleanup.py": "Durable source/WAV cleanup for explicit meeting deletion.",
    "backend/app/main.py": "HTTP contracts, authorization, exports and frontend serving.",
    "frontend/src/auth.tsx": "Account screen and session-aware workspace gate.",
    "frontend/src/brand.tsx": "Approved logo presentation, shared between account screens and the workspace; no inference behavior.",
    "frontend/src/main.tsx": "Working recording/transcript workflow and application shell.",
    "frontend/src/workspace.tsx": "Connected routes, browser history and view memory.",
    "frontend/src/workspace-ui.tsx": "Command search and contextual record panel.",
    "frontend/src/project-data.ts": "Authored illustrative fixtures, types and page navigation; never model output.",
    "frontend/src/project-ui.tsx": "Complete proposal interface with explicit preview boundaries.",
}


def source_paths():
    patterns = ["backend/app/*.py", "backend/tests/*.py", "frontend/src/*.tsx", "frontend/src/*.ts",
                "frontend/src/*.css", "frontend/tests/*.ts"]
    paths = {p.relative_to(ROOT).as_posix() for pattern in patterns for p in ROOT.glob(pattern)}
    paths.update(["scripts/download_model.py", "scripts/evaluate.py", "setup.ps1", "start.ps1", ".gitignore", "AGENTS.md", "README.md",
                  "frontend/index.html", "frontend/public/favicon.svg", "frontend/package.json", "frontend/package-lock.json",
                  "frontend/tsconfig.json", "frontend/vite.config.ts", "frontend/playwright.config.ts", "backend/requirements.txt",
                  "backend/requirements-lock.txt", "docs/PROJECT_SPEC.md", "docs/UI_SCOPE.md", "docs/ROADMAP.md", "docs/STATUS.md", "docs/MIDTERM_DEMO.md"])
    return sorted(paths, key=lambda p: (list(FILES).index(p) if p in FILES else len(FILES), p))


def purpose(path, name):
    if name.startswith("test_"):
        return "Test contract: " + name.removeprefix("test_").replace("_", " ") + ". Read its assertions and fixture boundaries; a test definition is not evidence of a fresh passing run."
    return PURPOSES.get(Path(path).name, {}).get(name, "Read this helper with its callers, inputs, returned value and failure paths.")


def typescript_symbols(sources):
    node = shutil.which("node")
    compiler = ROOT / "frontend/node_modules/typescript"
    if not node or not compiler.is_dir():
        raise SystemExit("Install Node.js and run npm ci inside frontend/ before rebuilding the code companion (TypeScript AST required).")
    script = """
const ts=require(process.argv[1]);let input='';
process.stdin.setEncoding('utf8');process.stdin.on('data',s=>input+=s);
process.stdin.on('end',()=>{const out={};
for(const [path,source] of Object.entries(JSON.parse(input))){
const file=ts.createSourceFile(path,source,ts.ScriptTarget.Latest,true,path.endsWith('.tsx')?ts.ScriptKind.TSX:ts.ScriptKind.TS);
const rows=[],jsx={};function visit(n){const line=file.getLineAndCharacterOfPosition(n.getStart(file)).line+1;
if(ts.isFunctionDeclaration(n)&&n.name){rows.push({name:n.name.text,line,end:file.getLineAndCharacterOfPosition(n.getEnd()).line+1});}
if(ts.isJsxOpeningElement(n)||ts.isJsxSelfClosingElement(n)){(jsx[line]??=[]).push(n.tagName.getText(file));}
ts.forEachChild(n,visit);}visit(file);out[path]={symbols:rows,jsx};
}process.stdout.write(JSON.stringify(out));});
"""
    result = subprocess.run([node, "-e", script, str(compiler)], input=json.dumps(sources), capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(result.stdout)


def symbols_for(path, source, ts_symbols):
    if path.endswith(".py"):
        tree = ast.parse(source)
        return [{"name": n.name, "line": min([n.lineno] + [d.lineno for d in n.decorator_list]), "end": n.end_lineno,
                 "purpose": purpose(path, n.name)} for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    if path.endswith((".tsx", ".ts")):
        return [{**symbol, "purpose": purpose(path, symbol["name"])} for symbol in ts_symbols[path]["symbols"]]
    return []


RULES = [
    ("BEGIN IMMEDIATE", "Acquire the SQLite write transaction before reading; claiming and deletion are serialized."),
    ("user_version=3", "Schema version 3 includes durable pending file deletion, alongside the ownership migration."),
    ("pending_deletions", "The cleanup queue retains only a UUID, so file removal can survive locks and restart."),
    ("owner_id", "Ownership data: API access must derive the acting user from the session, not a user-supplied owner field."),
    ("local_files_only=True", "Require previously downloaded local weights; missing weights fail instead of a network fallback."),
    ("np.frombuffer", "Interpret little-endian signed 16-bit PCM, cast to float32 and divide by 32768; this scales amplitude, not denoising."),
    ("resample(None)", "Flush delayed samples buffered by the resampler at end of input."),
    ("nonlocal samples", "Update the enclosing decoder's shared sample counter rather than creating a new local variable."),
    ("MAX_AUDIO_SECONDS * 16000", "Bound duration using actual decoded sample count, independent of compressed size/metadata."),
    ("segment.end / max", "Timeline progress is guarded against division by zero and capped at 99 until final persistence; not accuracy or ETA."),
    ("vad_filter=True", "Enable speech-activity filtering; this does not identify speakers."),
    ("pbkdf2_hmac", "Expensive salted password derivation; different from fast hashing of random session tokens."),
    ("compare_digest", "Use a comparison designed to reduce timing leakage; this alone does not prove all side channels absent."),
    ("httponly=True", "Keep the cookie token unavailable to browser JavaScript; authentication does not encrypt audio on disk."),
    ("new_session", "Persist only the opaque token's hash and expiry; the raw token goes to the browser cookie."),
    ("status_code=204", "Deletion succeeds without a response body; clients must not require JSON here."),
    ("response.status === 204", "Avoid JSON parsing for a successful empty deletion response."),
    ("previous_status != \"processing\"", "A processing worker may still create/hold the WAV; let that worker own final cleanup."),
    ("check_exists()", "Cooperative cancellation checkpoint; a removed database row stops this job before further useful work."),
    ("missing_ok=True", "Missing files are acceptable; repeating cleanup is safe for an already removed path."),
    ("except OSError", "A locked/unremovable file leaves the cleanup UUID durable for a later worker attempt."),
    ("FileLock(", "Only one worker may own this data directory; the lock is separate from SQLite transactions."),
    ("threading.Thread", "A separate heartbeat thread can remain alive even if model inference is stalled."),
    ("setTimeout(refresh, pending ? 2500 : 30000)", "Refresh after 2.5 seconds with active jobs or 30 seconds idle; this avoids constant idle churn."),
    ("setTimeout(refresh,1500)", "Poll this selected active job again after 1.5 seconds; completed details stop polling."),
    ("document.hidden", "Library refresh pauses in hidden tabs; focus/visibility can resume it."),
    ("AbortController", "Associate fetches with an abort signal so effect cleanup can cancel outstanding requests."),
    ("deletedIds", "Ignore stale responses for deleted IDs so removed records cannot reappear in the current UI."),
    ("meetingCache", "Account-lifetime memory for meeting details; clear deleted entries and discard on workspace unmount."),
    ("requestVersion === version.current", "Only the latest session-check generation may update account state."),
    ("version.current++", "Invalidate older session responses when login/logout/expiry changes the current account state."),
    ("BroadcastChannel", "Synchronize account changes between same-origin tabs; server checks still enforce access."),
    ("FormData", "Send file bytes and title as multipart fields rather than JSON."),
    ("XMLHttpRequest", "Use browser XHR for upload progress events; that percentage measures transfer only."),
    ("currentTime", "Seek/read the browser audio position in seconds; timestamp navigation does not rerun ASR."),
    ("showModal()", "Open the native dialog in the modal top layer, with browser focus containment."),
    ("panelDepth", "Track contextual record navigation so Back/Close returns to the underlying workspace."),
    ("pushState", "Update browser history without fetching another HTML page; the route does not bypass API authorization."),
    ("memory.set", "Remember this view preference only in the signed-in workspace Map."),
    ("disabledReason", "Unconnected project actions explain why saving is unavailable."),
    ("project-data", "Imported project records are isolated authored examples, not extraction from uploaded meetings."),
    ("Not extracted", "Explicit provenance label prevents an illustrative decision from being presented as inference."),
    ("createRoot", "Attach React to the HTML root; StrictMode development checks do not create backend workers."),
    ("assert ", "An assertion specifies expected behavior under this test's fixture; inspect whether inference is stubbed or real."),
    ("expect(", "Playwright assertion about browser/API behavior; a recorded pass is separate from this source definition."),
    ("monkeypatch", "Replace a dependency inside an isolated test, such as simulating a Windows file lock."),
    (".venv", "Use the repository's machine-specific Python environment; recreate it on another machine."),
]


CSS_PROPERTIES = {
    "display": "choose the layout mode", "position": "choose document/positioned layout behavior",
    "width": "set width", "height": "set height", "min-width": "bound minimum width", "max-width": "bound maximum width",
    "min-height": "bound minimum height", "max-height": "bound maximum height", "padding": "set inner spacing",
    "margin": "set outer spacing", "gap": "space flex/grid items", "grid-template-columns": "define grid tracks",
    "flex": "control flex growth/shrink/basis", "flex-direction": "choose the flex main axis", "flex-wrap": "control wrapping",
    "align-items": "align items on the cross axis", "justify-content": "distribute items on the main axis",
    "color": "set foreground/text color", "background": "paint the background", "background-color": "set background color",
    "font-family": "choose font fallbacks", "font-size": "set text size", "font-weight": "set text weight",
    "line-height": "set line spacing", "letter-spacing": "set character spacing", "text-align": "align inline content",
    "border": "set border width/style/color", "border-radius": "round corners", "box-shadow": "paint shadows",
    "overflow": "control clipped/scrolling overflow", "overflow-x": "control horizontal overflow",
    "overflow-wrap": "allow long text to wrap", "white-space": "control spaces/line breaks",
    "z-index": "set stacking order within the applicable stacking context", "inset": "set positioned offsets",
    "opacity": "set element transparency", "outline": "paint an outline without occupying layout space",
    "outline-offset": "space the outline from the border", "transform": "visually transform the element",
    "transition": "animate changes to the selected properties", "cursor": "choose the pointer indicator",
    "pointer-events": "control pointer targeting", "box-sizing": "choose how width includes padding/borders",
    "object-fit": "fit replaced content inside its box", "stroke": "set SVG stroke paint", "fill": "set SVG fill paint",
}


def css_declaration(value):
    prop, separator, setting = value.partition(":")
    if not separator:
        return value.strip()
    prop, setting = prop.strip(), setting.strip()
    meaning = "define a reusable CSS variable" if prop.startswith("--") else CSS_PROPERTIES.get(prop, "set " + prop.replace("-", " "))
    return f"{prop}: {setting} ({meaning})"


def line_notes(path, code, context, jsx_tags=None):
    s = code.strip()
    if not s:
        return ["Blank physical line separating nearby statements; no operation executes here."]
    if path.endswith(".css"):
        rules = re.findall(r"([^{}]+)\{([^{}]*)\}", s)
        notes = ["CSS presentation only. Read selector → declarations; later matching rules/specificity can override earlier ones."]
        if "@media" in s:
            notes.append("Media query condition: " + s[s.index("@media"):].split("{", 1)[0] + ". Nested selectors apply only when it matches.")
        if rules:
            notes.extend("Selector " + selector.strip() + " → " + "; ".join(css_declaration(v) for v in body.split(";") if v.strip()) for selector, body in rules)
        else:
            notes.append("This line opens/closes a CSS rule or contributes declarations to its surrounding selector.")
        return notes
    if path.endswith(".md"):
        return ["Project documentation, not executable logic. " + ("This heading organizes the following section." if s.startswith("#") else "Read the statement with its section and distinguish target requirements from implemented/validated behavior.")]
    if s.startswith(("#", "//", "/*", '"""')):
        return ["Comment/documentation: explains intent; it does not execute as application behavior."]
    notes = [explanation for token, explanation in RULES if token in code]
    if re.match(r"(?:from .+ import |import )", s):
        notes.insert(0, "Import dependencies/types/styles used by this module. Imports connect modules; model weights load separately in the worker.")
    elif re.match(r"(?:export )?(?:async )?(?:def|function|class) ", s):
        name = re.search(r"(?:def|function|class) (\w+)", s)[1]
        notes.insert(0, purpose(path, name))
    elif s.startswith("@") and path.endswith(".py"):
        notes.insert(0, "Decorator: configure the following route, validator, context manager or method before calls occur.")
    elif "SELECT " in code or "INSERT " in code or "UPDATE " in code or "DELETE " in code or "CREATE TABLE" in code:
        notes.insert(0, "SQL statement/schema fragment: read selected/changed table, WHERE guard and bound values together. Question-mark values are separate from SQL syntax.")
    elif "useState" in code or "useViewState" in code:
        notes.insert(0, "Declare/read component state and its setter; updates schedule a render. useViewState also remembers the value in workspace memory.")
    elif "useEffect" in code:
        notes.insert(0, "Run a side effect after render; inspect its dependency list and returned cleanup for timers/listeners/dialogs.")
    elif "useRef" in code:
        notes.insert(0, "Keep a mutable reference across renders; changing current alone does not schedule rendering.")
    elif path.endswith((".json", ".txt")):
        notes.insert(0, "Dependency/configuration entry: read the enclosing key/package and exact version/constraint. Lock metadata is generated installation data, not an application algorithm.")
    elif path.endswith(".ps1"):
        notes.insert(0, "PowerShell setup/launch step: read the command arguments, path and exit-code guard; it operates on this local installation.")
    elif re.match(r"(?:export )?type ", s):
        notes.insert(0, "TypeScript compile-time shape/union; it does not validate server JSON at runtime or create a database table.")
    elif s.startswith(("if ", "if(", "if (", "elif ", "else", "switch", "case ")):
        notes.insert(0, "Conditional branch: trace both the matching and nonmatching path using the surrounding function's purpose.")
    elif s.startswith(("return ", "return;", "return<")):
        notes.insert(0, "Return this result from the function; an early return skips later statements in this call.")
    elif s.startswith(("except", "catch", "finally", "try")):
        notes.insert(0, "Error/cleanup boundary: follow which errors are handled and which cleanup runs on success as well as failure.")
    elif s.startswith(("with ", "async with ")):
        notes.insert(0, "Context-managed resource scope; the manager closes/commits/rolls back when this block exits.")
    elif s.startswith(("for ", "while ")):
        notes.insert(0, "Loop over the sequence/condition; trace one iteration and the exit/cancellation condition.")
    elif s.startswith(("raise ", "throw ")):
        notes.insert(0, "Signal failure/cancellation to the enclosing exception handler or HTTP layer.")
    elif re.fullmatch(r"[}\]);,]+", s):
        notes.insert(0, "Close the enclosing block/object/call; pair this delimiter with its opener.")
    elif "=" in s:
        notes.insert(0, "Bind/update the named value from the expression on the right; read continuation lines as one statement.")
    tags = jsx_tags if jsx_tags is not None else (re.findall(r"<([A-Za-z][\w.]*)", code) if path.endswith((".html", ".svg")) else [])
    if tags:
        tags = list(dict.fromkeys(tags))
        notes.append("Rendered element/component tree: " + ", ".join(tags) + ". Lowercase names are DOM/SVG; uppercase names are components. Braces evaluate JavaScript in JSX.")
        for attr, text in [("onClick=", "Click handlers invoke the callbacks shown here; follow their state/navigation/API calls."),
                           ("onChange=", "Controlled inputs update state from user edits; preview input does not imply persisted data."),
                           (".map(", "Map each item to a rendered element; stable keys preserve item identity."),
                           ("aria-", "ARIA attributes label/state the control for assistive technology; inspect keyboard behavior too."),
                           ("disabled", "Disable the indicated control for its shown condition, such as busy processing or unavailable saving."),
                           ("className", "Connect the component to CSS selectors and conditional visual states.")]:
            if attr in code:
                notes.append(text)
    return list(dict.fromkeys(notes)) or ["Statement/continuation in " + context + ": follow its arguments and enclosing block; punctuation may continue onto the next physical line."]


def build_data():
    paths = source_paths()
    raw_sources = {path: (ROOT / path).read_bytes() for path in paths}
    ts_symbols = typescript_symbols({p: raw.decode("utf-8-sig") for p, raw in raw_sources.items() if p.endswith((".ts", ".tsx"))})
    data = []
    for path, raw in raw_sources.items():
        source = raw.decode("utf-8-sig")
        symbols = symbols_for(path, source, ts_symbols)
        lines = []
        for n, code in enumerate(source.splitlines(), 1):
            scopes = sorted((s for s in symbols if s["line"] <= n <= s["end"]), key=lambda s: s["end"] - s["line"], reverse=True)
            context = " → ".join(s["name"] for s in scopes) or "Module / configuration"
            jsx_tags = ts_symbols[path]["jsx"].get(str(n), []) if path.endswith((".ts", ".tsx")) else None
            lines.append({"line": n, "code": code, "context": context, "notes": line_notes(path, code, context, jsx_tags)})
        data.append({"path": path, "sha256": hashlib.sha256(raw).hexdigest(), "summary": FILES.get(path, summary_for(path)), "symbols": symbols, "lines": lines})
    return data


def summary_for(path):
    if "/tests/" in path:
        return "Isolated regression workflow; inspect setup, actions and assertions. Backend model calls are stubbed; only workflow.spec.ts runs actual speech inference."
    if path.endswith(".css"):
        return "Presentation rules: selectors, declarations, responsive breakpoints and accessibility states; no business authorization."
    if "lock" in path:
        return "Exact dependency-resolution snapshot; lower viva priority than handwritten code."
    if path.startswith("docs/") or path in ("README.md", "AGENTS.md"):
        return "Project context, constraints and recorded status; requirements and historical test evidence are distinct."
    return "Local setup, evaluation, entry point or build configuration; inspect each field/command with its enclosing context."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the checked-in HTML differs from its current source/notes/template; do not rewrite it.")
    parser.add_argument("--date", default=date.today().isoformat(), help="Snapshot label, YYYY-MM-DD; --check uses the existing snapshot label.")
    args = parser.parse_args()
    snapshot_date = date.fromisoformat(args.date).isoformat()
    if args.check:
        existing = OUTPUT.read_text(encoding="utf-8")
        snapshot_date = re.search(r'<meta name="snapshot-date" content="([0-9-]+)">', existing)[1]
    data = build_data()
    # Escape HTML-sensitive characters in the JSON script, even inside source comments.
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    result = TEMPLATE.read_text(encoding="utf-8").replace("@@DATE@@", snapshot_date).replace("@@SOURCE_DATA@@", payload)
    if args.check:
        if existing != result:
            raise SystemExit("Study companion is stale. Run python scripts/build_study_companion.py and review its notes.")
        print("PASS: source hashes, physical lines, file inventory, notes and HTML template match.")
    else:
        OUTPUT.write_text(result, encoding="utf-8", newline="\n")
        print(f"Built {OUTPUT.name}: {len(data)} files, {sum(len(f['lines']) for f in data)} physical lines; {snapshot_date}.")


if __name__ == "__main__":
    main()
