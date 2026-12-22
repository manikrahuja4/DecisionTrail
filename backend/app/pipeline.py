"""Decision pipeline run by the local worker after transcription and speaker mapping.

UC-05  extraction: each 20-utterance window goes to the local model with a fixed
       JSON schema; invalid output is retried twice and then sent to the review
       queue. Owners are resolved with the proposal's rules, names are matched to
       participants and members, and relative deadlines become calendar dates.
       Decisions are saved as Active (T1) with their source sentence.
       With a decision line model set (System Settings), the focused model first judges
       every line, and only the spans it marks go to the extraction model.
UC-06  linking: statements are matched to earlier open decisions and tasks.
UC-07  status inference: verified updates apply only transitions T1-T15.
UC-09  propagation: Blocked/Cancelled/Superseded upstream decisions raise derived
       At Risk alerts on their open dependants (the stored status is unchanged).
UC-10  alerts and the Overdue date flag.
"""
import difflib
import logging
import re
from datetime import date, datetime, timezone
from uuid import uuid4

from . import status_engine
from .dates import normalise_model_deadline, resolve_deadline
from .decision_lines import DEFAULT_CUTOFF, DEFAULT_REVIEW_CUTOFF, find_spans
from .detector import DecisionDetector, DetectorUnavailable
from .extraction import InvalidModelOutput, LocalModelUnavailable, extract_decisions
from .graph import downstream_of
from .linking import (decision_excerpt, embedder, retrieve, tokens, verify_decision_with_model, verify_with_keywords,
                      verify_with_model)
from .owners import VAGUE, owner_for
from .store import DependencyError
from .task_extraction import check_task, find_tasks

logger = logging.getLogger(__name__)

CHUNK = 20            # the window size the QLoRA model was trained on
ATTEMPTS = 3          # one try plus two retries (UC-05 exception flow)
NUM_CTX = 4096
SPAN_CONTEXT = 3      # lines of context around a detected span for the language model

_detectors = {}


def load_detector(folder):
    """The installed decision-line detector, or None (then extraction reads every window)."""
    if not folder:
        return None
    if folder not in _detectors:
        try:
            _detectors[folder] = DecisionDetector(folder)
        except DetectorUnavailable:
            return None  # not installed: not cached, so installing it later works without a restart
        except Exception:  # a damaged model must not stop extraction
            logger.exception("The decision detector in %s could not be loaded", folder)
            return None
    return _detectors[folder]


def _without_speaker(utterance):
    text, speaker = utterance["text"].strip(), (utterance.get("speaker_name") or "").strip()
    return text[len(speaker) + 1:].strip() if speaker and text.startswith(f"{speaker}:") else text


def span_windows(segments, spans):
    """[(window with context lines, {"ids": span segment ids, "score": score})] for (first, last, score) spans."""
    windows = []
    for first, last, score in spans:
        window = segments[max(0, first - SPAN_CONTEXT):last + 1 + SPAN_CONTEXT]
        windows.append((window, {"ids": [item["id"] for item in segments[first:last + 1]], "score": score}))
    return windows


def extraction_windows(segments, settings):
    """[(window segments, span segment ids or None)]: detected spans with context, else fixed chunks."""
    # The worker passes its detector folder in the settings; without one (e.g. tests) every window is read.
    detector = load_detector(settings.get("detector_dir")) if settings.get("use_detector", True) else None
    if detector is None:
        return [(chunk, None) for chunk in _chunks(segments, CHUNK)], None
    threshold = settings.get("detector_threshold")
    spans = detector.spans([(item.get("speaker_name"), item["text"]) for item in segments],
                           float(threshold) if threshold not in (None, "") else None)
    return span_windows(segments, spans), detector


def decision_line_windows(store, meeting_id, segments, settings, ollama_url, timeout):
    """Step 1 with the decision line model (System Settings): spans of lines it judges settled, as windows."""
    cutoff = settings.get("decision_line_threshold")
    cutoff = float(cutoff) if cutoff not in (None, "") else DEFAULT_CUTOFF
    review_cutoff = settings.get("decision_line_review_threshold", DEFAULT_REVIEW_CUTOFF)
    spans, review, stats = find_spans(segments, ollama_url, settings["decision_line_model"], cutoff, timeout,
                                      still_wanted=lambda: store.get(meeting_id) is not None,
                                      review_cutoff=review_cutoff)
    if spans is None:
        raise PipelineStopped()
    unsure = [{"ids": [item["id"] for item in segments[first:last + 1]], "score": score} for first, last, score in review]
    return span_windows(segments, spans), unsure, stats


def _repeats_decision(span_ids, quote, decisions, segments):
    """True when flagged lines restate a saved decision: next to its evidence line, or mostly the same words."""
    position = {item["id"]: index for index, item in enumerate(segments)}
    wanted = set(tokens(quote))
    for decision in decisions:
        at = position.get(decision["evidence_segment_id"])
        if at is None:
            continue
        if any(abs(position.get(i, -99) - at) <= 1 for i in span_ids):
            return True
        nearby = " ".join(item["text"] for item in segments[max(0, at - 2):at + 3])
        have = set(tokens(f"{decision['text']} {nearby}"))
        if wanted and len(wanted & have) / len(wanted) >= 0.6:
            return True
    return False


