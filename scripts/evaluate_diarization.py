"""Evaluate local speaker identification on an AMI meeting against its human annotation.

Reports two numbers:
- DER (diarization error rate, 0.25 s collar): missed speech + false alarms +
  speaker confusion, as a share of reference speech.
- Speaker attribution accuracy: the share of AMI's reference utterances that
  DecisionTrail's segment alignment labels with the right speaker, after
  mapping anonymous labels to AMI speakers one-to-one. With --whisper the same
  is measured on Whisper's own segments, i.e. the full pipeline.

AMI audio (CC BY 4.0) is downloaded explicitly with --download-audio into
work/datasets/ami-audio/. Example:

    .\\.venv\\Scripts\\python.exe scripts\\evaluate_diarization.py --meeting ES2002a --download-audio
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_diarization.py --meeting ES2002a --num-speakers 4 --json out.json
"""
import argparse
import json
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.config import DEFAULT_DIARIZATION_DIR, DIARIZATION_MODEL_DIR, DIARIZATION_THRESHOLD  # noqa: E402
from backend.app.diarization import DiarizationEngine, align_speakers  # noqa: E402
from backend.app.diarization_metrics import attribution_accuracy, diarization_error_rate  # noqa: E402

AMI_AUDIO = "https://groups.inf.ed.ac.uk/ami/AMICorpusMirror/amicorpus/{meeting}/audio/{meeting}.Mix-Headset.wav"


def reference_segments(ami_dir, meeting):
    """AMI's manually timed speech segments: [{start, end, label}] with label = speaker letter."""
    segments = []
    for path in sorted((Path(ami_dir) / "segments").glob(f"{meeting}.*.segments.xml")):
        speaker = path.name.split(".")[1]
        for node in ET.parse(path).getroot().iter("segment"):
            start = float(node.get("transcriber_start"))
            end = float(node.get("transcriber_end"))
            if end > start:
                segments.append({"start": start, "end": end, "label": speaker})
    if not segments:
        raise SystemExit(f"No AMI segment annotation found for {meeting} in {ami_dir}/segments.")
    return sorted(segments, key=lambda item: (item["start"], item["end"]))


def download_audio(meeting, target):
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    url = AMI_AUDIO.format(meeting=meeting)
    print(f"Downloading {url}", flush=True)
    partial = target.with_suffix(".part")
    request = urllib.request.Request(url, headers={"User-Agent": "DecisionTrail-evaluation"})
    with urllib.request.urlopen(request, timeout=300) as response, partial.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            output.write(chunk)
    partial.rename(target)


def normalize(source, target):
    from backend.app.transcription import normalize_audio

    if not target.is_file():
        normalize_audio(source, target)
    return target


def majority_speaker(segment, reference):
    overlaps = {}
    for turn in reference:
        overlap = min(segment["end"], turn["end"]) - max(segment["start"], turn["start"])
        if overlap > 0:
            overlaps[turn["label"]] = overlaps.get(turn["label"], 0) + overlap
    return max(overlaps, key=overlaps.get) if overlaps else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--meeting", default="ES2002a")
    parser.add_argument("--ami", type=Path, default=ROOT / "work" / "datasets" / "ami",
                        help="extracted AMI manual annotations (contains segments/)")
    parser.add_argument("--audio", type=Path, help="meeting audio (default: work/datasets/ami-audio/<meeting>.Mix-Headset.wav)")
    parser.add_argument("--download-audio", action="store_true", help="download the AMI Mix-Headset recording if missing")
    parser.add_argument("--model-dir", type=Path, default=Path(DIARIZATION_MODEL_DIR or DEFAULT_DIARIZATION_DIR))
    parser.add_argument("--threshold", type=float, default=DIARIZATION_THRESHOLD)
    parser.add_argument("--num-speakers", type=int, help="tell clustering how many people spoke")
    parser.add_argument("--whisper", help="also transcribe with this local Whisper model (e.g. base.en) and score its segments")
    parser.add_argument("--json", type=Path, help="write the full result as JSON")
    args = parser.parse_args()

    reference = reference_segments(args.ami, args.meeting)
    audio_dir = ROOT / "work" / "datasets" / "ami-audio"
    source = args.audio or audio_dir / f"{args.meeting}.Mix-Headset.wav"
    if not source.is_file():
        if not args.download_audio:
            raise SystemExit(f"{source} not found. Pass --download-audio or --audio.")
        download_audio(args.meeting, source)
    audio = normalize(source, audio_dir / f"{args.meeting}.16k.wav")

    engine = DiarizationEngine(args.model_dir, threshold=args.threshold)
    started = time.perf_counter()
    turns = engine.turns(audio, args.num_speakers)
    seconds = time.perf_counter() - started

    der = diarization_error_rate(reference, turns)
    aligned = align_speakers([{"id": i, **item} for i, item in enumerate(reference)], turns)
    attribution = attribution_accuracy([(ref["label"], hyp["speaker_id"]) for ref, hyp in zip(reference, aligned)])
    result = {
        "meeting": args.meeting,
        "backend": engine.backend,
        "model_dir": str(args.model_dir),
        "threshold": args.threshold,
        "num_speakers_hint": args.num_speakers,
        "processing_seconds": round(seconds, 1),
        "audio_seconds": round(max(item["end"] for item in reference), 1),
        "der": der,
        "attribution_reference_segments": attribution,
    }
    if args.whisper:
        from backend.app.config import COMPUTE_TYPE, DEVICE, DATA_DIR
        from backend.app.transcription import WhisperEngine, validate_gpu_runtime

        validate_gpu_runtime(DEVICE, COMPUTE_TYPE)
        segments = WhisperEngine(DATA_DIR / "models", DEVICE, COMPUTE_TYPE).transcribe(audio, args.whisper, lambda *_: None)
        labelled = align_speakers(segments, turns)
        pairs = [(majority_speaker(item, reference), item["speaker_id"]) for item in labelled]
        result["attribution_whisper_segments"] = attribution_accuracy([pair for pair in pairs if pair[0] is not None])

    print(f"{args.meeting} · {engine.backend} · {result['processing_seconds']} s for {result['audio_seconds']} s of audio")
    print(f"DER {der['der']:.1%} (miss {der['miss']:.0f} s, false alarm {der['false_alarm']:.0f} s, "
          f"confusion {der['confusion']:.0f} s of {der['speech']:.0f} s speech); "
          f"speakers: {der['reference_speakers']} reference, {der['hypothesis_speakers']} found")
    print(f"Speaker attribution on AMI segments: {attribution['accuracy']:.1%} of {attribution['segments']}")
    if "attribution_whisper_segments" in result:
        whisper = result["attribution_whisper_segments"]
        print(f"Speaker attribution on Whisper segments: {whisper['accuracy']:.1%} of {whisper['segments']}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
