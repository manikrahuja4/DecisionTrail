"""Local speaker diarization: anonymous "who spoke when" labels, never identities.

Two local back ends are supported. The worker picks one from the files in
DIARIZATION_MODEL_DIR:

- sherpa-onnx (default, ``segmentation.onnx`` + ``embedding.onnx``): pyannote's
  segmentation-3.0 model exported to ONNX, an ONNX speaker-embedding model and
  clustering. Runs on the CPU without PyTorch or a Hugging Face account.
  ``scripts/download_diarization_model.py`` downloads and verifies the files.
- pyannote.audio 3.x (``config.yaml``): the original PyTorch pipeline, kept for
  comparison. Its weights are gated and need a Hugging Face token to download.

Both only produce anonymous labels (SPEAKER_00, SPEAKER_01, ...). A person maps
labels to names in the Speakers tab; there is no voice biometrics.
"""
import os
import wave
from pathlib import Path

SAMPLE_RATE = 16000
# A transcript segment that falls into a short gap between diarization turns
# (Whisper and the segmentation model cut speech slightly differently) takes
# the nearest turn's speaker if that turn is at most this many seconds away.
NEAREST_TURN_SECONDS = 0.5
MAX_SPEAKERS = 20
# Per-sentence voice embeddings from clips shorter than this are too unreliable
# to cluster; such sentences stay unlabelled for a person to assign.
MIN_SENTENCE_SECONDS = 0.3


class DiarizationError(RuntimeError):
    """Diarization could not run; the transcript itself is still valid."""


def label_name(index):
    return f"SPEAKER_{index:02d}"


def align_speakers(segments, turns, nearest=NEAREST_TURN_SECONDS):
    """Give each transcript segment the speaker whose turns overlap it most.

    Labels are renumbered by first appearance, so SPEAKER_00 is whoever speaks
    first. Segment IDs, timestamps and text are never changed. A segment with no
    overlapping turn takes the nearest turn within ``nearest`` seconds, otherwise
    it stays unlabelled (``speaker_id`` None).
    """
    ordered = sorted(turns, key=lambda turn: (turn["start"], turn["end"], str(turn["label"])))
    label_order = {}
    for turn in ordered:
        label_order.setdefault(turn["label"], label_name(len(label_order)))

    aligned = []
    for segment in segments:
        start, end = segment.get("start"), segment.get("end")
        label = None
        if start is not None and end is not None and end > start:
            overlaps = {}
            for turn in ordered:
                overlap = min(end, turn["end"]) - max(start, turn["start"])
                if overlap > 0:
                    overlaps[turn["label"]] = overlaps.get(turn["label"], 0.0) + overlap
            if overlaps:
                label = max(overlaps, key=lambda key: (overlaps[key], -list(label_order).index(key)))
            else:
                best_distance = None
                for turn in ordered:
                    distance = max(turn["start"] - end, start - turn["end"])
                    if distance <= nearest and (best_distance is None or distance < best_distance):
                        label, best_distance = turn["label"], distance
        aligned.append({**segment, "speaker_id": label_order[label] if label is not None else None})
    return aligned


def label_sentences(segments, labels):
    """Apply one cluster label per transcript segment, renumbered by first appearance."""
    order = {}
    return [{**segment, "speaker_id": label_name(order.setdefault(label, len(order))) if label is not None else None}
            for segment, label in zip(segments, labels)]


def read_wav(path):
    """Read the worker's normalized 16 kHz mono PCM WAV as float32 samples."""
    import numpy as np

    with wave.open(str(path), "rb") as recording:
        if recording.getframerate() != SAMPLE_RATE or recording.getnchannels() != 1 or recording.getsampwidth() != 2:
            raise DiarizationError("Diarization expects the normalized 16 kHz mono recording.")
        frames = recording.readframes(recording.getnframes())
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def backend_for(model_dir):
    """Name the back end whose files are in ``model_dir``, or None."""
    model_dir = Path(model_dir)
    if (model_dir / "segmentation.onnx").is_file() and (model_dir / "embedding.onnx").is_file():
        return "sherpa-onnx"
    if (model_dir / "config.yaml").is_file():
        return "pyannote"
    return None