class PipelineStopped(Exception):
    """The meeting was deleted while the pipeline ran."""


# ----- Names --------------------------------------------------------------------------

def _norm(name):
    return " ".join((name or "").lower().split())


def match_person(name, people):
    """Fuzzy-match a model-suggested name to a known person; None when no reliable match."""
    if not name or _norm(name) in ("", "unassigned", "none", "null", "unknown", "we", "team", "everyone"):
        return None
    lookup = {_norm(person): person for person in people if person}
    key = _norm(name)
    if key in lookup:
        return lookup[key]
    first = {_norm(person).split()[0]: person for person in people if person and _norm(person)}
    if key.split() and key.split()[0] in first and len(key.split()) == 1:
        return first[key.split()[0]]
    close = difflib.get_close_matches(key, list(lookup), n=1, cutoff=0.85)
    return lookup[close[0]] if close else None


def meeting_people(store, meeting, members):
    speakers = [item["name"] for item in store.list_speakers(meeting["id"]) if item.get("name")]
    inline = [item["speaker_name"] for item in store.list_utterances(meeting["id"]) if item.get("speaker_name")
              and not str(item["speaker_name"]).startswith("SPEAKER_")]
    return list(dict.fromkeys([*speakers, *(meeting.get("participants") or []), *inline,
                               *(member["name"] for member in members)]))


def member_for(name, members):
    return next((member for member in members if name and _norm(member["name"]) == _norm(name)), None)


# ----- Status changes, alerts and propagation ----------------------------------------

def notify_status(store, project_id, decision, evidence_id=None, reason=None):
    """Alert the owner and Project Managers when a decision becomes At Risk, Blocked or Delayed (REQ-43)."""
    status = decision["status"]
    if status in ("At Risk", "Blocked", "Delayed"):
        store.raise_alert(project_id, status, reason or f"Decision is now {status}.",
                          store.alert_recipients(project_id, decision.get("owner_user_id")),
                          decision_id=decision["id"], evidence_id=evidence_id)
    propagate(store, project_id, decision)
    check_overdue_decision(store, project_id, decision)


def propagate(store, project_id, decision):
    """Derived At Risk alerts on open dependants of a Blocked/Cancelled/Superseded decision (REQ-38)."""
    if decision["status"] not in ("Blocked", "Cancelled", "Superseded"):
        return []
    pairs = [(item["upstream_decision_id"], item["downstream_decision_id"]) for item in store.list_dependencies(project_id)]
    affected = []
    for decision_id in downstream_of(pairs, decision["id"]):
        dependant = store.get_decision(decision_id)
        if dependant and dependant["status"] in status_engine.OPEN_STATUSES:
            affected.append(decision_id)
            store.raise_alert(project_id, "At Risk",
                              f"Upstream decision “{decision['text'][:120]}” is {decision['status']}.",
                              store.alert_recipients(project_id, dependant.get("owner_user_id")),
                              decision_id=decision_id, derived=True)
    return affected


def check_overdue_decision(store, project_id, decision, today=None):
    today = today or date.today()
    if status_engine.is_overdue(decision.get("deadline"), decision["status"], today):
        due = date.fromisoformat(decision["deadline"][:10])
        store.raise_alert(project_id, "Overdue", f"Deadline {due:%b} {due.day}, {due.year} has passed.",
                          store.alert_recipients(project_id, decision.get("owner_user_id")),
                          decision_id=decision["id"])
        return True
    return False


def check_all_overdue(store, today=None):
    """Daily check (and after status changes): Overdue is a flag; status is never changed (REQ-42)."""
    today = today or date.today()
    count = 0
    for decision in store.overdue_candidates(today.isoformat()):
        count += check_overdue_decision(store, decision["project_id"], decision, today)
    return count


EXPLICIT = {
    "completion": re.compile(r"\b(done|finished|finish(?:ed)? it|complete[d]?|completion|wrapped up|shipped|released|"
                             r"delivered|launched|is live|went live|signed off|closed|merged|deployed|over and done)\b", re.I),
    "cancellation": re.compile(r"\b(cancel(?:led|ed)?|drop(?:ped|ping)?|scrap(?:ped)?|abandon(?:ed)?|"
                               r"not (?:going ahead|doing|happening)|no longer|shelve[d]?|call(?:ed)? off|kill(?:ed)?)\b", re.I),
}


