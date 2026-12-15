"""Single local worker. Database jobs survive API and worker restarts."""
import logging
import threading
import time

from filelock import FileLock, Timeout

from datetime import date

from .config import (DATA_DIR, DETECTOR_DIR, DEVICE, COMPUTE_TYPE, DIARIZATION_MODEL_DIR, DIARIZATION_THRESHOLD, MODEL,
                     OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT, prepare_data)
from .diarization import DiarizationError
from .store import Store, now
from . import backup as backups
from .extraction import LocalModelUnavailable, InvalidModelOutput, ollama_models
from .pipeline import check_all_overdue, has_anonymous_labels, process_meeting
from .transcription import AudioError, WhisperEngine, normalize_audio, validate_gpu_runtime
from .cleanup import cleanup_meeting, cleanup_pending

logger = logging.getLogger(__name__)


class JobDeleted(Exception):
    """An owner removed this job while the worker was processing it."""


def next_pipeline(segments):
    """After transcription: map speakers first when there are anonymous labels (REQ-14, REQ-18)."""
    if not segments:
        return "processed"
    return "awaiting_mapping" if has_anonymous_labels(segments) else "extraction_queued"


def process_job(store, meeting, data_dir, engine, cpu_fallback=None):
    """Transcribe one meeting. ``cpu_fallback`` returns a CPU engine for the single retry (UC-03)."""
    started = time.perf_counter()
    meeting_id = meeting["id"]
    source = data_dir / "uploads" / meeting_id
    audio = data_dir / "audio" / f"{meeting_id}.wav"
    def check_exists():
        if store.get(meeting_id) is None:
            raise JobDeleted()
    try:
        check_exists()
        duration = normalize_audio(source, audio)
        check_exists()
        store.update(meeting_id, duration=duration)

        def progress(value, stage):
            check_exists()
            store.update(meeting_id, progress=value, stage=stage)

        fallback_fields = {}
        try:
            segments = engine.transcribe(audio, meeting["model"], progress)
        except (JobDeleted, AudioError):
            raise
        except Exception:
            if cpu_fallback is None or getattr(engine, "device", "cpu") == "cpu":
                raise
            # SRS UC-03: retry once in CPU mode. This is recorded on the meeting; it is still local.
            logger.exception("GPU transcription failed for meeting %s; retrying once on the CPU", meeting_id)
            store.update(meeting_id, stage="GPU transcription failed; retrying once on the CPU", progress=0,
                         fallback_device="cpu")
            engine = cpu_fallback()
            segments = engine.transcribe(audio, meeting["model"], progress)
            fallback_fields = {"fallback_device": "cpu"}
        check_exists()
        speaker_fields = {}
        if segments and getattr(engine, "diarization_enabled", False):
            progress(99, "Identifying anonymous speakers locally")
            try:
                segments = engine.diarize(audio, segments, meeting.get("speaker_count"))
                speaker_fields = {"diarization": engine.diarization_backend, "diarized_at": now()}
            except Exception as exc:
                # The transcript is still valid. Keep it and let a person retry
                # speaker identification from the Speakers tab.
                logger.exception("Speaker identification failed for meeting %s", meeting_id)
                speaker_fields = {"speaker_job": "failed", "speaker_error": diarization_message(exc)}
            check_exists()
        store.update(meeting_id, status="completed", stage="Transcript ready" if segments else "No speech detected",
                     progress=100, segments=segments, processing_seconds=round(time.perf_counter() - started, 2),
                     finished_at=now(), pipeline=next_pipeline(segments), **speaker_fields, **fallback_fields)
    except JobDeleted:
        logger.info("Stopped deleted meeting %s", meeting_id)
    except AudioError as exc:
        store.update(meeting_id, status="failed", stage="Audio needs attention", error=str(exc), finished_at=now())
    except Exception:
        logger.exception("Transcription failed for meeting %s", meeting_id)
        store.update(meeting_id, status="failed", stage="Transcription could not finish",
                     error="Check that the speech model is downloaded and the worker has enough memory. See the worker log, then retry.",
                     finished_at=now())
    finally:
        if store.get(meeting_id) is None:
            cleanup_meeting(store, data_dir, meeting_id)


def diarization_message(exc):
    if isinstance(exc, DiarizationError):
        return str(exc)
    return "Speaker identification could not finish. See the worker log, then try again from the Speakers tab."


