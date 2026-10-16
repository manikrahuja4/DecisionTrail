"""Single local worker. Database jobs survive API and worker restarts."""
import logging
import threading
import time

from filelock import FileLock, Timeout

from .config import DATA_DIR, DEVICE, COMPUTE_TYPE, prepare_data
from .store import Store, now
from .transcription import AudioError, WhisperEngine, normalize_audio

logger = logging.getLogger(__name__)


def process_job(store, meeting, data_dir, engine):
    started = time.perf_counter()
    meeting_id = meeting["id"]
    source = data_dir / "uploads" / meeting_id
    audio = data_dir / "audio" / f"{meeting_id}.wav"
    try:
        duration = normalize_audio(source, audio)
        store.update(meeting_id, duration=duration)

        def progress(value, stage):
            store.update(meeting_id, progress=value, stage=stage)

        segments = engine.transcribe(audio, meeting["model"], progress)
        store.update(meeting_id, status="completed", stage="Transcript ready" if segments else "No speech detected",
                     progress=100, segments=segments, processing_seconds=round(time.perf_counter() - started, 2),
                     finished_at=now())
    except AudioError as exc:
        store.update(meeting_id, status="failed", stage="Audio needs attention", error=str(exc), finished_at=now())
    except Exception:
        logger.exception("Transcription failed for meeting %s", meeting_id)
        store.update(meeting_id, status="failed", stage="Transcription could not finish",
                     error="Check that the speech model is downloaded and the worker has enough memory. See the worker log, then retry.",
                     finished_at=now())


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    prepare_data()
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
            engine = WhisperEngine(DATA_DIR / "models", DEVICE, COMPUTE_TYPE)
            logger.info("Worker ready: %s / %s", DEVICE, COMPUTE_TYPE)
            try:
                while True:
                    meeting = store.claim()
                    if meeting:
                        process_job(store, meeting, DATA_DIR, engine)
                    else:
                        time.sleep(1)
            finally:
                stop.set()
    except Timeout:
        raise SystemExit("A DecisionTrail worker is already running for this data directory.")


if __name__ == "__main__":
    main()