def apply_update(store, project_id, decision, update_type, *, evidence, confidence, threshold, actor_id=None,
                 source="automatic", new_deadline=None, meeting_started_at=None, explanation=None,
                 replacement_text=None, explicit_text=None):
    """Apply one verified update or route it to review. Returns ("applied"|"review"|"ignored", detail)."""
    current = decision["status"]
    suggestion = {"update_type": update_type, "new_deadline": new_deadline, "explanation": explanation,
                  "source": source, "replacement_text": replacement_text}
    if update_type == "no_relation":
        return "ignored", None
    try:
        result = status_engine.transition(current, update_type)
    except status_engine.TransitionNotAllowed as exc:
        item = store.create_review_item(project_id, "disallowed_transition", str(exc), decision_id=decision["id"],
                                        meeting_id=evidence["meeting_id"], segment_id=evidence["segment_id"],
                                        suggestion=suggestion, confidence=confidence, current_status=current,
                                        suggested_status=_suggested(current, update_type))
        return "review", item
    new_status, transition_id = result
    quote = explicit_text or (evidence or {}).get("quote") or ""
    if source == "automatic" and update_type in EXPLICIT and not EXPLICIT[update_type].search(quote):
        # REQ-31: completion (and cancellation) need an explicit statement, never an inference.
        item = store.create_review_item(
            project_id, "low_confidence_link",
            f"The verifier suggested {update_type}, but the statement does not say so explicitly.",
            decision_id=decision["id"], meeting_id=evidence["meeting_id"], segment_id=evidence["segment_id"],
            suggestion=suggestion, confidence=confidence, current_status=current, suggested_status=new_status)
        return "review", item
    if confidence is None or confidence < threshold:
        item = store.create_review_item(
            project_id, "low_confidence_link",
            "Keyword rule without a confidence score" if confidence is None else
            f"Verifier confidence {confidence:.2f} is below the threshold {threshold:.2f}",
            decision_id=decision["id"], meeting_id=evidence["meeting_id"], segment_id=evidence["segment_id"],
            suggestion=suggestion, confidence=confidence, current_status=current, suggested_status=new_status)
        return "review", item
    manual = store.last_manual_change(decision["id"])
    if source == "automatic" and manual and meeting_started_at and manual > meeting_started_at:
        # BR-5: an AI suggestion that conflicts with a later manual update is reviewed first.
        item = store.create_review_item(
            project_id, "manual_conflict", "A person changed this decision after the meeting took place.",
            decision_id=decision["id"], meeting_id=evidence["meeting_id"], segment_id=evidence["segment_id"],
            suggestion=suggestion, confidence=confidence, current_status=current, suggested_status=new_status)
        return "review", item
    return "applied", commit_update(store, project_id, decision, new_status, transition_id, update_type,
                                    evidence=evidence, confidence=confidence, actor_id=actor_id, source=source,
                                    new_deadline=new_deadline if update_type in ("postponement", "change") else None,
                                    reason=explanation, replacement_text=replacement_text)


def _suggested(current, update_type):
    return {"risk": "At Risk", "blocker": "Blocked", "postponement": "Delayed", "completion": "Completed",
            "cancellation": "Cancelled", "replacement": "Superseded", "progress": "Active"}.get(update_type, current)


def commit_update(store, project_id, decision, new_status, transition_id, update_type, *, evidence, confidence,
                  actor_id, source, new_deadline=None, reason=None, replacement_text=None):
    replacement_id = None
    if update_type == "replacement":
        # T15: the replacing statement becomes a new Active decision linked by SUPERSEDES.
        segment = {"id": evidence["segment_id"], "text": evidence["quote"], "start": evidence.get("start"),
                   "end": evidence.get("end")}
        replacement = store.create_decision(
            str(uuid4()), evidence["meeting_id"], actor_id or decision["owner_id"],
            (replacement_text or evidence["quote"])[:500], decision.get("owner") or "Unassigned", decision.get("deadline"),
            f"Replaces “{decision['text'][:200]}”", segment, decision.get("owner_user_id"), source="linked",
            confidence=confidence)
        replacement_id = replacement["id"]
    updated = store.apply_status_update(
        decision["id"], new_status, transition_id=transition_id, update_type=update_type, actor_id=actor_id,
        evidence=evidence, confidence=confidence, reason=reason, new_deadline=new_deadline, source=source,
        replacement_id=replacement_id)
    if updated is None:
        return None
    if replacement_id:
        dependants = [item for item in store.list_dependencies(project_id) if item["upstream_decision_id"] == decision["id"]]
        if dependants:
            store.create_review_item(
                project_id, "relink_dependants",
                f"{len(dependants)} decision(s) depend on the superseded decision. Confirm moving them to the replacement.",
                decision_id=decision["id"], meeting_id=evidence["meeting_id"], segment_id=evidence["segment_id"],
                suggestion={"replacement_id": replacement_id,
                            "dependants": [item["downstream_decision_id"] for item in dependants]},
                current_status=new_status)
    history = store.decision_history(decision["id"])
    evidence_id = history[-1]["evidence_id"] if history else None
    notify_status(store, project_id, updated, evidence_id,
                  f"{new_status}: “{evidence['quote'][:160]}”" if evidence else None)
    return updated


# ----- Extraction (UC-05) -------------------------------------------------------------

def _chunks(items, size):
    return [items[index:index + size] for index in range(0, len(items), size)]


