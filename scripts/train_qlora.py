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


# Each job has one token that decides the answer: ' []' or ' [{"' after '{"decisions":' or '{"tasks":'
# (anything to extract?), and 'true' or 'false' after '{"settled":'. Data from scripts/build_focused_data.py
# names its job; older extraction data has no "job" field and is the "extract" job.
JOB_ANSWERS = {"extract": ('{"decisions": []}', '{"decisions": [{"text": "x"}]}'),
               "tasks": ('{"tasks": []}', '{"tasks": [{"evidence_segment_id": 1}]}'),
               "decisions": ('{"settled": false}', '{"settled": true}')}


def job_of(row):
    return row.get("job", "extract")


def is_positive(row):
    """True when the target answer contains a decision or task, or says the choice was settled."""
    return bool(next(iter(json.loads(row["completion"]).values())))


def branch_indexes(tokenizer):
    """Position of the first answer token that differs between an empty/false and a filled/true answer."""
    result = {}
    for job, answers in JOB_ANSWERS.items():
        no, yes = (tokenizer(text, add_special_tokens=False)["input_ids"] for text in answers)
        result[job] = next(i for i, (a, b) in enumerate(zip(no, yes)) if a != b)
    return result


def answer_loss(model, ids, labels, branch, branch_weight=1.0):
    """Summed cross-entropy over answer tokens, plus whether the branch token is right.

    ``branch`` is the branch token's position in the answer; ``branch_weight`` multiplies its loss.

    Logits are computed only for answer positions (``logits_to_keep``): a
    151k-vocabulary logit tensor for every prompt token does not fit next to
    the model on a 4 GB GPU. The loss is a token *sum*: dividing by each
    answer's own length would give the ' []' token of a 6-token empty answer
    25x the weight of the ' [{"' token of a 150-token answer, which teaches
    the model to always answer "no decisions" (observed in the first run).
    """
    answer = int((labels != -100).sum())
    device = next(model.parameters()).device
    with torch.autocast("cuda", dtype=torch.float16, enabled=device.type == "cuda"):
        logits = model(input_ids=ids[None].to(device), logits_to_keep=answer + 1).logits[0, :-1].float()
    targets = ids[-answer:].to(device)
    losses = torch.nn.functional.cross_entropy(logits, targets, reduction="none")
    loss = losses.sum() + (branch_weight - 1) * losses[branch]
    branch_ok = bool(logits[branch].argmax() == targets[branch])
    return loss, answer, branch_ok


def load_rows(split, limit=None):
    rows = [json.loads(line) for line in (DATA_DIR / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()]
    return rows[:limit] if limit else rows


def validation_sample(rows):
    """Per job: every example with a positive answer plus an equal number without."""
    sample, rng = [], random.Random(1)
    for job in sorted({job_of(r) for r in rows}):
        positives = [r for r in rows if job_of(r) == job and is_positive(r)]
        negatives = [r for r in rows if job_of(r) == job and not is_positive(r)]
        sample += positives + rng.sample(negatives, min(len(negatives), len(positives)))
    return sample


def encode_all(tokenizer, rows, max_len):
    """Encode rows, refusing any whose answer would be cut off: the model would learn broken JSON."""
    encoded = [encode(tokenizer, row, 10**6) for row in rows]
    too_long = sum(len(ids) > max_len for ids, _ in encoded)
    if too_long:
        raise SystemExit(f"{too_long} examples are longer than --max-len {max_len} tokens.")
    return encoded


def evaluate(model, data, rows, branches):
    """Token-level validation loss, and branch accuracy per job with / without a positive answer."""
    model.eval()
    total = tokens = 0
    branch = {}
    with torch.no_grad():
        for (ids, labels), row in zip(data, rows):
            loss, count, ok = answer_loss(model, ids, labels, branches[job_of(row)])
            total += loss.item()
            tokens += count
            cell = branch.setdefault(job_of(row), {True: [0, 0], False: [0, 0]})[is_positive(row)]
            cell[0] += ok
            cell[1] += 1
    model.train()
    result = {"val_loss": round(total / max(tokens, 1), 4)}
    for job, cells in branch.items():
        result[job] = {"right_when_yes": round(cells[True][0] / max(cells[True][1], 1), 3),
                       "right_when_no": round(cells[False][0] / max(cells[False][1], 1), 3)}
    return result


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
    val_rows = validation_sample(val_rows)
    train_data = encode_all(tokenizer, train_rows, args.max_len)
    val_data = encode_all(tokenizer, val_rows, args.max_len)
    branches = branch_indexes(tokenizer)

    mean_tokens = sum(int((labels != -100).sum()) for _, labels in train_data) / len(train_data)
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr)
    steps = math.ceil(len(train_data) * args.epochs / args.accum)
    scheduler = get_cosine_schedule_with_warmup(optimizer, max(1, steps // 10), steps)
    scaler = torch.amp.GradScaler("cuda")
    log = []

    rng = random.Random(7)
    model.train()
    step, started = 0, time.time()
    ADAPTER_DIR.mkdir(parents=True, exist_ok=True)
    for _ in range(args.skip_steps):
        scheduler.step()
    print(f"train={len(train_data)} val={len(val_data)} optimizer steps={steps}", flush=True)
    log.append({"epoch": 0, **evaluate(model, val_data, val_rows, branches)})
    print(log[-1], flush=True)
    for epoch in range(1, args.epochs + 1):
        order = list(range(len(train_data)))
        rng.shuffle(order)
        running, recent = 0.0, []
        for index, item in enumerate(order, 1):
            if (epoch - 1) * math.ceil(len(order) / args.accum) + math.ceil(index / args.accum) <= args.skip_steps:
                continue  # already trained before the checkpoint we resumed from
            ids, labels = train_data[item]
            loss_sum, count, _ = answer_loss(model, ids, labels, branches[job_of(train_rows[item])], args.branch_weight)
            # Every answer token (but the branch token, see --branch-weight) has the same weight.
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
        log.append({"epoch": epoch, **evaluate(model, val_data, val_rows, branches), "seconds": round(time.time() - started)})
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
    parser.add_argument("--branch-weight", type=float, default=1.0,
                        help="Weight of the one token that decides yes/no or empty/filled (1 = like any other token)")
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
