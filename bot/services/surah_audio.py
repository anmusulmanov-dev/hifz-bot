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

# everyayah papkasi → mp3quran Hafs to'plami (api/v3/reciters). Husariy muallim mp3quran'da yo'q — murattal olinadi.
MP3QURAN: dict[str, str] = {
    "Husary_Muallim_128kbps": "https://cdn.mp3quran.net/audio/mahmoud-husary/r1/",
    "Minshawy_Teacher_128kbps": "https://cdn.mp3quran.net/audio/muhammad-minshawi/r3/",  # Almusshaf Al Mo'lim
    "Ayman_Sowaid_64kbps": "https://server15.mp3quran.net/a-rushdi/Almusshaf-Al-Mo-lim/",
    "Alafasy_128kbps": "https://cdn.mp3quran.net/audio/mishary-alafasy/r1/",
    "Husary_128kbps": "https://cdn.mp3quran.net/audio/mahmoud-husary/r1/",
    "Minshawy_Murattal_128kbps": "https://cdn.mp3quran.net/audio/muhammad-minshawi/r1/",
    "Abdul_Basit_Murattal_192kbps": "https://cdn.mp3quran.net/audio/abdulbasit-abdulsamad/r3/",
    "Abdurrahmaan_As-Sudais_192kbps": "https://cdn.mp3quran.net/audio/abdulrahman-sudais/r1/",
    "Saood_ash-Shuraym_128kbps": "https://cdn.mp3quran.net/audio/saud-shuraim/r1/",
    "Maher_AlMuaiqly_64kbps": "https://cdn.mp3quran.net/audio/maher-muaiqly/r1/",
    "Yasser_Ad-Dussary_128kbps": "https://cdn.mp3quran.net/audio/yasser-dosari/r1/",
    "Ahmed_ibn_Ali_al-Ajamy_128kbps_ketaballah.net": "https://cdn.mp3quran.net/audio/ahmad-ajmi/r1/",
    "Abu_Bakr_Ash-Shaatree_128kbps": "https://cdn.mp3quran.net/audio/abubakr-shatri/r1/",
    "Ghamadi_40kbps": "https://cdn.mp3quran.net/audio/saad-ghamdi/r1/",
    "Hani_Rifai_192kbps": "https://cdn.mp3quran.net/audio/hani-rifai/r1/",
    "Muhammad_Ayyoub_128kbps": "https://cdn.mp3quran.net/audio/muhammad-ayyub/r1/",
    "Muhammad_Jibreel_128kbps": "https://cdn.mp3quran.net/audio/muhammad-jibreel/r1/",
    "Nasser_Alqatami_128kbps": "https://cdn.mp3quran.net/audio/nasser-qatami/r1/",
    "Abdullah_Basfar_192kbps": "https://cdn.mp3quran.net/audio/abdullah-basfar/r1/",
    "Hudhaify_128kbps": "https://cdn.mp3quran.net/audio/ali-hudhaifi/r1/",
    "Fares_Abbad_64kbps": "https://cdn.mp3quran.net/audio/fares-abbad/r1/",
    "Salah_Al_Budair_128kbps": "https://cdn.mp3quran.net/audio/salah-budair/r1/",
    "Mohammad_al_Tablaway_128kbps": "https://cdn.mp3quran.net/audio/muhammad-tablawi/r1/",
    "Khaalid_Abdullaah_al-Qahtaanee_192kbps": "https://cdn.mp3quran.net/audio/khalid-qahtani/r1/",
}  # mp3quran.net api/v3 "Rewayat Hafs A'n Assem", 114 sura; 2026-12-04 da tekshirilgan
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