def extract_with_retries(segments, base_url, model, meeting_date, timeout, verify=False, verify_model=None):
    error = None
    for _ in range(ATTEMPTS):
        try:
            return extract_decisions(segments, base_url, model, timeout, NUM_CTX, meeting_date,
                                     verify=verify, verify_model=verify_model)
        except InvalidModelOutput as exc:
            error = exc
    raise error


def resolve_owner(decision, utterances_by_id, ordered_ids, people):
    """Return (owner name or None, flag, rule) using rules first, then the model's suggestion."""
    evidence_ids = [segment_id for segment_id in decision["evidence_segment_ids"] if segment_id in utterances_by_id]
    evidence = [{"speaker": utterances_by_id[i]["speaker_name"] or "", "text": utterances_by_id[i]["text"]}
                for i in evidence_ids]
    last = ordered_ids.index(evidence_ids[-1]) if evidence_ids else -1
    following = [{"speaker": utterances_by_id[i]["speaker_name"] or "", "text": utterances_by_id[i]["text"]}
                 for i in ordered_ids[last + 1:last + 4]] if last >= 0 else []
    rule_owner = owner_for(evidence, following, people)
    if rule_owner:
        return rule_owner, None, "rule"
    suggested = match_person(decision.get("owner"), people)
    if suggested:
        return suggested, "low_confidence", "model"
    if decision.get("owner"):
        return None, "unmatched", "model"
    if any(VAGUE.search(item["text"]) for item in evidence):
        return None, "vague", "rule"
    return None, "vague", None


