"""Audio dekodlash: istalgan format → 16 kHz mono float32. Hammasi xotirada, diskka yozilmaydi."""

from __future__ import annotations

import subprocess

import numpy as np

SAMPLE_RATE = 16000


class AudioError(ValueError):
    """Audio o'qib bo'lmadi yoki yaroqsiz."""


def decode(data: bytes, timeout: float = 30.0) -> np.ndarray:
    """ffmpeg orqali stdin → stdout (s16le). Vaqtinchalik fayl yaratilmaydi."""
    if not data:
        raise AudioError("empty")
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise AudioError("timeout") from e
    if proc.returncode != 0 or not proc.stdout:
        raise AudioError("decode_failed")
    return np.frombuffer(proc.stdout, "<i2").astype(np.float32) / 32768.0


def is_silent(audio: np.ndarray, min_sec: float = 0.5, min_rms: float = 1e-3) -> bool:
    return len(audio) < min_sec * SAMPLE_RATE or float(np.sqrt(np.mean(audio**2))) < min_rms
