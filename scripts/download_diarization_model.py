"""Explicitly download the local speaker-diarization models.

Default (no account needed): sherpa-onnx's ONNX export of pyannote
segmentation-3.0 (MIT) plus an English speaker-embedding model. Every file is
checked against a pinned SHA-256 before it is installed into
data/models/diarization, which the worker uses automatically after a restart.

    .\\.venv\\Scripts\\python.exe scripts\\download_diarization_model.py
    .\\.venv\\Scripts\\python.exe scripts\\download_diarization_model.py --embedding titanet-small-en --replace

The original PyTorch pipeline is available with --backend pyannote. Its weights
are gated: accept the model terms on Hugging Face, then set HF_TOKEN in this
PowerShell session (it is never written to project files).
"""
import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.config import DATA_DIR, DEFAULT_DIARIZATION_DIR, prepare_data  # noqa: E402

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
SEGMENTATION = {
    "url": f"{RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
    "sha256": "24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488",
    "member": "sherpa-onnx-pyannote-segmentation-3-0/model.onnx",
    "licence": "MIT (pyannote segmentation-3.0, CNRS)",
}
EMBEDDINGS = {
    "campplus-en": {
        "url": f"{RELEASES}/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx",
        "sha256": "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5",
        "description": "3D-Speaker CAM++ trained on VoxCeleb (English)",
        "licence": "Apache-2.0 (3D-Speaker); trained on VoxCeleb",
    },
    "wespeaker-en": {
        "url": f"{RELEASES}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
        "sha256": "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
        "description": "WeSpeaker ResNet34-LM trained on VoxCeleb (English)",
        "licence": "WeSpeaker pretrained model; trained on VoxCeleb (CC BY 4.0 data)",
    },
    "titanet-small-en": {
        "url": f"{RELEASES}/speaker-recongition-models/nemo_en_titanet_small.onnx",
        "sha256": "ad4a1802485d8b34c722d2a9d04249662f2ece5d28a7a039063ca22f515a789e",
        "description": "NVIDIA NeMo TitaNet-small (English)",
        "licence": "CC BY 4.0 (NVIDIA NeMo)",
    },
}
PYANNOTE_REPOSITORIES = (
    "pyannote/speaker-diarization-3.1",
    "pyannote/segmentation-3.0",
)


def fetch(url, sha256):
    print(f"Downloading {url}", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "DecisionTrail-model-setup"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        raise SystemExit(f"Checksum mismatch for {url}: expected {sha256}, got {digest}. Nothing was installed.")
    return data


def install_sherpa(output, embedding_name, replace):
    if output.exists() and not replace:
        raise SystemExit(f"{output} already exists. Pass --replace to download the models again.")
    embedding = EMBEDDINGS[embedding_name]
    staging = output.with_name(output.name + ".download")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        archive = fetch(SEGMENTATION["url"], SEGMENTATION["sha256"])
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:bz2") as bundle:
            member = bundle.getmember(SEGMENTATION["member"])
            (staging / "segmentation.onnx").write_bytes(bundle.extractfile(member).read())
            licence = next((item for item in bundle.getmembers() if item.name.endswith("/LICENSE")), None)
            if licence is not None:
                (staging / "SEGMENTATION_LICENSE.txt").write_bytes(bundle.extractfile(licence).read())
        (staging / "embedding.onnx").write_bytes(fetch(embedding["url"], embedding["sha256"]))
        info = {
            "backend": "sherpa-onnx",
            "downloaded_at": datetime.now(timezone.utc).isoformat(),
            "segmentation": {key: SEGMENTATION[key] for key in ("url", "sha256", "licence")},
            "embedding": {"name": embedding_name, **embedding},
        }
        (staging / "MODEL_INFO.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            shutil.rmtree(output)
        staging.rename(output)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(f"Speaker diarization models installed in {output}.")
    if output.resolve() != DEFAULT_DIARIZATION_DIR.resolve():
        print(f"Set DIARIZATION_MODEL_DIR={output} before starting the worker.")
    print("Restart DecisionTrail (start.ps1) so the worker loads them. Inference runs offline on the CPU.")


def install_pyannote(output):
    token = os.environ.get("HF_TOKEN")
    if not token:
        raise SystemExit(
            "Set HF_TOKEN in this PowerShell session after accepting the pyannote model terms. "
            "The token is read from the environment and is never written to project files."
        )
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    cache_dir = output.parent / "hf-cache"
    os.environ["HF_HUB_CACHE"] = str(cache_dir)
    from huggingface_hub import snapshot_download

    for repository in PYANNOTE_REPOSITORIES:
        print(f"Downloading model files for {repository}", flush=True)
        if repository == PYANNOTE_REPOSITORIES[0]:
            snapshot_download(repository, token=token, local_dir=output)
        else:
            snapshot_download(repository, token=token, cache_dir=cache_dir)
    print(f"pyannote weights cached in {output}. Set DIARIZATION_MODEL_DIR={output} before starting the worker; "
          "this back end also needs pyannote.audio 3.x and PyTorch installed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backend", choices=("sherpa-onnx", "pyannote"), default="sherpa-onnx")
    parser.add_argument("--embedding", choices=sorted(EMBEDDINGS), default="campplus-en",
                        help="speaker-embedding model for the sherpa-onnx back end")
    parser.add_argument("--output", type=Path, help="install folder (default: data/models/diarization)")
    parser.add_argument("--replace", action="store_true", help="replace an existing install")
    args = parser.parse_args()
    prepare_data()
    if args.backend == "pyannote":
        install_pyannote(args.output or DATA_DIR / "models" / "pyannote-speaker-diarization-3.1")
    else:
        install_sherpa(args.output or DEFAULT_DIARIZATION_DIR, args.embedding, args.replace)


if __name__ == "__main__":
    main()
