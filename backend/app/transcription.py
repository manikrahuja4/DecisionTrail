"""Local audio decoding and speech inference. No hosted transcription API."""
import wave
from pathlib import Path

from .config import MAX_AUDIO_SECONDS


class AudioError(Exception):
    pass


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
    def __init__(self, cache_dir, device="cpu", compute_type="int8"):
        self.cache_dir = cache_dir
        self.device = device
        self.compute_type = compute_type
        self.models = {}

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
