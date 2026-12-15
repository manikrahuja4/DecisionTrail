"""Local audio decoding and speech inference. No hosted transcription API."""
import ctypes
import os
import wave
from pathlib import Path

from .config import COMPUTE_TYPE, DEVICE, MAX_AUDIO_SECONDS


class AudioError(Exception):
    pass


def register_cuda_libraries():
    """Make NVIDIA's pip-installed CUDA 12 / cuDNN 9 DLLs loadable on Windows.

    setup.ps1 installs nvidia-cuda-runtime-cu12, nvidia-cublas-cu12 and
    nvidia-cudnn-cu12 into the virtual environment. Their DLLs live in
    site-packages/nvidia/<package>/bin, which Windows does not search by
    default. A system-wide CUDA 12 installation on PATH keeps working too.
    """
    if os.name != "nt":
        return
    try:
        import nvidia
    except ImportError:
        return
    for root in getattr(nvidia, "__path__", []):
        for folder in sorted(Path(root).glob("*/bin")):
            if folder.is_dir():
                os.add_dll_directory(str(folder))
                if str(folder) not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def validate_gpu_runtime(device, compute_type):
    if device != "cuda":
        return

    register_cuda_libraries()
    import ctranslate2

    if ctranslate2.get_cuda_device_count() < 1:
        raise RuntimeError("CUDA transcription is configured, but no CUDA-enabled NVIDIA GPU was found.")
    if compute_type not in ctranslate2.get_supported_compute_types("cuda"):
        raise RuntimeError(f"The configured GPU compute type {compute_type!r} is not supported by CTranslate2.")

    if os.name == "nt":
        libraries = ("cudart64_12.dll", "cublas64_12.dll", "cudnn64_9.dll")
        loader = ctypes.WinDLL
    else:
        libraries = ("libcudart.so.12", "libcublas.so.12")
        loader = ctypes.CDLL
    missing = []
    for library in libraries:
        try:
            loader(library)
        except OSError:
            missing.append(library)
    if missing:
        names = ", ".join(missing)
        raise RuntimeError(
            f"CUDA transcription needs the CUDA 12 / cuDNN 9 runtime libraries ({names}). "
            "Run .\\setup.ps1 (it installs them into .venv) or install CUDA 12.x and cuDNN 9; "
            "CPU fallback is disabled."
        )


def normalize_audio(source: Path, target: Path):
    import av

    samples = 0
    try:
        with av.open(str(source)) as container, wave.open(str(target), "wb") as output:
            if not container.streams.audio:
                raise AudioError("This file has no audio track. Upload a recording with sound.")
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)

            def write_frames(frames):
                nonlocal samples
                for frame in frames:
                    samples += frame.samples
                    if samples > MAX_AUDIO_SECONDS * 16000:
                        raise AudioError("Recordings must be no longer than 60 minutes. Split this meeting into shorter files.")
                    output.writeframes(frame.to_ndarray().tobytes())

            for frame in container.decode(audio=0):
                write_frames(resampler.resample(frame))
            write_frames(resampler.resample(None))
        if samples == 0:
            raise AudioError("This recording is empty. Choose a file containing speech.")
        return samples / 16000
    except AudioError:
        target.unlink(missing_ok=True)
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise AudioError("The audio could not be decoded. Try exporting it as WAV or MP3 and upload it again.") from exc


class WhisperEngine:
    def __init__(self, cache_dir, device=DEVICE, compute_type=COMPUTE_TYPE, diarization_model_dir="",
                 diarization_threshold=0.5):
        self.cache_dir = cache_dir
        self.device = device
        self.compute_type = compute_type
        self.diarization_model_dir = diarization_model_dir
        self.diarization_threshold = diarization_threshold
        self.models = {}
        self.diarizer = None

    @property
    def diarization_enabled(self):
        return bool(self.diarization_model_dir)

    @property
    def diarization_backend(self):
        return self.diarizer.backend if self.diarizer else None

    def diarize(self, path, segments, num_speakers=None, progress=None):
        """Attach anonymous local speaker labels. Raises DiarizationError on failure."""
        if not self.diarization_model_dir:
            return segments
        from .diarization import DiarizationEngine
        if self.diarizer is None:
            # pyannote runs on PyTorch's device names; sherpa-onnx always uses the CPU.
            self.diarizer = DiarizationEngine(self.diarization_model_dir, self.device, self.diarization_threshold)
        return self.diarizer.attach(path, segments, num_speakers, progress)

    def transcribe(self, path, model_name, progress):
        import numpy as np
        from faster_whisper import WhisperModel
        if model_name not in self.models:
            progress(0, "Loading local speech model")
            # Download explicitly through scripts/download_model.py before running.
            # Inference never tries to fetch weights or send audio over the network.
            self.models.clear()
            self.models[model_name] = WhisperModel(
                model_name, device=self.device, compute_type=self.compute_type,
                download_root=str(self.cache_dir), local_files_only=True,
                cpu_threads=4,
            )
        progress(0, "Listening for speech")
        # Already normalized to mono 16 kHz PCM by our bounded decoder. Pass the
        # waveform directly to avoid decoding twice and PyAV-version coupling
        # inside faster-whisper's separate decoder.
        with wave.open(str(path), "rb") as recording:
            audio = np.frombuffer(recording.readframes(recording.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        segments, info = self.models[model_name].transcribe(
            audio, language="en", beam_size=5, vad_filter=True,
            condition_on_previous_text=False,
        )
        result = []
        for segment in segments:
            text = segment.text.strip()
            if text:
                result.append({"id": len(result), "start": round(segment.start, 3),
                               "end": round(segment.end, 3), "text": text})
            progress(min(99, segment.end / max(info.duration, 0.01) * 100), "Transcribing audio")
        return result
