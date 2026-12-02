"""To'liq sura audiosi (mp3quran.net, Hafs — Murattal).

everyayah.com faqat alohida oyatlarni beradi; to'liq sura mp3quran.net CDN'idan olinadi (quranicaudio.com
O'zbekistondan ochilmaydi). Telegram cheklovlari: havola orqali ≤ 20 MB (Telegram o'zi yuklaydi), bot yuklashi
≤ 50 MB. Katta suralar (masalan Baqara — 120–190 MB) xotirada mono, mos bitreytga qayta kodlanadi.
Natija Telegram file_id sifatida keshlanadi — har sura+qori bir marta tayyorlanadi.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx

from bot.services.audio import AudioUnavailable, _ffmpeg

log = logging.getLogger(__name__)

# everyayah papkasi → mp3quran "Rewayat Hafs A'n Assem - Murattal" (api/v3/reciters, 2026-12-02 da tekshirilgan)
MP3QURAN: dict[str, str] = {
    "Alafasy_128kbps": "https://cdn.mp3quran.net/audio/mishary-alafasy/r1/",
    "Husary_128kbps": "https://cdn.mp3quran.net/audio/mahmoud-husary/r1/",
    "Minshawy_Murattal_128kbps": "https://cdn.mp3quran.net/audio/muhammad-minshawi/r1/",
    "Abdul_Basit_Murattal_192kbps": "https://cdn.mp3quran.net/audio/abdulbasit-abdulsamad/r3/",
}
URL_LIMIT = 20 * 1024 * 1024  # Telegram havola orqali yuklaydigan chegara
UPLOAD_LIMIT = 48 * 1024 * 1024  # bot yuklashi (50 MB) — zaxira bilan
MIN_KBPS, MAX_KBPS = 24, 64

_lock = asyncio.Semaphore(1)  # qayta kodlash og'ir — bir vaqtda bitta


def url(reciter: str, surah: int) -> str:
    base = MP3QURAN.get(reciter)
    if base is None:
        raise AudioUnavailable(f"no full-surah source for {reciter}")
    return f"{base}{surah:03d}.mp3"


def target_kbps(duration_sec: float, limit: int = UPLOAD_LIMIT) -> int:
    """Fayl limitga sig'adigan bitreyt (kbit/s), [24, 64] oralig'ida."""
    if duration_sec <= 0:
        return MAX_KBPS
    kbps = int(limit * 8 / duration_sec / 1000 * 0.97)  # konteyner sarfi uchun 3% zaxira
    return max(MIN_KBPS, min(MAX_KBPS, kbps))


async def size_of(client: httpx.AsyncClient, link: str) -> int:
    try:
        r = await client.head(link, follow_redirects=True)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise AudioUnavailable(str(e)) from e
    return int(r.headers.get("content-length") or 0)


async def _duration(data: bytes) -> float:
    out = await _ffmpeg_probe(data[: 2 * 1024 * 1024])
    bitrate = float(out.get("format", {}).get("bit_rate") or 0)
    return len(data) * 8 / bitrate if bitrate else 0.0


async def _ffmpeg_probe(data: bytes) -> dict:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "format=bit_rate", "-of", "json", "-i", "pipe:0",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, _ = await proc.communicate(data)
    try:
        return json.loads(out or b"{}")
    except ValueError:
        return {}


async def prepare(client: httpx.AsyncClient, reciter: str, surah: int) -> str | bytes:
    """→ havola (Telegram o'zi yuklaydi) yoki ≤ 48 MB mp3 baytlar (xotirada qayta kodlangan)."""
    link = url(reciter, surah)
    size = await size_of(client, link)
    if 0 < size <= URL_LIMIT:
        return link
    async with _lock:
        try:
            r = await client.get(link, follow_redirects=True, timeout=httpx.Timeout(300.0))
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise AudioUnavailable(str(e)) from e
        data = r.content
        if len(data) <= UPLOAD_LIMIT:
            return data
        kbps = target_kbps(await _duration(data))
        log.info("re-encoding %s %03d: %d MB -> %d kbps mono", reciter, surah, len(data) // 2**20, kbps)
        out = await _ffmpeg(
            ["-i", "pipe:0", "-vn", "-ac", "1", "-ar", "22050", "-codec:a", "libmp3lame", "-b:a", f"{kbps}k",
             "-f", "mp3", "pipe:1"],
            data,
        )  # fmt: skip
        del data
        if len(out) > UPLOAD_LIMIT:
            raise AudioUnavailable(f"surah {surah} still too large: {len(out)} bytes")
        return out
