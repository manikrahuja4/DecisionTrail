"""Fine-tune the decision-line detector (DeBERTa-v3) and export it to ONNX for the app.

Runs in the training environment:
  .venv-train\\Scripts\\python scripts/train_line_classifier.py               # train, pick best epoch, export
  .venv-train\\Scripts\\python scripts/train_line_classifier.py --export-only # re-export the saved best model

Inputs: work/linecls/{train,validation,test}.jsonl and eval_meetings.json (scripts/build_line_data.py),
base weights in work/models/deberta-v3-base (downloaded explicitly). Outputs in work/linecls/:
  best/                       the best epoch by validation average precision (PyTorch)
  probs_<split>.jsonl         one probability per validation/test line
  export/model.onnx, tokenizer.json, detector.json   what the app loads
The decision threshold is chosen on VALIDATION meetings only (--target-precision, decision level) and
then reported, unchanged, on the test meetings.
"""
import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import torch
from torch.utils.data import DataLoader
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.detector import MAX_LEN, group_spans  # noqa: E402

DATA = ROOT / "work" / "linecls"
BASE = ROOT / "work" / "models" / "deberta-v3-base"


def load(split):
    return [json.loads(line) for line in (DATA / f"{split}.jsonl").open(encoding="utf-8")]


def batches(tokenizer, rows, size, shuffle):
    def collate(items):
        encoded = tokenizer([r["target"] for r in items], [r["context"] for r in items], truncation="only_second",
                            max_length=MAX_LEN, padding=True, return_tensors="pt")
        encoded["labels"] = torch.tensor([r["label"] for r in items])
        return encoded
    return DataLoader(rows, batch_size=size, shuffle=shuffle, collate_fn=collate)


@torch.no_grad()
def predict(model, tokenizer, rows, device, size=64):
    model.eval()
    out = []
    for batch in batches(tokenizer, rows, size, False):
        batch = {k: v.to(device) for k, v in batch.items() if k != "labels"}
        with torch.autocast("cuda", dtype=torch.float16, enabled=device == "cuda"):
            logits = model(**batch).logits.float()
        out.extend(torch.softmax(logits, -1)[:, 1].tolist())
    model.train()
    return out


def average_precision(probs, labels):
    pairs = sorted(zip(probs, labels), key=lambda x: -x[0])
    positives = sum(labels) or 1
    hits, total = 0, 0.0
    for rank, (_, label) in enumerate(pairs, 1):
        if label:
            hits += 1
            total += hits / rank
    return total / positives


def decision_scores(rows, probs, threshold, meetings, dataset=None):
    """Decision-level scores: a span is correct if it holds evidence of a labelled decision; a decision is
    found if any of its evidence lines lies in a span. Lines left out of labelling never count either way."""
    by_meeting = {}
    for row, p in zip(rows, probs):
        by_meeting.setdefault(row["meeting_id"], {})[row["segment_id"]] = p
    spans_total = spans_correct = gold = found = 0
    for meeting_id, scores in by_meeting.items():
        meeting = meetings[meeting_id]
        if dataset and meeting["dataset"] != dataset:
            continue
        order = meeting["lines"]
        position = {sid: i for i, sid in enumerate(order)}
        flagged = [position[sid] for sid, p in scores.items() if p >= threshold]
        evidence = [set(position[s] for s in d if s in position) for d in meeting["decisions"]]
        all_evidence = set().union(*evidence) if evidence else set()
        spans = group_spans(flagged)
        spans_total += len(spans)
        spans_correct += sum(1 for a, b in spans if any(a <= p <= b for p in all_evidence))
        gold += len(evidence)
        found += sum(1 for e in evidence if any(a <= p <= b for a, b in spans for p in e))
    precision = spans_correct / spans_total if spans_total else None
    recall = found / gold if gold else None
    return {"threshold": threshold, "precision": precision, "recall": recall, "spans": spans_total,
            "gold_decisions": gold}


def sweep(rows, probs, meetings, dataset=None):
    return [decision_scores(rows, probs, t / 100, meetings, dataset) for t in range(5, 100, 5)]


def choose_threshold(rows, probs, meetings, target):
    """Lowest threshold (most recall) whose validation decision precision reaches the target, on mock and
    AMI pooled; if none reaches it, the threshold with the best F1."""
    candidates = [decision_scores(rows, probs, t / 100, meetings) for t in range(5, 100)]
    ok = [c for c in candidates if c["precision"] is not None and c["precision"] >= target]
    if ok:
        return min(ok, key=lambda c: c["threshold"]), True
    def f1(c):
        p, r = c["precision"] or 0, c["recall"] or 0
        return 2 * p * r / (p + r) if p + r else 0
    return max(candidates, key=f1), False