def run_extraction(store, meeting, settings, ollama_url, timeout=180):
    """Extract and save decisions, tasks and dependencies for one meeting. Returns a summary dict."""
    meeting_id, project_id = meeting["id"], meeting["project_id"]
    model = settings["extraction_model"]
    meeting_date = meeting.get("meeting_date") or meeting["created_at"][:10]
    members = store.list_members(project_id)
    people = meeting_people(store, meeting, members)
    utterances = store.list_utterances(meeting_id)
    by_id = {item["segment_id"]: item for item in utterances}
    ordered = [item["segment_id"] for item in utterances]
    speaker_names = {item["speaker_id"]: item["name"] for item in store.list_speakers(meeting_id)}
    segments = [{**item, "speaker_name": speaker_names.get(item.get("speaker_id")) or by_id.get(item["id"], {}).get("speaker_name")}
                for item in meeting["segments"] if item.get("text", "").strip()]
    existing = store.list_decisions(meeting_id)
    used_segments = {item["evidence_segment_id"] for item in existing}
    summary = {"decisions": 0, "tasks": 0, "dependencies": 0, "review_items": 0, "failed_windows": 0,
               "model": model}
    project_decisions = store.list_project_decisions(project_id)

    queued = {(item["meeting_id"], item["segment_id"]) for item in store.list_review_items(project_id, "all")
              if item["review_type"] == "possible_decision"}
    if settings.get("decision_line_model"):
        # The focused model judges every line; the ONNX detector is not used then.
        windows, unsure, summary["decision_lines"] = decision_line_windows(store, meeting_id, segments, settings,
                                                                           ollama_url, timeout)
        summary["detector"], finder = None, "decision line model"
    else:
        unsure = []
        windows, detector = extraction_windows(segments, settings)
        summary["detector"] = {"threshold": detector.threshold, "spans": len(windows)} if detector else None
        finder = "decision detector"
    possible = [(span, f"The {finder} was unsure about these lines (score {span['score']:.2f}). "
                       "Accept to record a decision, or reject.") for span in unsure]
    for chunk, span in windows:
        if store.get(meeting_id) is None:
            raise PipelineStopped()
        try:
            result = extract_with_retries(chunk, ollama_url, model, meeting_date, timeout,
                                          bool(settings.get("verify_extraction")), settings.get("verifier_model"))
        except InvalidModelOutput as exc:
            summary["failed_windows"] += 1
            summary["review_items"] += 1
            store.create_review_item(
                project_id, "invalid_model_output",
                f"The local model gave invalid output three times for this window: {exc}",
                meeting_id=meeting_id, segment_id=chunk[0]["id"],
                suggestion={"segment_ids": [item["id"] for item in chunk], "model": model})
            continue
        chunk_ids = {seg["id"] for seg in chunk}
        kept = []
        for item in result["decisions"]:
            item["evidence_segment_ids"] = [i for i in item.get("evidence_segment_ids", []) if i in chunk_ids]
            # With the detector, a decision must cite the flagged span, not only its context lines.
            if item["evidence_segment_ids"] and (span is None or set(item["evidence_segment_ids"]) & set(span["ids"])):
                kept.append(item)
        if span is not None:
            # One decision per flagged passage: further ones restate it ("let's go with 1Link" ... "I'll own it").
            kept = [item for item in kept if item["evidence_segment_ids"][0] not in used_segments][:1]
            if not kept:
                # Flagged, but the language model wrote no decision: a person decides (checked after the loop).
                possible.append((span, f"The {finder} flagged these lines (score {span['score']:.2f}) but the "
                                       "language model did not write a decision. Accept to record one."))
        for item in kept:
            first = item["evidence_segment_ids"][0]
            if first in used_segments:
                continue
            segment = next(seg for seg in meeting["segments"] if seg["id"] == first)
            owner, flag, rule = resolve_owner(item, by_id, ordered, people)
            member = member_for(owner, members)
            evidence_text = " ".join(by_id[i]["text"] for i in item["evidence_segment_ids"] if i in by_id)
            rule_deadline, phrase, unclear = resolve_deadline(f"{item['text']} {evidence_text}", meeting_date)
            model_deadline = normalise_model_deadline(item.get("deadline"), meeting_date)
            deadline = rule_deadline or model_deadline
            decision = store.create_decision(
                str(uuid4()), meeting_id, meeting["owner_id"], item["text"].strip(), owner or "Unassigned",
                deadline, (item.get("reason") or "").strip() or None, segment,
                member["user_id"] if member else None, source="extracted", owner_flag=flag,
                deadline_text=phrase if (unclear and not deadline) else None,
                deadline_unclear=bool(unclear and not deadline), extraction_model=model)
            used_segments.add(first)
            summary["decisions"] += 1
            if flag in ("low_confidence", "unmatched"):
                summary["review_items"] += 1
                store.create_review_item(
                    project_id, "uncertain_owner",
                    "Owner suggested by the model, not confirmed by the owner rules." if flag == "low_confidence"
                    else f"The model named “{item.get('owner')}”, who is not a participant or member.",
                    decision_id=decision["id"], meeting_id=meeting_id, segment_id=first,
                    suggestion={"owner": owner or item.get("owner"), "rule": rule}, current_status="Active")
            for task in item.get("tasks", []):
                assignee = match_person(task.get("assignee"), people) or (task.get("assignee") or "").strip() or "Unassigned"
                assigned = member_for(assignee, members)
                task_segment = by_id.get(task["evidence_segment_id"])
                created = store.create_task(
                    str(uuid4()), meeting_id, meeting["owner_id"], decision["id"], task["title"].strip()[:200],
                    "", assigned["name"] if assigned else assignee,
                    normalise_model_deadline(task.get("due_date"), meeting_date) or deadline, "To Do",
                    assigned["user_id"] if assigned else None, project_id=project_id, source="Meeting Extracted",
                    evidence={"meeting_id": meeting_id, "segment_id": task["evidence_segment_id"],
                              "quote": task_segment["text"] if task_segment else task["title"],
                              "start": task_segment["start"] if task_segment else None,
                              "end": task_segment["end"] if task_segment else None,
                              "speaker_id": task_segment["speaker_id"] if task_segment else None})
                summary["tasks"] += 1
                if assigned:
                    store.raise_alert(project_id, "Task assigned", f"New task from “{meeting['title']}”: {created['title']}",
                                      [assigned["user_id"]], task_id=created["id"])
            for dependency in item.get("dependencies", []):
                upstream = best_decision_match(dependency["target"], project_decisions, exclude=decision["id"])
                if upstream:
                    try:
                        store.add_dependency(project_id, upstream["id"], decision["id"], meeting["owner_id"], "extracted")
                        summary["dependencies"] += 1
                        continue
                    except DependencyError:
                        pass
                store.add_dependency_target(project_id, decision["id"], dependency["target"], meeting_id,
                                            dependency["evidence_segment_id"], meeting["owner_id"])
                summary["dependencies"] += 1
            project_decisions.append(decision)
            if decision["deadline"]:
                check_overdue_decision(store, project_id, decision)
    saved = store.list_decisions(meeting_id)
    for span, reason in sorted(possible, key=lambda pair: pair[0]["ids"][0]):
        quote = " ".join(_without_speaker(by_id[i]) for i in span["ids"] if i in by_id)[:500]
        if (used_segments & set(span["ids"]) or (meeting_id, span["ids"][0]) in queued
                or _repeats_decision(span["ids"], quote, saved, segments)):
            summary["repeats_skipped"] = summary.get("repeats_skipped", 0) + 1
            continue
        summary["review_items"] += 1
        store.create_review_item(
            project_id, "possible_decision", reason, meeting_id=meeting_id, segment_id=span["ids"][0],
            suggestion={"text": quote, "segment_ids": span["ids"], "score": round(span["score"], 3)},
            confidence=round(span["score"], 3))
    if settings.get("task_model"):
        run_task_step(store, meeting, settings, ollama_url, segments, by_id, people, members, summary, timeout)
    return summary


