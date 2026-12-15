"""Diarization error rate and speaker-attribution accuracy for evaluation.

Hypothesis labels are anonymous, so both metrics first find the one-to-one
mapping between reference and hypothesis speakers that agrees most (the
Hungarian algorithm), as standard DER scoring does.
"""


def best_mapping(scores):
    """Return {row: column} maximising the summed scores of a one-to-one matching.

    ``scores`` is a rectangular list of lists of non-negative numbers. Pure-Python
    Hungarian algorithm (O(n^3)); meetings have few speakers.
    """
    rows = len(scores)
    cols = len(scores[0]) if rows else 0
    if not rows or not cols:
        return {}
    size = max(rows, cols)
    peak = max(max(row) for row in scores)
    # Minimise cost = peak - score on a square matrix padded with zero-score cells.
    cost = [[peak - (scores[r][c] if r < rows and c < cols else 0) for c in range(size)] for r in range(size)]
    infinity = float("inf")
    u, v = [0.0] * (size + 1), [0.0] * (size + 1)
    match, way = [0] * (size + 1), [0] * (size + 1)
    for row in range(1, size + 1):
        match[0], column = row, 0
        minimum, used = [infinity] * (size + 1), [False] * (size + 1)
        while True:
            used[column] = True
            current, delta, chosen = match[column], infinity, 0
            for c in range(1, size + 1):
                if not used[c]:
                    reduced = cost[current - 1][c - 1] - u[current] - v[c]
                    if reduced < minimum[c]:
                        minimum[c], way[c] = reduced, column
                    if minimum[c] < delta:
                        delta, chosen = minimum[c], c
            for c in range(size + 1):
                if used[c]:
                    u[match[c]] += delta
                    v[c] -= delta
                else:
                    minimum[c] -= delta
            column = chosen
            if match[column] == 0:
                break
        while column:
            previous = way[column]
            match[column] = match[previous]
            column = previous
    result = {}
    for c in range(1, size + 1):
        r = match[c] - 1
        if r < rows and c - 1 < cols and scores[r][c - 1] > 0:
            result[r] = c - 1
    return result


def diarization_error_rate(reference, hypothesis, step=0.01, collar=0.25):
    """Frame-based DER with a forgiveness collar around reference boundaries.

    ``reference`` and ``hypothesis`` are lists of {"start", "end", "label"}
    turns in seconds. Returns a dict with der, miss, false_alarm, confusion and
    the scored speech time, all in seconds except der (a fraction).
    """
    import numpy as np

    end = max([turn["end"] for turn in reference + hypothesis] + [0.0])
    frames = int(np.ceil(end / step)) + 1

    def matrix(turns):
        labels = sorted({turn["label"] for turn in turns}, key=str)
        index = {label: i for i, label in enumerate(labels)}
        active = np.zeros((len(labels), frames), dtype=bool)
        for turn in turns:
            active[index[turn["label"]], int(round(turn["start"] / step)):int(round(turn["end"] / step))] = True
        return labels, active

    ref_labels, ref = matrix(reference)
    hyp_labels, hyp = matrix(hypothesis)
    scored = np.ones(frames, dtype=bool)
    if collar > 0:
        width = int(round(collar / step))
        for turn in reference:
            for boundary in (turn["start"], turn["end"]):
                centre = int(round(boundary / step))
                scored[max(0, centre - width):centre + width] = False
    ref, hyp = ref[:, scored], hyp[:, scored]

    ref_count = ref.sum(axis=0)
    hyp_count = hyp.sum(axis=0)
    together = (ref.astype(np.int64) @ hyp.T.astype(np.int64)).tolist() if len(ref_labels) and len(hyp_labels) else []
    mapping = best_mapping(together) if together else {}
    correct = sum(together[r][c] for r, c in mapping.items())

    total = float(ref_count.sum())
    miss = float(np.maximum(ref_count - hyp_count, 0).sum())
    false_alarm = float(np.maximum(hyp_count - ref_count, 0).sum())
    confusion = float(np.minimum(ref_count, hyp_count).sum() - correct)
    return {
        "der": (miss + false_alarm + confusion) / total if total else 0.0,
        "miss": miss * step,
        "false_alarm": false_alarm * step,
        "confusion": confusion * step,
        "speech": total * step,
        "reference_speakers": len(ref_labels),
        "hypothesis_speakers": len(hyp_labels),
        "mapping": {str(ref_labels[r]): str(hyp_labels[c]) for r, c in mapping.items()},
    }


def attribution_accuracy(pairs):
    """Share of segments whose predicted label maps to their true speaker.

    ``pairs`` is a list of (reference_speaker, predicted_label_or_None). Labels are
    mapped one-to-one by best agreement first; unlabelled predictions are wrong.
    """
    if not pairs:
        return {"accuracy": 0.0, "segments": 0, "correct": 0, "unlabelled": 0, "mapping": {}}
    references = sorted({ref for ref, _ in pairs}, key=str)
    predictions = sorted({pred for _, pred in pairs if pred is not None}, key=str)
    counts = [[0] * len(predictions) for _ in references]
    for ref, pred in pairs:
        if pred is not None:
            counts[references.index(ref)][predictions.index(pred)] += 1
    mapping = best_mapping(counts) if predictions else {}
    correct = sum(counts[r][c] for r, c in mapping.items())
    return {
        "accuracy": correct / len(pairs),
        "segments": len(pairs),
        "correct": correct,
        "unlabelled": sum(1 for _, pred in pairs if pred is None),
        "mapping": {str(references[r]): str(predictions[c]) for r, c in mapping.items()},
    }
