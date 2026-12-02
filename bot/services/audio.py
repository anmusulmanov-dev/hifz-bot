"""Qori audiosi: everyayah.com'dan yuklash, ffmpeg bilan takror/birlashtirish (hammasi xotirada, diskka yozilmaydi)."""

from __future__ import annotations

import asyncio
import logging

import httpx

from bot.config import EVERYAYAH_URL

log = logging.getLogger(__name__)

RATE = 44100
PAUSE_SEC = 1.0
_client: httpx.AsyncClient | None = None


class AudioUnavailable(RuntimeError):
    pass


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0), follow_redirects=True, headers={"User-Agent": "hifz-bot"}
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def url(reciter: str, surah: int, ayah: int) -> str:
    return EVERYAYAH_URL.format(reciter=reciter, surah=surah, ayah=ayah)


async def fetch_mp3(reciter: str, surah: int, ayah: int) -> bytes:
    try:
        r = await client().get(url(reciter, surah, ayah))
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise AudioUnavailable(str(e)) from e
    return r.content


async def _ffmpeg(args: list[str], data: bytes) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(data)
    if proc.returncode != 0:
        raise AudioUnavailable(err.decode(errors="ignore")[:300])
    return out


async def to_pcm(mp3: bytes) -> bytes:
    return await _ffmpeg(["-i", "pipe:0", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"], mp3)


async def to_mp3(pcm: bytes) -> bytes:
    return await _ffmpeg(
        [
            "-f",
            "s16le",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-codec:a",
            "libmp3lame",
            "-b:a",
            "64k",
            "-f",
            "mp3",
            "pipe:1",
        ],
        pcm,
    )


def join_pcm(chunks: list[bytes], pause_sec: float = PAUSE_SEC) -> bytes:
    """Bo'laklar orasiga jimlik qo'yib birlashtirish (s16le mono)."""
    silence = b"\x00\x00" * int(RATE * pause_sec)
    return silence.join(chunks)


async def repeated(reciter: str, surah: int, ayah: int, n: int) -> bytes:
    """Bir oyat ×N, orasida 1 s pauza."""
    pcm = await to_pcm(await fetch_mp3(reciter, surah, ayah))
    return await to_mp3(join_pcm([pcm] * max(1, n)))


async def joined(reciter: str, keys: list[tuple[int, int]]) -> bytes:
    """Bir necha oyat ketma-ket (bog'lab yodlash)."""
    mp3s = await asyncio.gather(*(fetch_mp3(reciter, s, a) for s, a in keys))
    pcms = [await to_pcm(m) for m in mp3s]
    return await to_mp3(join_pcm(pcms))
