"""Score a focused adapter on passage sets: how likely it says yes, against the labelled answer.

For each passage the model's probability of the "yes" answer is read at the one token that decides
it (see train_qlora.branch_indexes). Reports, per job: accuracy at the model's own choice, ranking
quality (AUC), and precision/recall at cut-offs. A cut-off is chosen on validation only, then
applied unchanged to the test sets.

  .venv-train\\Scripts\\python scripts/evaluate_focused.py --adapter work/finetune/focused3/adapter_focused3/epoch1
"""
import argparse
import json
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import train_qlora as tq  # noqa: E402
from peft import PeftModel  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig  # noqa: E402


def auc(pairs):
    pos = [p for p, y in pairs if y]
    neg = [p for p, y in pairs if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return round(wins / (len(pos) * len(neg)), 3)


def at(pairs, cut):
    tp = sum(p >= cut and y for p, y in pairs)
    fp = sum(p >= cut and not y for p, y in pairs)
    fn = sum(p < cut and y for p, y in pairs)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return {"cut": cut, "precision": round(prec, 3), "recall": round(rec, 3), "said_yes": tp + fp,
            "f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", default="", help="adapter folder; empty = the base model")
    ap.add_argument("--data", default=str(ROOT / "work/finetune/focused3"))
    ap.add_argument("--sets", default="validation,test,test_elitr")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    path = tq.base_model_path()
    tok = AutoTokenizer.from_pretrained(path)
    model = AutoModelForCausalLM.from_pretrained(path, device_map={"": 0}, dtype=torch.float16, use_kernels=False,
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.float16, bnb_4bit_use_double_quant=True))
    if args.adapter:
        model = PeftModel.from_pretrained(model, args.adapter)
    model.eval()
    branches = tq.branch_indexes(tok)
    choice = {}
    for job, (no, yes) in tq.JOB_ANSWERS.items():
        n, y = (tok(t, add_special_tokens=False)["input_ids"] for t in (no, yes))
        b = branches[job]
        choice[job] = (n[:b], n[b], y[b])           # shared prefix, "no" token, "yes" token
    report = {"adapter": args.adapter or "base"}
    for name in args.sets.split(","):
        rows = [json.loads(l) for l in (Path(args.data) / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
        scores = {}
        with torch.no_grad():
            for row in rows:
                job = tq.job_of(row)
                prefix, no, yes = choice[job]
                text = tok.apply_chat_template([{"role": "user", "content": row["prompt"]}], add_generation_prompt=True, tokenize=False)
                ids = tok(text, add_special_tokens=False)["input_ids"] + prefix
                with torch.autocast("cuda", dtype=torch.float16):
                    logits = model(input_ids=torch.tensor([ids]).cuda(), logits_to_keep=1).logits[0, -1].float()
                p = torch.softmax(logits[[no, yes]], 0)[1].item()
                scores.setdefault(job, []).append((p, tq.is_positive(row), bool(logits.argmax() == yes)))
        report[name] = {}
        for job, items in scores.items():
            pairs = [(p, y) for p, y, _ in items]
            report[name][job] = {"examples": len(items), "positive": sum(y for _, y in pairs), "auc": auc(pairs),
                                 "own_choice": {"right_when_yes": round(sum(c for _, y, c in items if y) / max(1, sum(y for _, y in pairs)), 3),
                                                "right_when_no": round(sum(not c for _, y, c in items if not y) / max(1, sum(not y for _, y in pairs)), 3)},
                                 "cuts": [at(pairs, c) for c in (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9)],
                                 "scores": [round(p, 4) for p, _ in pairs], "labels": [y for _, y in pairs]}
        print(name, json.dumps({j: {k: v for k, v in r.items() if k not in ("scores", "labels", "cuts")} for j, r in report[name].items()}), flush=True)
    if "validation" in report:
        for job in report["validation"]:
            best = max(report["validation"][job]["cuts"], key=lambda r: (r["f1"], r["precision"]))
            report.setdefault("chosen_on_validation", {})[job] = best["cut"]
            for name in args.sets.split(","):
                if name != "validation" and job in report.get(name, {}):
                    r = report[name][job]
                    print(f"{name} {job} at validation cut {best['cut']}:", at(list(zip(r["scores"], r["labels"])), best["cut"]), flush=True)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
