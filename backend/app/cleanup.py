"""Remove only the source and normalized audio belonging to an explicitly deleted meeting."""
import logging
from uuid import UUID

logger = logging.getLogger(__name__)


def cleanup_meeting(store, directory, meeting_id):
    # IDs originate from the server, but validate durable cleanup entries as well.
    UUID(meeting_id)
    complete = True
    for path in (directory / "uploads" / meeting_id, directory / "audio" / f"{meeting_id}.wav"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            # Windows playback/decoding handles may still be open. Keep the entry
            # durable so the single worker can retry once those handles close.
            complete = False
            logger.debug("File cleanup will be retried for meeting %s", meeting_id)
    if complete:
        store.finish_deletion(meeting_id)
    return complete


def cleanup_pending(store, directory):
    # Only call from the single worker between jobs, never concurrently with
    # its own decoder/inference. API deletion of processing jobs defers here.
    for meeting_id in store.pending_deletions():
        cleanup_meeting(store, directory, meeting_id)
