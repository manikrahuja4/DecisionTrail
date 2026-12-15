"""Parse local text transcript files without inventing timestamps or speakers."""
import re

from .preprocessing import split_speaker

# Speaker names are read only when the transcript clearly uses "Name: text" lines,
# so a plain transcript with the odd "Note: ..." line is left as it is.
MIN_NAMED_SHARE = 0.6
MAX_SPEAKERS = 20


_SRT_TIME = re.compile(r"^(\d{2}):(\d{2}):(\d{2})[,.](\d{1,3})$")
_TEXT_TIME_LINE = re.compile(r"^\[(\d{2}:\d{2}:\d{2}(?:[,.]\d{1,3})?)\]\s*(.*)$")


def _seconds(value: str) -> float:
    match = _SRT_TIME.fullmatch(value)
    if not match:
        raise ValueError("Use HH:MM:SS,mmm timestamps in SRT cues.")
    hours, minutes, seconds, millis = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis.ljust(3, "0")) / 1000


def _segments_from_srt(content: str) -> list[dict]:
    segments = []
    for block in re.split(r"\r?\n\s*\r?\n", content.strip()):
        lines = block.splitlines()
        timing_index = next((index for index, line in enumerate(lines) if "-->" in line), None)
        if timing_index is None:
            raise ValueError("Each SRT cue must contain a start and end timestamp.")
        timing = re.fullmatch(r"\s*(\S+)\s+-->\s+(\S+)(?:\s+.*)?", lines[timing_index])
        if not timing:
            raise ValueError("An SRT cue has an invalid timestamp range.")
        start = _seconds(timing.group(1))
        end = _seconds(timing.group(2))
        text = "\n".join(lines[timing_index + 1:]).strip()
        if not text:
            continue
        if end <= start:
            raise ValueError("SRT cue end times must be later than start times.")
        segments.append({"id": len(segments), "start": start, "end": end, "text": text})
    if not segments:
        raise ValueError("The transcript contains no caption text.")
    return segments


def _segments_from_text(content: str) -> list[dict]:
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if not lines:
        raise ValueError("The transcript is empty.")

    timed_lines = [_TEXT_TIME_LINE.fullmatch(line) for line in lines]
    header = None
    if not all(timed_lines) and len(lines) > 1 and all(timed_lines[1:]):
        header = lines.pop(0)
        timed_lines = [_TEXT_TIME_LINE.fullmatch(line) for line in lines]

    if all(timed_lines):
        segments = []
        for line in timed_lines:
            match = line
            text = match.group(2).strip()
            if text:
                stamp = match.group(1)
                # "[00:01:05]" without milliseconds is valid in timestamped TXT files.
                start = _seconds(stamp if re.search(r"[,.]\d{1,3}$", stamp) else stamp + ",000")
                segments.append({"id": len(segments), "start": start, "end": start, "text": text})
        if not segments:
            raise ValueError("The transcript contains no caption text.")
        return segments

    if header:
        lines.insert(0, header)
    return [
        {"id": index, "start": None, "end": None, "text": line}
        for index, line in enumerate(lines)
    ]


def parse_transcript(content: str, suffix: str) -> list[dict]:
    if not content.strip():
        raise ValueError("The transcript is empty.")
    if suffix.lower() == ".srt":
        return _segments_from_srt(content)
    if suffix.lower() == ".txt":
        return _segments_from_text(content)
    raise ValueError("Choose a .txt or .srt transcript.")


def assign_speakers(segments: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """Read "Sara: text" speaker names from imported segments.

    Returns the segments with a SPEAKER_nn label (in order of first appearance) and the
    name removed from the text, plus the label -> name mapping. Nothing changes unless
    most lines name a speaker and there are few distinct names. The names come from the
    transcript itself: nothing is guessed.
    """
    split = [split_speaker(segment["text"]) for segment in segments]
    named = [name for name, _ in split if name]
    distinct = list(dict.fromkeys(named))
    if not segments or len(named) < MIN_NAMED_SHARE * len(segments) or len(distinct) > MAX_SPEAKERS:
        return segments, {}
    labels = {name: f"SPEAKER_{index:02d}" for index, name in enumerate(distinct)}
    result = []
    for segment, (name, spoken) in zip(segments, split):
        if name:
            result.append({**segment, "text": spoken.strip(), "speaker_id": labels[name]})
        else:
            result.append(dict(segment))
    return result, {label: name for name, label in labels.items()}