class SherpaOnnxDiarizer:
    """pyannote segmentation-3.0 (ONNX) + speaker embeddings + clustering, on the CPU."""

    backend = "sherpa-onnx"

    def __init__(self, model_dir, threshold=0.9, threads=2):
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise DiarizationError(
                "Local diarization needs the sherpa-onnx package. Install backend/requirements-diarization.txt."
            ) from exc
        self.sherpa = sherpa_onnx
        self.model_dir = Path(model_dir)
        self.threshold = threshold
        self.threads = threads
        self.pipelines = {}

    def pipeline(self, num_speakers):
        key = num_speakers or 0
        if key not in self.pipelines:
            so = self.sherpa
            config = so.OfflineSpeakerDiarizationConfig(
                segmentation=so.OfflineSpeakerSegmentationModelConfig(
                    pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(
                        model=str(self.model_dir / "segmentation.onnx")
                    ),
                    num_threads=self.threads,
                ),
                embedding=so.SpeakerEmbeddingExtractorConfig(
                    model=str(self.model_dir / "embedding.onnx"), num_threads=self.threads
                ),
                # A known speaker count fixes the number of clusters; otherwise
                # the distance threshold decides how many speakers there are.
                clustering=so.FastClusteringConfig(num_clusters=num_speakers or -1, threshold=self.threshold),
                min_duration_on=0.3,
                min_duration_off=0.5,
            )
            if not config.validate():
                raise DiarizationError("The local diarization model files are incomplete or invalid.")
            # Keep one pipeline in memory; the speaker hint changes only clustering.
            self.pipelines = {key: so.OfflineSpeakerDiarization(config)}
        return self.pipelines[key]

    def turns(self, path, samples, num_speakers=None, progress=None):
        pipeline = self.pipeline(num_speakers)
        if pipeline.sample_rate != SAMPLE_RATE:
            raise DiarizationError("The diarization model expects a different sample rate.")

        def callback(done, total):
            # Runs inside native code: never let an exception escape here.
            try:
                if progress and total:
                    progress(done / total)
            except Exception:
                pass
            return 0

        result = pipeline.process(samples, callback=callback).sort_by_start_time()
        return [{"start": float(item.start), "end": float(item.end), "label": int(item.speaker)} for item in result]

    def sentence_labels(self, samples, segments, num_speakers, progress=None):
        """Cluster one voice embedding per transcript segment into ``num_speakers`` groups.

        The segmentation model misses quick speaker changes without a pause, which
        merges a short reply into the previous speaker's turn. Whisper's segment
        boundaries usually do fall at those changes, so with a known speaker count
        each segment is embedded and clustered on its own. Returns None when too
        few segments are long enough, so the caller can fall back to turns.
        """
        import numpy as np

        so = self.sherpa
        if getattr(self, "extractor", None) is None:
            self.extractor = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(
                model=str(self.model_dir / "embedding.onnx"), num_threads=self.threads))
        usable, embeddings = [], []
        for index, segment in enumerate(segments):
            start, end = segment.get("start"), segment.get("end")
            if start is None or end is None or end - start < MIN_SENTENCE_SECONDS:
                continue
            clip = samples[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)]
            if len(clip) < MIN_SENTENCE_SECONDS * SAMPLE_RATE:
                continue
            stream = self.extractor.create_stream()
            stream.accept_waveform(SAMPLE_RATE, clip)
            stream.input_finished()
            embeddings.append(self.extractor.compute(stream))
            usable.append(index)
            if progress:
                progress(len(usable) / len(segments))
        if len(usable) <= num_speakers:
            return None
        clusters = so.FastClustering(so.FastClusteringConfig(num_clusters=num_speakers, threshold=self.threshold))(
            np.asarray(embeddings, dtype=np.float32))
        labels = [None] * len(segments)
        for index, cluster in zip(usable, clusters):
            labels[index] = int(cluster)
        return labels


class PyannoteDiarizer:
    """pyannote.audio 3.x pipeline from a local directory (PyTorch)."""

    backend = "pyannote"

    def __init__(self, model_dir, device="cpu"):
        model_dir = Path(model_dir)
        os.environ.setdefault("HF_HUB_CACHE", str(model_dir.parent / "hf-cache"))
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        try:
            import torch
            from pyannote.audio import Pipeline
        except ImportError as exc:
            raise DiarizationError(
                "This model directory needs pyannote.audio 3.x and PyTorch, which are not installed."
            ) from exc
        try:
            self.pipeline = Pipeline.from_pretrained(str(model_dir))
            self.pipeline.to(torch.device(device))
        except Exception as exc:
            raise DiarizationError("The local pyannote model could not be loaded. Check the cached weights.") from exc

    def turns(self, path, samples, num_speakers=None, progress=None):
        options = {"num_speakers": num_speakers} if num_speakers else {}
        annotation = self.pipeline(str(path), **options)
        return [
            {"start": float(turn.start), "end": float(turn.end), "label": label}
            for turn, _, label in annotation.itertracks(yield_label=True)
        ]


class DiarizationEngine:
    """Loads the configured local back end once and labels transcript segments."""

    def __init__(self, model_dir, device="cpu", threshold=0.9):
        self.model_dir = Path(model_dir)
        if not self.model_dir.is_dir():
            raise DiarizationError("The configured local diarization model directory does not exist.")
        backend = backend_for(self.model_dir)
        if backend == "sherpa-onnx":
            self.diarizer = SherpaOnnxDiarizer(self.model_dir, threshold)
        elif backend == "pyannote":
            self.diarizer = PyannoteDiarizer(self.model_dir, device)
        else:
            raise DiarizationError(
                "No diarization model was found. Run scripts/download_diarization_model.py first."
            )
        self.backend = backend

    def turns(self, path, num_speakers=None, progress=None):
        samples = read_wav(path)
        if not len(samples):
            return []
        try:
            return self.diarizer.turns(path, samples, num_speakers, progress)
        except DiarizationError:
            raise
        except Exception as exc:
            raise DiarizationError("Local speaker diarization could not process this recording.") from exc

    def attach(self, path, segments, num_speakers=None, progress=None):
        # With a known speaker count, sherpa-onnx labels each transcript segment
        # from its own voice embedding. Without one, the threshold is calibrated
        # for turn-length clips, so turns are detected first and aligned.
        if num_speakers and hasattr(self.diarizer, "sentence_labels"):
            samples = read_wav(path)
            try:
                labels = self.diarizer.sentence_labels(samples, segments, num_speakers, progress)
            except Exception as exc:
                raise DiarizationError("Local speaker diarization could not process this recording.") from exc
            if labels is not None:
                return label_sentences(segments, labels)
        return align_speakers(segments, self.turns(path, num_speakers, progress))
