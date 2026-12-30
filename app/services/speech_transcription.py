"""Local speech-to-text with faster-whisper (OpenAI Whisper weights)."""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

from app.core.config import settings

logger = logging.getLogger("nilo.transcription")

_model = None
_model_lock = threading.Lock()
_warmup_done = False
_infer_semaphore = threading.Semaphore(max(1, settings.WHISPER_MAX_CONCURRENT))


class TranscriptionError(RuntimeError):
    """Audio could not be transcribed."""


def _extension_from_name(name: str | None, *, default: str = ".webm") -> str:
    if not name:
        return default
    ext = Path(name).suffix.lower()
    return ext if ext else default


def _prepare_wav_path(audio_bytes: bytes, source_ext: str) -> tuple[str, list[str]]:
    """Write bytes to disk and convert to 16 kHz mono WAV for Whisper."""
    source_ext = source_ext if source_ext.startswith(".") else f".{source_ext}"
    temp_paths: list[str] = []
    with tempfile.NamedTemporaryFile(suffix=source_ext, delete=False) as src:
        src.write(audio_bytes)
        src_path = src.name
    temp_paths.append(src_path)
    wav_path = f"{src_path}.whisper.wav"
    temp_paths.append(wav_path)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                src_path,
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "wav",
                wav_path,
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise TranscriptionError("ffmpeg not installed on server") from exc
    except subprocess.TimeoutExpired as exc:
        raise TranscriptionError("ffmpeg timed out converting audio") from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or b"").decode(errors="replace")[-500:]
        raise TranscriptionError(f"ffmpeg failed: {stderr}") from exc
    return wav_path, temp_paths


def _wav_path_to_float32(wav_path: str) -> np.ndarray:
    """16 kHz mono WAV from ffmpeg → float32 (evita PyAV en faster-whisper 1.2.1)."""
    with wave.open(wav_path, "rb") as wf:
        if wf.getnchannels() != 1:
            raise TranscriptionError("Internal WAV is not mono")
        sample_width = wf.getsampwidth()
        if sample_width != 2:
            raise TranscriptionError("Internal WAV is not 16-bit PCM")
        frames = wf.readframes(wf.getnframes())
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
    return samples / 32768.0


def _cleanup_temp(paths: list[str]) -> None:
    for path in paths:
        try:
            os.unlink(path)
        except OSError:
            pass


def _cpu_threads_arg() -> int:
    n = int(settings.WHISPER_CPU_THREADS or 0)
    return n if n > 0 else 0


def _get_whisper_model():
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        if _model is not None:
            return _model
        if not settings.TRANSCRIPTION_ENABLED:
            raise TranscriptionError("Transcription is disabled")
        from faster_whisper import WhisperModel

        cpu_threads = _cpu_threads_arg()
        logger.info(
            "Loading Whisper model '%s' (device=%s, compute=%s, cpu_threads=%s)",
            settings.WHISPER_MODEL,
            settings.WHISPER_DEVICE,
            settings.WHISPER_COMPUTE_TYPE,
            cpu_threads or "auto",
        )
        try:
            kwargs: dict = {
                "device": settings.WHISPER_DEVICE,
                "compute_type": settings.WHISPER_COMPUTE_TYPE,
            }
            if cpu_threads > 0:
                kwargs["cpu_threads"] = cpu_threads
            _model = WhisperModel(settings.WHISPER_MODEL, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise TranscriptionError(f"Cannot load Whisper model: {exc}") from exc
        return _model


def warmup_whisper_model() -> None:
    """Download (if needed) and load Whisper weights into memory."""
    global _warmup_done
    if _warmup_done:
        return
    if not settings.TRANSCRIPTION_ENABLED:
        _warmup_done = True
        logger.info("Transcription disabled; skipping Whisper warmup")
        return
    if not settings.WHISPER_WARMUP_ON_STARTUP:
        _warmup_done = True
        logger.info("WHISPER_WARMUP_ON_STARTUP=false; lazy load on first request")
        return
    started = time.perf_counter()
    _get_whisper_model()
    _warmup_done = True
    elapsed = time.perf_counter() - started
    logger.info(
        "Whisper model '%s' ready (%.1fs)",
        settings.WHISPER_MODEL,
        elapsed,
    )


def is_transcription_ready() -> bool:
    if not settings.TRANSCRIPTION_ENABLED:
        return True
    if not settings.WHISPER_WARMUP_ON_STARTUP:
        return True
    return _model is not None


def transcribe_audio_bytes(
    audio_bytes: bytes,
    *,
    source_filename: str | None = None,
    language: str | None = None,
) -> tuple[str, str | None]:
    """Return ``(text, detected_language)``."""
    if not audio_bytes:
        raise TranscriptionError("Empty audio payload")
    t0 = time.perf_counter()
    ext = _extension_from_name(source_filename)
    wav_path, temps = _prepare_wav_path(audio_bytes, ext)
    ffmpeg_ms = (time.perf_counter() - t0) * 1000
    try:
        model = _get_whisper_model()
        lang = language or settings.WHISPER_LANGUAGE or None
        if lang == "":
            lang = None
        audio_array = _wav_path_to_float32(wav_path)
        duration_sec = len(audio_array) / 16000.0
        short_clip = duration_sec <= 30.0 or len(audio_bytes) <= 200_000
        beam = settings.WHISPER_BEAM_SIZE
        if short_clip and beam > 1:
            beam = 1
        # Notas de voz clínicas (p. ej. 5–15 s): sin VAD para no recortar la frase.
        # Audios largos: VAD opcional; si no sale texto, se reintenta sin VAD.
        use_vad = duration_sec > 30.0

        def _run(vad_filter: bool) -> tuple[list[str], object]:
            segments, info = model.transcribe(
                audio_array,
                language=lang,
                vad_filter=vad_filter,
                beam_size=max(1, beam),
                condition_on_previous_text=not short_clip,
                without_timestamps=True,
            )
            parts = [seg.text.strip() for seg in segments if seg.text.strip()]
            return parts, info

        t1 = time.perf_counter()
        with _infer_semaphore:
            try:
                parts, info = _run(use_vad)
                text = " ".join(parts).strip()
                if not text and use_vad:
                    parts, info = _run(False)
                    text = " ".join(parts).strip()
            except Exception as exc:  # noqa: BLE001
                raise TranscriptionError(f"Whisper inference failed: {exc}") from exc
        whisper_ms = (time.perf_counter() - t1) * 1000
        detected = getattr(info, "language", None)
        total_ms = (time.perf_counter() - t0) * 1000
        logger.info(
            "Transcribed %.1f KiB (%.1fs) in %.0fms (ffmpeg=%.0fms whisper=%.0fms beam=%s vad=%s) chars=%d",
            len(audio_bytes) / 1024,
            duration_sec,
            total_ms,
            ffmpeg_ms,
            whisper_ms,
            beam,
            use_vad,
            len(text),
        )
        return text, detected
    finally:
        _cleanup_temp(temps)