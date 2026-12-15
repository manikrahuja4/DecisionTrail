"""Transcript preprocessing into utterance windows (SRS REQ-13).

Each Whisper segment (or imported transcript line) becomes one utterance. The
original text is never changed: cleaning produces a separate ``clean_text``
that removes hesitation fillers and immediate word repetitions, and every
utterance keeps its meeting, segment ID, timestamps and speaker so later
extraction can cite playable evidence.

A *window* is the unit the annotation guideline labels and the extractor
reads: the target utterance plus the two preceding utterances as context
(docs/dataset/ANNOTATION_GUIDELINE.md). Labels always belong to the target.
"""
import re

CONTEXT_UTTERANCES = 2

# Hesitation sounds only. Back-channels such as "mm-hmm", "yeah" and "okay"
# carry agreement (they can accept a decision) so they are deliberately kept,
# and so are discourse words such as "like" or "I mean" whose meaning depends
# on context.
FILLERS = ("um", "umm", "uh", "uhh", "erm", "er", "ah", "eh", "hmm", "hm")
_FILLER = re.compile(
    r"(?:,\s*)?(?<![\w'-])(?:" + "|".join(FILLERS) + r")(?![\w'-])[,…]*", re.IGNORECASE,
)
_REPEAT = re.compile(r"\b(\w+)(?:[,\s]+\1\b)+", re.IGNORECASE)
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?])")
_DOUBLE_PUNCT = re.compile(r"([,;:])\s*(?=[,.;:!?])")
_SPACES = re.compile(r"\s+")
# "Sara: text" or "Project Manager: text" in imported transcripts. At most
# three capitalised words, so an ordinary sentence with a colon is not split.
_INLINE_SPEAKER = re.compile(r"^((?:[A-Z][\w.'-]*)(?: [A-Z][\w.'-]*){0,2}):\s+(\S.*)$", re.DOTALL)


def clean_text(text):
    """Return a cleaned copy of one utterance; an empty string means filler only."""
    value = _SPACES.sub(" ", text or "").strip()
    value = _FILLER.sub(" ", value)
    value = _REPEAT.sub(r"\1", value)
    value = _SPACE_BEFORE_PUNCT.sub(r"\1", value)
    value = _DOUBLE_PUNCT.sub("", value)
    value = _SPACES.sub(" ", value).strip(" ,;:").lstrip(".!? ")
    if not re.search(r"\w", value):
        return ""
    original = _SPACES.sub(" ", text or "").strip()
    # Capitalise only when a leading filler was removed ("Um, so..." -> "So...");
    # a segment that continues the previous sentence keeps its lower case.
    if not original.startswith(value[:1]):
        value = value[0].upper() + value[1:]
    return value


def split_speaker(text):
    """Return (inline speaker name or None, spoken text) for one transcript line."""
    match = _INLINE_SPEAKER.match(text or "")
    if match:
        return match.group(1), match.group(2)
    return None, text or ""


def utterances(segments, speaker_names=None):
    """Turn transcript segments into ordered utterance records.

    ``speaker_names`` maps diarization labels (SPEAKER_00) to the names a
    person confirmed. Unnamed labels keep the label. A segment without a
    label may name its speaker inline ("Sara: ..."), as imported transcripts
    do; that name is used and removed from the cleaned text only.
    """
    names = speaker_names or {}
    result = []
    for segment in sorted(segments, key=lambda item: item["id"]):
        speaker_id = segment.get("speaker_id")
        inline, spoken = (None, segment.get("text", "")) if speaker_id else split_speaker(segment.get("text", ""))
        cleaned = clean_text(spoken)
        result.append({
            "segment_id": segment["id"],
            "start": segment.get("start"),
            "end": segment.get("end"),
            "speaker_id": speaker_id,
            "inline_speaker": inline,
            "speaker_name": names.get(speaker_id) or speaker_id or inline,
            "text": segment.get("text", ""),
            "clean_text": cleaned,
            "filler_only": cleaned == "",
        })
    return result


def windows(items, context=CONTEXT_UTTERANCES):
    """Attach up to ``context`` preceding non-filler utterances to each target.

    Filler-only utterances stay in the list (their timestamps are still
    evidence) but are never used as context for another utterance.
    """
    result, previous = [], []
    for item in items:
        result.append({**item, "context": [
            {key: line[key] for key in ("segment_id", "speaker_name", "clean_text", "start", "end")}
            for line in previous[-context:]
        ] if context else []})
        if not item["filler_only"]:
            previous.append(item)
    return result


def window_text(window):
    """Plain-text form of one window for a model prompt or an annotation sheet."""
    def line(item, marker):
        speaker = item["speaker_name"] or "Unknown speaker"
        return f"{marker} {speaker}: {item['clean_text']}"
    lines = [line(item, "  ") for item in window["context"]]
    lines.append(line(window, ">>"))
    return "\n".join(lines)
