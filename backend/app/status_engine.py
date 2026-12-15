"""Decision lifecycle rules (SRS 4.7, REQ-28..REQ-32, proposal transitions T1-T15).

Pure functions only: the store applies the result atomically with its history
row. An update type that has no permitted transition from the current status
is never applied automatically; the caller sends it to the review queue.
"""

STATUSES = ("Active", "At Risk", "Blocked", "Delayed", "Completed", "Cancelled", "Superseded")
OPEN_STATUSES = frozenset({"Active", "At Risk", "Blocked", "Delayed"})
FINAL_STATUSES = frozenset({"Completed", "Cancelled", "Superseded"})

# The nine update types a verified statement can carry (REQ-25).
UPDATE_TYPES = ("progress", "risk", "blocker", "postponement", "completion",
                "cancellation", "change", "replacement", "no_relation")

# (current status, update type) -> (new status, transition id)
_TRANSITIONS = {
    ("Active", "risk"): ("At Risk", "T2"),
    ("At Risk", "progress"): ("Active", "T3"),
    ("At Risk", "blocker"): ("Blocked", "T4"),
    ("Active", "blocker"): ("Blocked", "T5"),
    ("Blocked", "progress"): ("Active", "T6"),
    ("Active", "postponement"): ("Delayed", "T7"),
    ("Delayed", "progress"): ("Active", "T8"),
    ("Blocked", "postponement"): ("Delayed", "T9"),
    ("At Risk", "postponement"): ("Delayed", "T10"),
    ("Active", "completion"): ("Completed", "T11"),
    ("Delayed", "completion"): ("Completed", "T12"),
    # Statements that leave the status where it is.
    ("Active", "progress"): ("Active", "T13"),
    ("At Risk", "risk"): ("At Risk", "T13"),
    ("Blocked", "blocker"): ("Blocked", "T13"),
    ("Delayed", "postponement"): ("Delayed", "T13"),
}


class TransitionNotAllowed(ValueError):
    """The update has no permitted automatic transition from the current status."""


def transition(current, update_type):
    """Return (new_status, transition_id) for an automatic update.

    Raises TransitionNotAllowed for unlisted changes (including any change to a
    final decision); returns None for ``no_relation``.
    """
    if update_type not in UPDATE_TYPES:
        raise ValueError(f"Unknown update type: {update_type}")
    if update_type == "no_relation":
        return None
    if current in FINAL_STATUSES:
        raise TransitionNotAllowed(f"{current} is final; only a Project Manager can re-open it.")
    if current not in OPEN_STATUSES:
        raise TransitionNotAllowed(f"Unknown current status {current!r}.")
    if update_type == "change":
        return current, "T13"
    if update_type == "cancellation":
        return "Cancelled", "T14"
    if update_type == "replacement":
        return "Superseded", "T15"
    if (current, update_type) in _TRANSITIONS:
        return _TRANSITIONS[(current, update_type)]
    raise TransitionNotAllowed(f"{current} cannot change on a {update_type} statement automatically.")


def allowed(current, update_type):
    try:
        transition(current, update_type)
        return True
    except TransitionNotAllowed:
        return False


def manual_change_allowed(current, new_status, is_manager, reason):
    """Validate a manual status change (REQ-32, BR-2). Returns an error message or None."""
    if new_status not in STATUSES:
        return "Choose one of the seven decision statuses."
    if not is_manager:
        return "Only a Project Manager can change a decision's status."
    if not (reason or "").strip():
        return "Give a reason for the status change; it is kept in the decision history."
    if new_status == current:
        return f"The decision is already {current}."
    return None


def is_overdue(deadline, status, today):
    """Overdue is a date flag, never a status (BR-3): deadline passed and not final."""
    return bool(deadline) and status not in FINAL_STATUSES and str(deadline)[:10] < today.isoformat()