def run_task_step(store, meeting, settings, ollama_url, segments, by_id, people, members, summary, timeout=180):
    """Separate task pass (System Settings "Task model"): find work given out, check each item, save it.

    Runs after decision extraction, so a line that already has a task (from a decision, or an earlier run)
    is skipped. Tasks found here belong to no decision. A missing task model does not fail the meeting:
    the decisions are already saved, and the reason is kept in the processing summary.
    """
    model, meeting_id, project_id = settings["task_model"], meeting["id"], meeting["project_id"]
    meeting_date = meeting.get("meeting_date") or meeting["created_at"][:10]
    step = {"model": model, "found": 0, "kept": 0, "failed_windows": 0}
    summary["task_step"] = step
    taken = store.task_evidence_segments(meeting_id)
    decision_on = {item["evidence_segment_id"]: item["id"] for item in store.list_decisions(meeting_id)}
    order = [item["id"] for item in segments]
    try:
        found, step["failed_windows"] = find_tasks(segments, ollama_url, model, timeout)
        step["found"] = len(found)
        for item in found:
            line = item["evidence_segment_id"]
            if line in taken or check_task(segments, line, ollama_url, model, timeout) != "work_after_meeting":
                continue
            if store.get(meeting_id) is None:
                raise PipelineStopped()
            segment = by_id.get(line) or next(seg for seg in segments if seg["id"] == line)
            assignee = (task_assignee(segments, order.index(line), people) or match_person(item.get("assignee"), people)
                        or (item.get("assignee") or "").strip() or "Unassigned")
            assigned = member_for(assignee, members)
            text = segment.get("text") or ""
            created = store.create_task(
                str(uuid4()), meeting_id, meeting["owner_id"], decision_on.get(line), item["title"].strip()[:200], "",
                assigned["name"] if assigned else assignee[:200], resolve_deadline(text, meeting_date)[0], "To Do",
                assigned["user_id"] if assigned else None, project_id=project_id, source="Meeting Extracted",
                evidence={"meeting_id": meeting_id, "segment_id": line, "quote": text, "start": segment.get("start"),
                          "end": segment.get("end"), "speaker_id": segment.get("speaker_id")})
            taken.add(line)
            step["kept"] += 1
            summary["tasks"] += 1
            if assigned:
                store.raise_alert(project_id, "Task assigned", f"New task from “{meeting['title']}”: {created['title']}",
                                  [assigned["user_id"]], task_id=created["id"])
    except LocalModelUnavailable as exc:
        step["error"] = str(exc)


def task_assignee(segments, index, people):
    """The owner rules (owners.py) on a task line: "I'll ..." is the speaker, "Saad, can you ..." - "Sure" is Saad."""
    turn = lambda item: {"speaker": item.get("speaker_name") or "", "text": _without_speaker(item)}  # noqa: E731
    return owner_for([turn(segments[index])], [turn(item) for item in segments[index + 1:index + 4]], people)


def best_decision_match(target, decisions, exclude=None, threshold=0.5):
    wanted = set(tokens(target))
    if not wanted:
        return None
    best, score = None, 0.0
    for decision in decisions:
        if decision["id"] == exclude:
            continue
        have = set(tokens(decision["text"]))
        if not have:
            continue
        overlap = len(wanted & have) / len(wanted | have)
        if overlap > score:
            best, score = decision, overlap
    return best if score >= threshold else None


# ----- Linking (UC-06, UC-07) ---------------------------------------------------------

def _meeting_key(meeting):
    return (meeting.get("meeting_date") or meeting["created_at"][:10], meeting["created_at"])


def link_candidates(store, meeting):
    """Open decisions and tasks from earlier meetings of the same project."""
    project_id = meeting["project_id"]
    meetings = {item["id"]: item for item in store.list(project_id)}
    key = _meeting_key(meeting)
    targets = {}
    for item in store.list_dependency_targets(project_id):
        targets.setdefault(item["decision_id"], []).append(item["target"])
    candidates = []
    for decision in store.list_project_decisions(project_id):
        source = meetings.get(decision["meeting_id"])
        if (decision["meeting_id"] == meeting["id"] or source is None or _meeting_key(source) > key
                or decision["status"] not in status_engine.OPEN_STATUSES):
            continue
        candidates.append({"kind": "decision", "id": decision["id"], "text": decision["text"],
                           "reason": decision.get("reason"), "owner": decision.get("owner"),
                           "evidence_text": decision.get("evidence_text"), "status": decision["status"],
                           "deadline": decision.get("deadline"), "targets": targets.get(decision["id"], []),
                           "record": decision})
    for task in store.list_project_tasks(project_id):
        if meeting["id"] in (task.get("meeting_ids") or []) or task["status"] in ("Completed", "Cancelled"):
            continue
        source = meetings.get(task.get("meeting_id"))
        if source is not None and _meeting_key(source) > key:
            continue   # a task first raised in a later meeting cannot be updated by this one
        candidates.append({"kind": "task", "id": task["id"], "text": task["title"],
                           "description": task.get("description"), "assignee": task.get("assignee"),
                           "status": task["status"], "deadline": task.get("due_date"), "record": task})
    return candidates


