"""Compute word error rate from reference and plain-text hypothesis files."""
import argparse
import re
from pathlib import Path

def wer(reference, hypothesis):
    ref = re.findall(r"\b[\w']+\b", reference.lower())
    hyp = re.findall(r"\b[\w']+\b", hypothesis.lower())
    if not ref:
        raise ValueError("Reference must contain at least one word")
    row = list(range(len(hyp) + 1))
    for i, a in enumerate(ref, 1):
        next_row = [i]
        for j, b in enumerate(hyp, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (a != b)))
        row = next_row
    return row[-1] / len(ref)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("hypothesis", type=Path)
    args = parser.parse_args()
    print(f"Word error rate: {wer(args.reference.read_text(encoding='utf-8'), args.hypothesis.read_text(encoding='utf-8')):.2%}")
