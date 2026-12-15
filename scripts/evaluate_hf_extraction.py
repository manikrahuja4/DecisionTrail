"""Compare base and QLoRA-fine-tuned Qwen2.5-1.5B on held-out meetings (Gantt rows 11–12).

Both models run through the same path so the comparison is fair: transformers,
4-bit NF4 weights on the local GPU, greedy decoding, the app's own prompt, and
the same checks the app applies to Ollama output (schema validation and
segment IDs that exist in the chunk). Output that fails a check counts as a
failed chunk with no predictions. Scoring reuses run_extraction_baseline.score.

Run in the training environment:
  .venv-train\\Scripts\\python scripts/evaluate_hf_extraction.py --model base
  .venv-train\\Scripts\\python scripts/evaluate_hf_extraction.py --model iter3-ep3
"""
import argparse
import json
import sys
import time
from pathlib import Path

import torch
from pydantic import ValidationError
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.app.extraction import ExtractionResult, _prompt  # noqa: E402
from run_extraction_baseline import chunks, load_ami, load_mock, score  # noqa: E402

MODELS = {
    "base": ROOT / "work" / "models" / "Qwen2.5-1.5B-Instruct",
    "iter1": ROOT / "work" / "finetune" / "iter1" / "merged_iter1",
    "iter3-ep2": ROOT / "work" / "finetune" / "iter3" / "merged_iter3-ep2",
    "iter3-ep3": ROOT / "work" / "finetune" / "iter3" / "merged_iter3-ep3",
    "iter4-ep2": ROOT / "work" / "finetune" / "iter4" / "merged_iter4-ep2",
}


def check(text, part):
    """Apply the app's acceptance rules; return (decisions, error)."""
    try:
        result = ExtractionResult.model_validate_json(text)
    except (ValidationError, ValueError):
        return [], "The model response did not match the extraction schema."
    ids = {item["id"] for item in part}
    for decision in result.decisions:
        cited = set(decision.evidence_segment_ids) | {t.evidence_segment_id for t in decision.tasks} \
            | {d.evidence_segment_id for d in decision.dependencies}
        if not cited <= ids:
            return [], "The model cited transcript segments that do not exist."
    return [item.model_dump(mode="json") for item in result.decisions], None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", choices=sorted(MODELS), required=True)
    parser.add_argument("--chunk", type=int, default=20)
    parser.add_argument("--max-new-tokens", type=int, default=768)
    parser.add_argument("--meetings", default="", help="Comma-separated meeting IDs to run first or only")
    args = parser.parse_args()

    meetings = {k: v for k, v in {**load_ami(), **load_mock()}.items() if v["split"] != "train"}
    if args.meetings:
        wanted = args.meetings.split(",")
        meetings = {k: meetings[k] for k in wanted if k in meetings}
    path = MODELS[args.model]
    tokenizer = AutoTokenizer.from_pretrained(path)
    model = AutoModelForCausalLM.from_pretrained(
        path, device_map={"": 0}, torch_dtype=torch.float16, use_kernels=False,
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.float16,
                                               bnb_4bit_use_double_quant=True))
    model.eval()

    out_dir = ROOT / "outputs" / "extraction" / f"hf_{args.model}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"predictions_chunk{args.chunk}.jsonl"
    done = set()
    if out_path.exists():
        done = {(r["meeting_id"], r["chunk"]) for r in map(json.loads, out_path.read_text(encoding="utf-8").splitlines())}
    with out_path.open("a", encoding="utf-8") as out:
        for meeting_id, meeting in meetings.items():
            for index, part in enumerate(chunks(meeting["segments"], args.chunk)):
                if (meeting_id, index) in done:
                    continue
                text = tokenizer.apply_chat_template(
                    [{"role": "user", "content": _prompt(part, meeting.get("date"))}],
                    add_generation_prompt=True, tokenize=False)
                inputs = tokenizer(text, return_tensors="pt", add_special_tokens=False).to(0)
                started = time.perf_counter()
                with torch.no_grad():
                    generated = model.generate(**inputs, max_new_tokens=args.max_new_tokens, do_sample=False,
                                               pad_token_id=tokenizer.eos_token_id)
                answer = tokenizer.decode(generated[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)
                decisions, error = check(answer.strip().removeprefix("```json").removesuffix("```").strip(), part)
                seconds = round(time.perf_counter() - started, 2)
                out.write(json.dumps({"meeting_id": meeting_id, "chunk": index, "segments": len(part),
                                      "seconds": seconds, "error": error, "decisions": decisions,
                                      "raw": answer[:4000]}) + "\n")
                out.flush()
                print(f"{meeting_id} chunk {index}: {len(decisions)} decisions, {seconds}s"
                      + (f" ERROR {error}" if error else ""), flush=True)
    report = score(meetings, out_path)
    (out_dir / f"scores_chunk{args.chunk}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