def run_linking(store, meeting, settings, ollama_url, timeout=120):
    """Link this meeting's statements to earlier open decisions/tasks; apply or queue updates."""
    meeting_id, project_id = meeting["id"], meeting["project_id"]
    summary = {"statements": 0, "candidates": 0, "applied": 0, "review_items": 0, "task_links": 0,
               "verifier": None, "retriever": "embedding" if settings.get("embedding_model") else "tfidf"}
    candidates = link_candidates(store, meeting)
    if not candidates:
        return summary
    if settings.get("linking_method") == "decision":
        # Decisions are tracked one check per decision; statements are still matched to tasks below.
        decisions = [item for item in candidates if item["kind"] == "decision"]
        candidates = [item for item in candidates if item["kind"] == "task"]
        try:
            track_decisions(store, meeting, decisions, settings, ollama_url, summary, timeout)
        except LocalModelUnavailable:
            # Without the verifier the statement path's keyword rules suggest links for review instead.
            summary["tracker"] = "statement (verifier unavailable)"
            candidates = decisions + candidates
        if not candidates:
            return summary
    utterances = [item for item in store.list_utterances(meeting_id)
                  if len(tokens(item["clean_text"] or item["text"])) >= 3]
    statements = [{"segment_id": item["segment_id"], "text": item["clean_text"] or item["text"],
                   "speaker": item["speaker_name"], "start": item["start"], "end": item["end"],
                   "raw": item} for item in utterances]
    summary["statements"] = len(statements)
    embed = embedder(ollama_url, settings.get("embedding_model"))
    try:
        hits = retrieve(statements, candidates, float(settings["similarity_threshold"]), 3, embed)
    except (LocalModelUnavailable, InvalidModelOutput):
        summary["retriever"] = "tfidf (embedding model unavailable)"
        hits = retrieve(statements, candidates, float(settings["similarity_threshold"]), 3, None)
    threshold = float(settings["confidence_threshold"])
    verifier_model = settings.get("verifier_model") or settings.get("extraction_model")
    model_available = True
    meeting_date = meeting.get("meeting_date") or meeting["created_at"][:10]
    started_at = meeting.get("meeting_date") or meeting["created_at"]
    all_utterances = store.list_utterances(meeting_id)
    position = {item["segment_id"]: index for index, item in enumerate(all_utterances)}

    # BR-5: several updates in one meeting are applied in utterance order.
    for statement, found in zip(statements, hits):
        if not found:
            continue
        if store.get(meeting_id) is None:
            raise PipelineStopped()
        summary["candidates"] += len(found)
        options = [candidate for _, candidate in found]
        index = position[statement["segment_id"]]
        context = [{"speaker": item["speaker_name"], "text": item["text"]}
                   for item in all_utterances[max(0, index - 2):index]]
        verdict = None
        if model_available and verifier_model:
            try:
                verdict = verify_with_model({"speaker": statement["speaker"], "text": statement["text"]}, context,
                                            options, ollama_url, verifier_model, meeting_date, timeout)
                summary["verifier"] = verifier_model
            except LocalModelUnavailable:
                model_available = False
            except InvalidModelOutput:
                verdict = None
        if verdict is None:
            verdict = verify_with_keywords(statement, options)
            summary["verifier"] = summary["verifier"] or "keyword rules (no confidence; all links reviewed)"
        if verdict["candidate"] < 0 or verdict["update_type"] == "no_relation":
            continue
        candidate = options[verdict["candidate"]]
        raw = statement["raw"]
        evidence = {"meeting_id": meeting_id, "segment_id": raw["segment_id"], "quote": raw["text"],
                    "start": raw["start"], "end": raw["end"], "speaker_id": raw["speaker_id"] or raw["speaker_name"]}
        confidence = verdict["confidence"]
        if candidate["kind"] == "task":
            # A statement about an existing task is linked to it, never duplicated (UC-06 alternate flow).
            if not store.has_evidence_for(meeting_id, raw["segment_id"], task_id=candidate["id"]):
                store.record_link_evidence(task_id=candidate["id"], meeting_id=meeting_id, segment_id=raw["segment_id"],
                                           quote=raw["text"], start=raw["start"], end=raw["end"],
                                           speaker_id=evidence["speaker_id"], update_type=verdict["update_type"],
                                           confidence=confidence)
                summary["task_links"] += 1
                suggested = {"completion": "Completed", "blocker": "Blocked", "cancellation": "Cancelled",
                             "progress": "In Progress"}.get(verdict["update_type"])
                if suggested and suggested != candidate["status"]:
                    # Tasks are managed by people; the suggestion is reviewed, never applied.
                    store.create_review_item(project_id, "task_update", "A later meeting statement may change this task.",
                                             task_id=candidate["id"], meeting_id=meeting_id,
                                             segment_id=raw["segment_id"], confidence=confidence,
                                             suggestion={"task_status": suggested, "update_type": verdict["update_type"]},
                                             current_status=candidate["status"], suggested_status=suggested)
                    summary["review_items"] += 1
            continue
        decision = store.get_decision(candidate["id"])
        if decision is None or store.has_evidence_for(meeting_id, raw["segment_id"], decision_id=decision["id"]):
            continue
        new_deadline = None
        if verdict["update_type"] in ("postponement", "change"):
            new_deadline = normalise_model_deadline(verdict.get("new_deadline"), meeting_date)
            if not new_deadline:
                new_deadline = resolve_deadline(raw["text"], meeting_date)[0]
        outcome, _ = apply_update(store, project_id, decision, verdict["update_type"], evidence=evidence,
                                  confidence=confidence, threshold=threshold, source="automatic",
                                  new_deadline=new_deadline, meeting_started_at=started_at,
                                  explanation=verdict.get("explanation"),
                                  replacement_text=raw["text"] if verdict["update_type"] == "replacement" else None)
        summary["applied" if outcome == "applied" else "review_items"] += outcome in ("applied", "review")
    return summary