def export(model_dir, out_dir, threshold, report):
    from transformers import AutoTokenizer as Tok
    model = AutoModelForSequenceClassification.from_pretrained(model_dir, dtype=torch.float32).eval()
    tokenizer = Tok.from_pretrained(model_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sample = tokenizer(["Project Manager: OK, let's do that."], ["a | b [TARGET] c"], return_tensors="pt")
    torch.onnx.export(model, (sample["input_ids"], sample["attention_mask"]), str(out_dir / "model.onnx"),
                      input_names=["input_ids", "attention_mask"], output_names=["logits"],
                      dynamic_axes={"input_ids": {0: "batch", 1: "seq"}, "attention_mask": {0: "batch", 1: "seq"},
                                    "logits": {0: "batch"}}, opset_version=17, dynamo=False)
    tokenizer.backend_tokenizer.save(str(out_dir / "tokenizer.json"))
    (out_dir / "detector.json").write_text(json.dumps({"threshold": threshold, "max_len": MAX_LEN,
                                                       "base_model": "microsoft/deberta-v3-base", **report},
                                                      indent=2), encoding="utf-8")
    print(f"Exported to {out_dir}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--target-precision", type=float, default=0.8)
    parser.add_argument("--export-only", action="store_true")
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    meetings = json.loads((DATA / "eval_meetings.json").read_text(encoding="utf-8"))
    validation, test = load("validation"), load("test")

    if not args.export_only:
        train = load("train")
        tokenizer = AutoTokenizer.from_pretrained(BASE)
        model = AutoModelForSequenceClassification.from_pretrained(BASE, num_labels=2, dtype=torch.float32).to(device)
        loader = batches(tokenizer, train, args.batch, True)
        optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
        steps = len(loader) * args.epochs
        scheduler = get_linear_schedule_with_warmup(optimizer, int(0.1 * steps), steps)
        scaler = torch.amp.GradScaler(enabled=device == "cuda")
        best_ap, history = -1.0, []
        print(f"train={len(train)} validation={len(validation)} test={len(test)} steps={steps}", flush=True)
        started = time.time()
        for epoch in range(1, args.epochs + 1):
            for step, batch in enumerate(loader, 1):
                batch = {k: v.to(device) for k, v in batch.items()}
                with torch.autocast("cuda", dtype=torch.float16, enabled=device == "cuda"):
                    loss = model(**batch).loss
                scaler.scale(loss).backward()
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(optimizer)
                scaler.update()
                optimizer.zero_grad()
                scheduler.step()
                if step % 100 == 0:
                    print(f"epoch {epoch} step {step}/{len(loader)} loss {loss.item():.4f} "
                          f"{time.time() - started:.0f}s", flush=True)
            probs = predict(model, tokenizer, validation, device)
            ap = average_precision(probs, [r["label"] for r in validation])
            pick, _ = choose_threshold(validation, probs, meetings, args.target_precision)
            history.append({"epoch": epoch, "validation_line_ap": round(ap, 4), "at_threshold": pick})
            print(json.dumps(history[-1]), flush=True)
            if ap > best_ap:
                best_ap = ap
                model.save_pretrained(DATA / "best")
                tokenizer.save_pretrained(DATA / "best")
        (DATA / "history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")

    tokenizer = AutoTokenizer.from_pretrained(DATA / "best")
    model = AutoModelForSequenceClassification.from_pretrained(DATA / "best", dtype=torch.float32).to(device)
    report = {}
    for name, rows in (("validation", validation), ("test", test)):
        probs = predict(model, tokenizer, rows, device)
        with (DATA / f"probs_{name}.jsonl").open("w", encoding="utf-8") as handle:
            for row, p in zip(rows, probs):
                handle.write(json.dumps({"meeting_id": row["meeting_id"], "segment_id": row["segment_id"],
                                         "label": row["label"], "p": round(p, 5)}) + "\n")
        report[name] = {"probs": probs, "rows": rows}
    pick, reached = choose_threshold(validation, report["validation"]["probs"], meetings, args.target_precision)
    threshold = pick["threshold"]
    summary = {"target_precision": args.target_precision, "target_reached_on_validation": reached}
    for name in ("validation", "test"):
        rows, probs = report[name]["rows"], report[name]["probs"]
        summary[name] = {"line_ap": round(average_precision(probs, [r["label"] for r in rows]), 4),
                         "all": decision_scores(rows, probs, threshold, meetings),
                         "ami": decision_scores(rows, probs, threshold, meetings, "ami"),
                         "mock": decision_scores(rows, probs, threshold, meetings, "mock"),
                         "sweep_ami": sweep(rows, probs, meetings, "ami"),
                         "sweep_mock": sweep(rows, probs, meetings, "mock")}
    (DATA / "report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v if not isinstance(v, dict) else {x: y for x, y in v.items() if not x.startswith("sweep")}
                      for k, v in summary.items()}, indent=2))
    model.cpu()
    export(DATA / "best", DATA / "export", threshold,
           {"validation": {k: summary["validation"][k] for k in ("all", "ami", "mock")},
            "test": {k: summary["test"][k] for k in ("all", "ami", "mock")}})


if __name__ == "__main__":
    main()
