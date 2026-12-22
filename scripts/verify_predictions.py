"""Apply the extraction verification pass to saved predictions, then score them.

Usage: python scripts/verify_predictions.py --source qwen2.5_3b_p2_c20 --verify-model qwen2.5:3b --tag verify2
Reads outputs/extraction/<source>/predictions_chunk20.jsonl and writes outputs/extraction/<source>_<tag>/.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from backend.app.extraction import verify_decision  # noqa: E402
import run_extraction_baseline as baseline  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--verify-model", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--chunk", type=int, default=20)
    parser.add_argument("--ami-only", action="store_true", help="Skip predictions on the scripted mock meetings")
    args = parser.parse_args()
    meetings = {**baseline.load_ami(), **({} if args.ami_only else baseline.load_mock())}
    source = ROOT / "outputs" / "extraction" / args.source / f"predictions_chunk{args.chunk}.jsonl"
    out_dir = ROOT / "outputs" / "extraction" / f"{args.source}_{args.tag}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"predictions_chunk{args.chunk}.jsonl"
    done = {(r["meeting_id"], r["chunk"]) for r in map(json.loads, out_path.open(encoding="utf-8"))} \
        if out_path.exists() else set()
    with out_path.open("a", encoding="utf-8") as out:
        for line in source.open(encoding="utf-8"):
            record = json.loads(line)
            if record["meeting_id"] not in meetings or (record["meeting_id"], record["chunk"]) in done:
                continue
            parts = list(baseline.chunks(meetings[record["meeting_id"]]["segments"], args.chunk))
            segments = parts[record["chunk"]]
            started = time.perf_counter()
            kept = [item for item in record["decisions"]
                    if verify_decision(item, segments, "http://127.0.0.1:11434", args.verify_model, 300, 4096)]
            record.update(decisions=kept, verify_seconds=round(time.perf_counter() - started, 2))
            out.write(json.dumps(record) + "\n")
            out.flush()
            print(f"{record['meeting_id']} chunk {record['chunk']}: kept {len(kept)}", flush=True)
    wanted = {r["meeting_id"] for r in map(json.loads, source.open(encoding="utf-8"))}
    report = baseline.score({k: v for k, v in meetings.items() if k in wanted}, out_path)
    (out_dir / f"scores_chunk{args.chunk}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in report if "/" in k}, indent=1))


if __name__ == "__main__":
    main()