def process_speaker_job(store, meeting, data_dir, engine):
    """Identify speakers again on a completed audio meeting without re-transcribing."""
    meeting_id = meeting["id"]
    audio = data_dir / "audio" / f"{meeting_id}.wav"
    try:
        if not getattr(engine, "diarization_enabled", False):
            raise DiarizationError("Speaker identification is not set up. Download the local diarization model first.")
        if not audio.is_file():
            raise DiarizationError("The normalized recording for this meeting is missing.")
        # Labels are recomputed from the audio; text, timing and segment IDs are kept.
        plain = [{key: value for key, value in item.items() if key != "speaker_id"} for item in meeting["segments"]]

        def progress(fraction):
            store.update(meeting_id, speaker_progress=round(min(99.0, fraction * 100), 1))

        segments = engine.diarize(audio, plain, meeting.get("speaker_count"), progress)
        if store.get(meeting_id) is None:
            return
        if store.finish_diarization(meeting_id, segments, engine.diarization_backend) and \
                meeting.get("pipeline") in (None, "awaiting_mapping", "extraction_queued") and has_anonymous_labels(segments):
            store.update(meeting_id, pipeline="awaiting_mapping")
    except Exception as exc:
        logger.exception("Speaker identification failed for meeting %s", meeting_id)
        if store.get(meeting_id) is not None:
            store.fail_diarization(meeting_id, diarization_message(exc))
    finally:
        if store.get(meeting_id) is None:
            cleanup_meeting(store, data_dir, meeting_id)


def current_settings(store):
    return store.get_settings({"whisper_model": MODEL, "extraction_model": OLLAMA_MODEL, "detector_dir": DETECTOR_DIR})


class Housekeeping:
    """Hourly overdue checks, a daily automatic backup and retries of Extraction Pending meetings."""

    def __init__(self, store, data_dir):
        self.store, self.data_dir = store, data_dir
        self.next_overdue = 0.0
        self.overdue_day = None
        self.next_backup_check = 0.0
        self.next_pending_retry = time.monotonic() + 60

    def run(self):
        clock = time.monotonic()
        if clock >= self.next_overdue or self.overdue_day != date.today():
            self.overdue_day = date.today()
            self.next_overdue = clock + 3600
            try:
                check_all_overdue(self.store)
            except Exception:
                logger.exception("Overdue check failed; it will run again next cycle")
        if clock >= self.next_backup_check:
            self.next_backup_check = clock + 3600
            age = backups.latest_age_hours(self.data_dir)
            if age is None or age >= 24:
                try:
                    entry = backups.create_backup(self.data_dir, self.store.path, "daily", "worker")
                    self.store.set_flag("last_automatic_backup", entry["created_at"])
                    self.store.system_audit(None, "backup", entry["name"], "created", {"kind": "daily"})
                    logger.info("Daily backup %s written", entry["name"])
                except Exception:
                    logger.exception("Daily backup failed; it will be retried in an hour")
        if clock >= self.next_pending_retry:
            self.next_pending_retry = clock + 900
            pending = self.store.list_all_pending()
            if pending:
                try:
                    ollama_models(OLLAMA_BASE_URL)
                except (LocalModelUnavailable, InvalidModelOutput, ValueError):
                    return
                for meeting_id in pending:
                    self.store.request_extraction(meeting_id)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    prepare_data()
    validate_gpu_runtime(DEVICE, COMPUTE_TYPE)
    try:
        with FileLock(str(DATA_DIR / "worker.lock"), timeout=0):
            store = Store(DATA_DIR / "decisiontrail.db")
            store.recover()
            stop = threading.Event()

            def heartbeat():
                while not stop.is_set():
                    store.heartbeat()
                    stop.wait(5)

            threading.Thread(target=heartbeat, daemon=True).start()
            engine = WhisperEngine(DATA_DIR / "models", DEVICE, COMPUTE_TYPE, DIARIZATION_MODEL_DIR,
                                   DIARIZATION_THRESHOLD)
            logger.info("Worker ready: %s / %s; speaker identification %s", DEVICE, COMPUTE_TYPE,
                        f"from {DIARIZATION_MODEL_DIR}" if DIARIZATION_MODEL_DIR else "not configured")
            cpu_engine = {}

            def cpu_fallback():
                if "engine" not in cpu_engine:
                    cpu_engine["engine"] = WhisperEngine(DATA_DIR / "models", "cpu", "int8", DIARIZATION_MODEL_DIR,
                                                         DIARIZATION_THRESHOLD)
                return cpu_engine["engine"]

            housekeeping = Housekeeping(store, DATA_DIR)
            try:
                while True:
                    if store.get_flag("maintenance", False):
                        time.sleep(2)  # UC-15: no new work while a backup is restored
                        continue
                    cleanup_pending(store, DATA_DIR)
                    housekeeping.run()
                    meeting = store.claim()
                    if meeting:
                        process_job(store, meeting, DATA_DIR, engine, cpu_fallback if DEVICE != "cpu" else None)
                        continue
                    speaker_job = store.claim_speaker_job()
                    if speaker_job:
                        process_speaker_job(store, speaker_job, DATA_DIR, engine)
                        continue
                    extraction_job = store.claim_extraction_job()
                    if extraction_job:
                        logger.info("Processing decisions for meeting %s", extraction_job["id"])
                        summary = process_meeting(store, extraction_job, current_settings(store), OLLAMA_BASE_URL,
                                                  OLLAMA_TIMEOUT)
                        logger.info("Decision processing for %s finished: %s", extraction_job["id"], summary)
                    else:
                        time.sleep(1)
            finally:
                stop.set()
    except Timeout:
        raise SystemExit("A DecisionTrail worker is already running for this data directory.")


if __name__ == "__main__":
    main()
