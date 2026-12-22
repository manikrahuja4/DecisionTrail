"""Read the English ELITR Minuting Corpus and list minutes lines that may be tasks or decisions.

Each candidate pairs a human-written minutes line with the transcript lines a human aligned to it. The cited
line is found by rule (most shared words, then a commitment phrase), so candidates must be checked before use.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.linking import tokens  # noqa: E402

CORPUS = ROOT / "work" / "datasets" / "elitr" / "elitr-minuting-corpus-en"
TASK = re.compile(r"\[PERSON\d+\].{0,60}?\b(?:will|should|needs? to|has to|have to|going to|is to|are to|must|shall|promised|"
                  r"to (?:send|do|check|prepare|write|ask|contact|finish|create|make|fix|test|update))\b", re.I)
DECISION = re.compile(r"\b(?:decid\w+|agreed?|settled|decision|concluded|approved|chosen)\b", re.I)
COMMIT = re.compile(r"\b(?:i will|i'll|you will|you'll|please|can you|could you|let's|we will|we'll|so we|okay|yes|agree\w*|decid\w*)\b", re.I)
SMALL_TALK = "4"


def read(path):
    return path.read_text(encoding="utf-8", errors="replace").replace("\r", "").split("\n")


def transcript(path):
    """Lines keep the corpus numbering (from 1), so the human alignment still points at them."""
    speaker, lines = "Unknown", []
    for number, raw in enumerate(read(path), 1):
        match = re.match(r"\s*\(([A-Z]+\d*)\)\s*(.*)", raw)
        if match:
            speaker, raw = match.groups()
        text = " ".join(re.sub(r"<[^>]*>", " ", raw).split())
        if text:
            lines.append({"id": number, "speaker_name": speaker, "text": text})
    return lines


def meetings():
    for folder in sorted(CORPUS.glob("*/meeting_en_*")):
        files = sorted(folder.glob("transcript_*"))
        if not files:
            continue
        lines, labels, notes = transcript(files[0]), defaultdict(set), []
        for path in sorted(folder.glob("alignment+*")):
            minutes = read(folder / path.name.split("+")[2])
            spans = defaultdict(list)
            for row in read(path):
                part = row.split()
                if len(part) == 3:
                    if part[1] != "None":
                        spans[int(part[1])].append(int(part[0]))
                    labels[int(part[0])].add(part[2] if part[2] != "None" else "minuted")
            notes += [{"text": minutes[n - 1].strip(), "lines": ids} for n, ids in sorted(spans.items())
                      if n <= len(minutes)]
        yield {"id": folder.name, "split": "test" if folder.parent.name.startswith("test") else "train",
               "lines": lines, "labels": labels, "notes": notes}


def candidates():
    for meeting in meetings():
        by_id, seen = {s["id"]: s for s in meeting["lines"]}, set()
        for note in meeting["notes"]:
            for kind, pattern in (("task", TASK), ("decision", DECISION)):
                if not pattern.search(note["text"]):
                    continue
                wanted = set(tokens(re.sub(r"\[?PERSON\d+\]?", "", note["text"])))
                scored = [(len(wanted & set(tokens(by_id[i]["text"]))), bool(COMMIT.search(by_id[i]["text"])), -i)
                          for i in note["lines"] if i in by_id]
                if not scored or max(scored)[0] < 2:
                    continue
                cited = -max(scored)[2]
                if (kind, cited) in seen:
                    continue
                seen.add((kind, cited))
                yield {"key": f"{meeting['id']}:{kind}:{cited}", "kind": kind, "split": meeting["split"],
                       "meeting_id": meeting["id"], "cited": cited, "note": note["text"], "span": note["lines"], "meeting": meeting}


if __name__ == "__main__":
    for c in candidates():
        ids = [s for s in c["meeting"]["lines"]]
        at = next(k for k, s in enumerate(ids) if s["id"] == c["cited"])
        print(f"\n{c['key'].replace('meeting_en_', '')} {c['split']} span={len(c['span'])} NOTE {c['note'][:260]}")
        for s in ids[max(0, at - 1):at + 2]:
            print(("  > " if s["id"] == c["cited"] else "    ") + f"{s['id']} {s['speaker_name']}: {s['text'][:230]}")
