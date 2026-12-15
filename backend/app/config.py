import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("DECISIONTRAIL_DATA_DIR", ROOT / "data")).resolve()
MODEL = os.environ.get("WHISPER_MODEL", "base.en")
DEVICE = os.environ.get("WHISPER_DEVICE", "cuda")
COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "float16")
OLLAMA_BASE_URL = os.environ.get("DECISIONTRAIL_OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("DECISIONTRAIL_OLLAMA_MODEL", "qwen2.5:1.5b")
OLLAMA_TIMEOUT = float(os.environ.get("DECISIONTRAIL_OLLAMA_TIMEOUT", "180"))
# Local speaker diarization runs only when its model files were downloaded
# explicitly (scripts/download_diarization_model.py writes the default folder)
# or DIARIZATION_MODEL_DIR names another local folder. Set it to "off" to disable.
DEFAULT_DIARIZATION_DIR = DATA_DIR / "models" / "diarization"
DIARIZATION_MODEL_DIR = os.environ.get("DIARIZATION_MODEL_DIR", "")
if DIARIZATION_MODEL_DIR.lower() == "off":
    DIARIZATION_MODEL_DIR = ""
elif not DIARIZATION_MODEL_DIR and DEFAULT_DIARIZATION_DIR.is_dir():
    DIARIZATION_MODEL_DIR = str(DEFAULT_DIARIZATION_DIR)
# Step 1 of two-step extraction: the local decision-line detector (scripts/train_line_classifier.py
# exports it). Used when the folder holds model.onnx; DECISIONTRAIL_DETECTOR_DIR=off disables it.
DETECTOR_DIR = os.environ.get("DECISIONTRAIL_DETECTOR_DIR", "")
if DETECTOR_DIR.lower() == "off":
    DETECTOR_DIR = ""
elif not DETECTOR_DIR:
    DETECTOR_DIR = str(DATA_DIR / "models" / "decision-detector")
DIARIZATION_THRESHOLD = float(os.environ.get("DIARIZATION_THRESHOLD", "0.5"))
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # SRS REQ-10
MAX_TRANSCRIPT_BYTES = 10 * 1024 * 1024
MAX_AUDIO_SECONDS = 3600
EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm", ".aac", ".mp4"}


def prepare_data():
    for name in ("uploads", "audio", "models"):
        (DATA_DIR / name).mkdir(parents=True, exist_ok=True)
