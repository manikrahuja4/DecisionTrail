"""One-time model download: python -m scripts.download_model."""
import os
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
from backend.app.config import DATA_DIR, MODEL, prepare_data

def main():
    from faster_whisper.utils import download_model
    prepare_data()
    print(f"Downloading {MODEL} into {DATA_DIR / 'models'}", flush=True)
    path = download_model(MODEL, cache_dir=str(DATA_DIR / "models"))
    print(f"Model ready: {path}\nTranscription can now run without internet.")

if __name__ == "__main__":
    main()
