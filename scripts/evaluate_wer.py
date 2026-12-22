"""Speech-to-text and full-pipeline speaker test on six AMI meetings, against AMI's human transcripts.

The app's own WhisperEngine is used: transcribe(), then diarize() on its own segments with the
number of speakers given. Finished meetings are skipped, so the script can be run again.
Reference words are grouped into the human-marked speech segments, in order of start time.
Two error rates: 'strict' (every word) and 'no_fillers' (um, uh, mm-hmm... removed on both sides).
Overlapping speech is not excluded: it can only be written in one order, which raises the error rate.

    python scripts/evaluate_wer.py                 (CPU; about as slow as the recordings are long)
    python scripts/evaluate_wer.py --model small.en --device cuda --compute-type float16 --no-speakers \
        --json outputs/wer_small.en.json           (another downloaded Whisper model, on the GPU)
"""
import argparse
import json
import re
import sys
import time
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from backend.app.config import DATA_DIR, MODEL  # noqa: E402
from backend.app.diarization_metrics import attribution_accuracy  # noqa: E402
from backend.app.transcription import WhisperEngine, register_cuda_libraries  # noqa: E402
from evaluate_diarization import majority_speaker, normalize, reference_segments  # noqa: E402

AMI = ROOT / "work" / "datasets" / "ami"
AUDIO = ROOT / "work" / "datasets" / "ami-diarizers"
# Found by matching speaker names and segment start times (95-98% of turns match).
MEETINGS = {0: "EN2002b", 1: "TS3003a", 2: "ES2004c", 3: "ES2004b", 4: "TS3003b", 5: "IS1009a"}
FILLERS = {"um", "uh", "hmm", "hm", "mm", "mmhmm", "uhhuh", "mhm", "erm", "er", "ah", "oh", "huh", "eh", "umhmm", "mmm"}
NITE = "{http://nite.sourceforge.net/}"


def reference_text(meeting):
    """All spoken words: [(segment start, text)], words taken from each segment's word range."""
    turns = []
    for path in sorted((AMI / "segments").glob(f"{meeting}.*.segments.xml")):
        speaker = path.name.split(".")[1]
        nodes = list(ET.parse(AMI / "words" / f"{meeting}.{speaker}.words.xml").getroot())
        place = {node.get(NITE + "id"): i for i, node in enumerate(nodes)}
        for segment in ET.parse(path).getroot().iter("segment"):
            for child in segment.iter(NITE + "child"):
                ids = re.findall(r"id\(([^)]+)\)", child.get("href"))
                words = [n.text for n in nodes[place[ids[0]]:place[ids[-1]] + 1]
                         if n.tag == "w" and n.get("punc") != "true" and n.text]
                if words:
                    turns.append((float(segment.get("transcriber_start")), " ".join(words)))
    return " ".join(text for _, text in sorted(turns, key=lambda t: t[0]))


def words(text, fillers=True):
    text = text.lower().replace("’", "'").replace("-", " " if fillers else "")
    found = [w.strip("'") for w in re.findall(r"[\w']+", text)]
    return [w for w in found if w and (fillers or w not in FILLERS)]


def errors(reference, hypothesis):
    """Fewest edits as (substitutions, deletions, insertions)."""
    ids = {}
    ref = [ids.setdefault(w, len(ids)) for w in reference]
    hyp = np.array([ids.setdefault(w, len(ids)) for w in hypothesis])
    n = len(hyp)
    steps = np.arange(n + 1)
    table = np.zeros((len(ref) + 1, n + 1), dtype=np.int32)
    table[0] = steps
    for i, word in enumerate(ref, 1):
        best = table[i - 1] + 1
        best[1:] = np.minimum(best[1:], table[i - 1][:-1] + (hyp != word))
        table[i] = np.minimum.accumulate(best - steps) + steps      # insertions
    i, j, s, d, a = len(ref), n, 0, 0, 0
    while i or j:
        if i and j and table[i, j] == table[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]):
            s, i, j = s + int(ref[i - 1] != hyp[j - 1]), i - 1, j - 1
        elif i and table[i, j] == table[i - 1, j] + 1:
            d, i = d + 1, i - 1
        else:
            a, j = a + 1, j - 1
    return s, d, a


def rates(reference, hypothesis):
    result = {}
    for name, fillers in (("strict", True), ("no_fillers", False)):
        ref, hyp = words(reference, fillers), words(hypothesis, fillers)
        s, d, a = errors(ref, hyp)
        result[name] = {"wer": round((s + d + a) / len(ref), 3), "words": len(ref), "wrong": s, "missed": d, "added": a}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--meetings", type=int, nargs="*", default=sorted(MEETINGS))
    parser.add_argument("--json", type=Path, default=ROOT / "outputs" / "wer_eval.json")
    parser.add_argument("--model", default=MODEL, help="A Whisper model already in data/models")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--no-speakers", action="store_true", help="Skip the speaker step")
    args = parser.parse_args()
    assert errors("a b c d".split(), "a x c d e".split()) == (1, 0, 1)
    rows = json.loads(args.json.read_text(encoding="utf-8")) if args.json.exists() else []
    done = {row["meeting"] for row in rows}
    if args.device == "cuda":
        register_cuda_libraries()
    engine = WhisperEngine(DATA_DIR / "models", args.device, args.compute_type,
                           str(DATA_DIR / "models" / "diarization"), 0.5)
    for number in args.meetings:
        meeting = MEETINGS[number]
        if meeting in done:
            continue
        audio = normalize(AUDIO / f"m{number}.src.wav", AUDIO / f"m{number}.16k.wav")
        with wave.open(str(audio), "rb") as handle:
            length = handle.getnframes() / handle.getframerate()
        began = time.time()
        segments = engine.transcribe(audio, args.model, lambda *_: None)
        spent = time.time() - began
        folder = args.json.parent / ("wer" if args.model == MODEL and args.json.name == "wer_eval.json"
                                     else f"wer_{args.model}")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{meeting}.json").write_text(json.dumps(segments, indent=1), encoding="utf-8")
        row = {"meeting": meeting, "model": args.model, "device": f"{args.device} {args.compute_type}", "audio_seconds": round(length),
               "transcribe_seconds": round(spent),
               **rates(reference_text(meeting), " ".join(s["text"] for s in segments))}
        if args.no_speakers:
            rows.append(row)
            args.json.write_text(json.dumps(rows, indent=1), encoding="utf-8")
            print(json.dumps(row), flush=True)
            continue
        speakers = reference_segments(AMI, meeting)
        count = len({s["label"] for s in speakers})
        began = time.time()
        labelled = engine.diarize(audio, segments, count)
        pairs = [(majority_speaker(s, speakers), s.get("speaker_id")) for s in labelled]
        scored = attribution_accuracy([p for p in pairs if p[0]])
        row["speakers"] = {"count_given": count, "seconds": round(time.time() - began),
                           "right": round(scored["accuracy"], 3), "sentences": scored["segments"],
                           "unlabelled": scored["unlabelled"]}
        rows.append(row)
        args.json.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        print(json.dumps(row), flush=True)
    for name in ("strict", "no_fillers"):
        total = sum(r[name]["words"] for r in rows)
        print(name, round(sum(r[name]["wrong"] + r[name]["missed"] + r[name]["added"] for r in rows) / total, 3), total)


if __name__ == "__main__":
    main()