def track_decisions(store, meeting, decisions, settings, ollama_url, summary, timeout=120):
    """One verifier check per open earlier decision, on the passages of this meeting most like it.

    At most one update per decision per meeting; updates are applied in the order of their lines (BR-5).
    """
    meeting_id, project_id = meeting["id"], meeting["project_id"]
    summary.update({"tracker": "decision", "decisions_tracked": len(decisions), "decision_checks": 0,
                    "decision_updates": 0})
    utterances = store.list_utterances(meeting_id)
    lines = [{"text": item["clean_text"] or item["text"]} for item in utterances]
    verifier_model = (settings.get("tracking_model") or settings.get("verifier_model")
                      or settings.get("extraction_model"))
    if not decisions or not utterances or not verifier_model:
        return
    threshold = float(settings["confidence_threshold"])
    meeting_date = meeting.get("meeting_date") or meeting["created_at"][:10]
    started_at = meeting.get("meeting_date") or meeting["created_at"]
    verdicts = []
    for candidate in decisions:
        if store.get(meeting_id) is None:
            raise PipelineStopped()
        shown, _ = decision_excerpt(candidate, lines)
        if not shown:
            continue
        excerpt = [f"[{j + 1}] {utterances[j]['speaker_name'] or 'Unknown'}: {lines[j]['text']}" for j in shown]
        summary["decision_checks"] += 1
        try:
            verdict = verify_decision_with_model(candidate, excerpt, ollama_url, verifier_model, meeting_date, timeout)
        except InvalidModelOutput:
            summary["invalid_replies"] = summary.get("invalid_replies", 0) + 1
            continue
        summary["verifier"] = verifier_model
        if verdict["update_type"] == "no_relation":
            continue
        j = verdict["line"] - 1 if verdict["line"] and verdict["line"] - 1 in shown else shown[len(shown) // 2]
        verdicts.append((j, candidate, verdict))
    for j, candidate, verdict in sorted(verdicts, key=lambda item: item[0]):
        decision = store.get_decision(candidate["id"])
        raw = utterances[j]
        if decision is None or store.has_evidence_for(meeting_id, raw["segment_id"], decision_id=decision["id"]):
            continue
        evidence = {"meeting_id": meeting_id, "segment_id": raw["segment_id"], "quote": raw["text"],
                    "start": raw["start"], "end": raw["end"], "speaker_id": raw["speaker_id"] or raw["speaker_name"]}
        nearby = " ".join(line["text"] for line in lines[max(0, j - 1):j + 2])
        new_deadline = None
        if verdict["update_type"] in ("postponement", "change"):
            new_deadline = (normalise_model_deadline(verdict.get("new_deadline"), meeting_date)
                            or resolve_deadline(raw["text"], meeting_date)[0])
        outcome, _ = apply_update(store, project_id, decision, verdict["update_type"], evidence=evidence,
                                  confidence=verdict["confidence"], threshold=threshold, source="automatic",
                                  new_deadline=new_deadline, meeting_started_at=started_at,
                                  explanation=verdict.get("explanation"), explicit_text=nearby,
                                  replacement_text=raw["text"] if verdict["update_type"] == "replacement" else None)
        summary["decision_updates"] += 1
        summary["applied" if outcome == "applied" else "review_items"] += outcome in ("applied", "review")


def process_meeting(store, meeting, settings, ollama_url, timeout=180):
    """Worker entry: extraction then linking; records the outcome on the meeting."""
    meeting_id = meeting["id"]
    try:
        summary = run_extraction(store, meeting, settings, ollama_url, timeout)
        if store.get(meeting_id) is None:
            return None
        store.set_pipeline(meeting_id, "linking", extraction_model=settings["extraction_model"],
                           extracted_at=datetime.now(timezone.utc).isoformat())
        links = run_linking(store, store.get(meeting_id), settings, ollama_url)
        summary["linking"] = links
        if store.get(meeting_id) is not None:
            import json
            store.set_pipeline(meeting_id, "processed", linking_summary=json.dumps(summary))
        return summary
    except PipelineStopped:
        return None
    except LocalModelUnavailable as exc:
        if store.get(meeting_id) is not None:
            store.set_pipeline(meeting_id, "extraction_pending", str(exc))
        return None
    except Exception:
        logger.exception("Decision processing failed for meeting %s", meeting_id)
        if store.get(meeting_id) is not None:
            store.set_pipeline(meeting_id, "extraction_pending",
                               "Decision processing could not finish. See the worker log, then retry.")
        return None


def has_anonymous_labels(segments):
    return any(re.fullmatch(r"SPEAKER_\d+", item.get("speaker_id") or "") for item in segments)
