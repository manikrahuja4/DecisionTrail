"""Decision-line detector: step 1 of two-step extraction.

A small local classifier (fine-tuned DeBERTa-v3, exported to ONNX; see scripts/train_line_classifier.py)
scores every transcript line: is it evidence of a decision? Lines above a threshold chosen on
validation meetings are grouped into spans, and only those spans go to the language model (step 2).
Runs with onnxruntime and tokenizers, both already installed for faster-whisper; never a hosted API.
"""
import json
import math
from pathlib import Path

BEFORE, AFTER = 3, 2
MAX_LEN = 160
SPAN_GAP = 2  # flagged lines at most this many lines apart belong to one span


def line_text(speaker, text):
    text = " ".join(str(text or "").split())
    return f"{speaker}: {text}" if speaker else text


def pair_for(lines, index):
    """(target line, context) exactly as in training: the target first, then 3 lines before and 2 after."""
    before = [line_text(*lines[i]) for i in range(max(0, index - BEFORE), index)]
    after = [line_text(*lines[i]) for i in range(index + 1, min(len(lines), index + 1 + AFTER))]
    return line_text(*lines[index]), " | ".join(before) + " [TARGET] " + " | ".join(after)


def group_spans(flagged_positions, gap=SPAN_GAP):
    """Group sorted line positions into spans [(first, last)] when consecutive flags are <= gap apart."""
    spans = []
    for position in sorted(flagged_positions):
        if spans and position - spans[-1][1] <= gap:
            spans[-1][1] = position
        else:
            spans.append([position, position])
    return [tuple(span) for span in spans]


class DetectorUnavailable(RuntimeError):
    pass


class DecisionDetector:
    """Loads model.onnx, tokenizer.json and detector.json (threshold, metrics) from one folder."""

    def __init__(self, folder):
        folder = Path(folder)
        try:
            import onnxruntime
            from tokenizers import Tokenizer
        except ImportError as exc:  # pragma: no cover - both ship with faster-whisper
            raise DetectorUnavailable("onnxruntime and tokenizers are required for the decision detector.") from exc
        if not (folder / "model.onnx").exists() or not (folder / "tokenizer.json").exists():
            raise DetectorUnavailable(f"No decision detector in {folder}.")
        self.config = json.loads((folder / "detector.json").read_text(encoding="utf-8"))
        self.threshold = float(self.config["threshold"])
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(MAX_LEN, strategy="only_second")
        self.session = onnxruntime.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}

    def score(self, lines, batch=32):
        """lines: [(speaker, text)] in meeting order. Returns one probability per line."""
        import numpy as np
        probabilities = []
        pairs = [pair_for(lines, index) for index in range(len(lines))]
        for start in range(0, len(pairs), batch):
            encoded = self.tokenizer.encode_batch(pairs[start:start + batch])
            width = max(len(item.ids) for item in encoded)
            ids = np.zeros((len(encoded), width), dtype=np.int64)
            mask = np.zeros((len(encoded), width), dtype=np.int64)
            for row, item in enumerate(encoded):
                ids[row, :len(item.ids)] = item.ids
                mask[row, :len(item.ids)] = 1
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feeds["token_type_ids"] = np.zeros_like(ids)
            logits = self.session.run(None, feeds)[0]
            for low, high in logits.tolist():
                probabilities.append(1 / (1 + math.exp(low - high)))
        return probabilities

    def spans(self, lines, threshold=None):
        """[(first, last, best probability)] line-position spans above the threshold."""
        cut = self.threshold if threshold is None else threshold
        probabilities = self.score(lines)
        flagged = [index for index, value in enumerate(probabilities) if value >= cut]
        return [(first, last, max(probabilities[first:last + 1])) for first, last in group_spans(flagged)]
