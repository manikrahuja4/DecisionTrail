"""QLoRA fine-tuning of the local extraction model on a 4 GB GPU (FYP-I Gantt row 11).

Base model: Qwen2.5-1.5B-Instruct, the same model family the app runs in Ollama
(qwen2.5:1.5b). Weights are downloaded explicitly into work/models/ on first
use; training data comes from scripts/build_finetune_data.py. Loss is computed
on the assistant answer only, using the model's own chat template so the
adapter matches how Ollama formats /api/generate prompts.

Settings for a Quadro T1000 (4 GB, Turing, no bf16): 4-bit NF4 weights,
fp16 compute, LoRA r=16 on all attention and MLP projections, batch 1 with
gradient accumulation 8, gradient checkpointing, max 2048 tokens.

Usage (training environment, see backend/requirements-training.txt):
  .venv-train\\Scripts\\python scripts/train_qlora.py --data work/finetune/iter5 --run iter5 [--epochs 2] [--limit N]
  .venv-train\\Scripts\\python scripts/train_qlora.py --data work/finetune/iter5 --run iter5-ep2 --merge \\
      --adapter work/finetune/iter5/adapter_iter5/epoch2   # write merged fp16 model

Naming: each training iteration N lives in work/finetune/iterN/ with adapter_iterN/
and one merged_iterN-epE/ per exported epoch (see work/finetune/NAMES.md).
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import torch
from huggingface_hub import snapshot_download
from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, get_cosine_schedule_with_warmup

ROOT = Path(__file__).resolve().parents[1]
BASE_ID = "Qwen/Qwen2.5-1.5B-Instruct"
BASE_DIR = ROOT / "work" / "models" / "Qwen2.5-1.5B-Instruct"
DATA_DIR = ROOT / "work" / "finetune" / "iter1"
ADAPTER_DIR = DATA_DIR / "adapter"
MERGED_DIR = DATA_DIR / "merged"


def configure(data_dir, run_name):
    """Point the data, adapter and merged-model folders at one training run."""
    global DATA_DIR, ADAPTER_DIR, MERGED_DIR
    DATA_DIR = Path(data_dir)
    ADAPTER_DIR = DATA_DIR / (f"adapter_{run_name}" if run_name else "adapter")
    MERGED_DIR = DATA_DIR / (f"merged_{run_name}" if run_name else "merged")


def base_model_path():
    if not (BASE_DIR / "config.json").exists():
        print(f"Downloading {BASE_ID} into {BASE_DIR} (explicit, one time)...", flush=True)
        snapshot_download(BASE_ID, local_dir=BASE_DIR,
                          allow_patterns=["*.json", "*.safetensors", "*.txt", "merges.txt", "vocab.json"])
    return BASE_DIR


def encode(tokenizer, row, max_len):
    messages = [{"role": "user", "content": row["prompt"]}]
    prompt_text = tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    answer_ids = tokenizer(row["completion"] + tokenizer.eos_token, add_special_tokens=False)["input_ids"]
    ids = (prompt_ids + answer_ids)[:max_len]
    labels = ([-100] * len(prompt_ids) + answer_ids)[:max_len]
    return torch.tensor(ids), torch.tensor(labels)


# Answers start '{"decisions":' and the next token is ' []' (nothing to extract)
# or ' [{"' (at least one decision). That single token decides recall.
BRANCH_INDEX = 4


def answer_loss(model, ids, labels):
    """Summed cross-entropy over answer tokens, plus whether the branch token is right.

    Logits are computed only for answer positions (``logits_to_keep``): a
    151k-vocabulary logit tensor for every prompt token does not fit next to
    the model on a 4 GB GPU. The loss is a token *sum*: dividing by each
    answer's own length would give the ' []' token of a 6-token empty answer
    25x the weight of the ' [{"' token of a 150-token answer, which teaches
    the model to always answer "no decisions" (observed in the first run).
    """
    answer = int((labels != -100).sum())
    with torch.autocast("cuda", dtype=torch.float16):
        logits = model(input_ids=ids[None].cuda(), logits_to_keep=answer + 1).logits[0, :-1].float()
    targets = ids[-answer:].cuda()
    loss = torch.nn.functional.cross_entropy(logits, targets, reduction="sum")
    branch_ok = bool(logits[BRANCH_INDEX].argmax() == targets[BRANCH_INDEX]) if answer > BRANCH_INDEX else None
    return loss, answer, branch_ok


def load_rows(split, limit=None):
    rows = [json.loads(line) for line in (DATA_DIR / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()]
    return rows[:limit] if limit else rows


def train(args):
    path = base_model_path()
    tokenizer = AutoTokenizer.from_pretrained(path)
    model = AutoModelForCausalLM.from_pretrained(
        path, device_map={"": 0}, torch_dtype=torch.float16, use_kernels=False,  # Triton kernels need Linux
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.float16,
                                               bnb_4bit_use_double_quant=True))
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    if args.resume:
        # Continue from a saved checkpoint (adapter weights only; the schedule restarts at --skip-steps).
        model = PeftModel.from_pretrained(model, args.resume, is_trainable=True)
    else:
        model = get_peft_model(model, LoraConfig(
            r=args.rank, lora_alpha=args.rank * 2, lora_dropout=0.05, task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    model.print_trainable_parameters()

    train_rows = load_rows("train", args.limit)
    val_rows = load_rows("validation", args.limit)
    # Validation loss on chunks that contain decisions plus an equal number without.
    positives = [r for r in val_rows if json.loads(r["completion"])["decisions"]]
    negatives = [r for r in val_rows if not json.loads(r["completion"])["decisions"]]
    val_rows = positives + random.Random(1).sample(negatives, min(len(negatives), len(positives)))
    train_data = [encode(tokenizer, row, args.max_len) for row in train_rows]
    val_data = [encode(tokenizer, row, args.max_len) for row in val_rows]

    mean_tokens = sum(int((labels != -100).sum()) for _, labels in train_data) / len(train_data)
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr)
    steps = math.ceil(len(train_data) * args.epochs / args.accum)
    scheduler = get_cosine_schedule_with_warmup(optimizer, max(1, steps // 10), steps)
    scaler = torch.amp.GradScaler("cuda")
    log = []

    def evaluate():
        """Token-level validation loss and branch accuracy on chunks with / without decisions."""
        model.eval()
        total = tokens = 0
        branch = {True: [0, 0], False: [0, 0]}
        with torch.no_grad():
            for (ids, labels), row in zip(val_data, val_rows):
                loss, count, ok = answer_loss(model, ids, labels)
                total += loss.item()
                tokens += count
                positive = bool(json.loads(row["completion"])["decisions"])
                branch[positive][0] += bool(ok)
                branch[positive][1] += 1
        model.train()
        return {"val_loss": round(total / max(tokens, 1), 4),
                "branch_acc_with_decisions": round(branch[True][0] / max(branch[True][1], 1), 3),
                "branch_acc_without": round(branch[False][0] / max(branch[False][1], 1), 3)}

    rng = random.Random(7)
    model.train()
    step, started = 0, time.time()
    ADAPTER_DIR.mkdir(parents=True, exist_ok=True)
    for _ in range(args.skip_steps):
        scheduler.step()
    print(f"train={len(train_data)} val={len(val_data)} optimizer steps={steps}", flush=True)
    log.append({"epoch": 0, **evaluate()})
    print(log[-1], flush=True)
    for epoch in range(1, args.epochs + 1):
        order = list(range(len(train_data)))
        rng.shuffle(order)
        running, recent = 0.0, []
        for index, item in enumerate(order, 1):
            if (epoch - 1) * math.ceil(len(order) / args.accum) + math.ceil(index / args.accum) <= args.skip_steps:
                continue  # already trained before the checkpoint we resumed from
            ids, labels = train_data[item]
            loss_sum, count, _ = answer_loss(model, ids, labels)
            # Every answer token has the same weight across the accumulation batch.
            loss = loss_sum / (mean_tokens * args.accum)
            scaler.scale(loss).backward()
            running += loss_sum.item() / count
            if index % args.accum == 0 or index == len(order):
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(optimizer)
                scaler.update()
                optimizer.zero_grad(set_to_none=True)
                scheduler.step()
                step += 1
                recent.append(running / (args.accum if index % args.accum == 0 else index % args.accum))
                running = 0.0
                if step % 5 == 0:
                    print(f"epoch {epoch} step {step + args.skip_steps}/{steps} train_loss "
                          f"{sum(recent[-5:]) / len(recent[-5:]):.4f} {time.time() - started:.0f}s", flush=True)
                if args.save_every and step % args.save_every == 0:
                    # A crash or reboot now costs at most save_every steps (run 2 lost everything).
                    model.save_pretrained(ADAPTER_DIR / "last")
                    (ADAPTER_DIR / "last" / "step.txt").write_text(str(step + args.skip_steps))
        log.append({"epoch": epoch, **evaluate(), "seconds": round(time.time() - started)})
        print(log[-1], flush=True)
        model.save_pretrained(ADAPTER_DIR)
        model.save_pretrained(ADAPTER_DIR / f"epoch{epoch}")
    tokenizer.save_pretrained(ADAPTER_DIR)
    (ADAPTER_DIR / "training_log.json").write_text(json.dumps({
        "base_model": BASE_ID, "args": vars(args), "train_examples": len(train_data),
        "val_examples": len(val_data), "log": log,
        "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2)}, indent=2), encoding="utf-8")


def merge(adapter=None):
    """Fold the adapter (default: the final one; or e.g. an epochN folder) into fp16 base weights."""
    path = base_model_path()
    model = AutoModelForCausalLM.from_pretrained(path, torch_dtype=torch.float16, device_map={"": "cpu"}, use_kernels=False)
    model = PeftModel.from_pretrained(model, adapter or ADAPTER_DIR).merge_and_unload()
    model.save_pretrained(MERGED_DIR, safe_serialization=True)
    AutoTokenizer.from_pretrained(path).save_pretrained(MERGED_DIR)
    print(f"Merged model written to {MERGED_DIR}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--accum", type=int, default=8)
    parser.add_argument("--max-len", type=int, default=2048)
    parser.add_argument("--limit", type=int, default=None, help="Use only the first N rows (smoke test)")
    parser.add_argument("--merge", action="store_true")
    parser.add_argument("--adapter", default="", help="With --merge: adapter folder to merge (default: the run's final adapter)")
    parser.add_argument("--data", default=str(DATA_DIR), help="Folder with train/validation.jsonl")
    parser.add_argument("--run", default="", help="Run name, e.g. iter5 or iter5-ep2: adapter_<run> and merged_<run> folders")
    parser.add_argument("--save-every", type=int, default=5, help="Save a resumable checkpoint every N steps")
    parser.add_argument("--resume", default="", help="Adapter checkpoint folder to continue from")
    parser.add_argument("--skip-steps", type=int, default=0, help="Optimizer steps already done by --resume")
    args = parser.parse_args()
    configure(args.data, args.run)
    merge(args.adapter or None) if args.merge else train(args)


if __name__ == "__main__":
    main()
