"""tajweed-service HTTP klienti (ichki tarmoq)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from bot.config import get_settings
from bot.services.recite import Segment

log = logging.getLogger(__name__)
_client: httpx.AsyncClient | None = None


class TajweedUnavailable(RuntimeError):
    """Servis ishlamayapti (ulanish, timeout, 5xx)."""


class TajweedRejected(ValueError):
    """Servis audioni rad etdi (400): code = audio_too_long | audio_empty | audio_invalid | unknown_ayah."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(base_url=get_settings().tajweed_service_url, timeout=httpx.Timeout(60.0))
    return _client


def set_client(c: httpx.AsyncClient | None) -> None:
    """Testlar uchun."""
    global _client
    _client = c


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def analyze(audio: bytes, seg: Segment, filename: str = "voice.ogg") -> dict[str, Any]:
    data: dict[str, str] = {"ayah_id": str(seg.ayah_id), "riwaya": "0"}
    for key in ("ayah_to", "word_start", "word_end", "part_index"):
        v = getattr(seg, key)
        if v is not None:
            data[key] = str(v)
    try:
        r = await client().post("/analyze", data=data, files={"audio": (filename, audio, "audio/ogg")})
    except httpx.HTTPError as e:
        log.warning("tajweed service unreachable: %s", e)
        raise TajweedUnavailable(str(e)) from e
    if r.status_code == 400:
        try:
            code = str(r.json().get("detail", "audio_invalid"))
        except ValueError:
            code = "audio_invalid"
        raise TajweedRejected(code)
    if r.status_code >= 400:
        log.warning("tajweed service error %s: %s", r.status_code, r.text[:200])
        raise TajweedUnavailable(f"HTTP {r.status_code}")
    return r.json()


async def analyze_long(audio: bytes, ayah_id: int, ayah_to: int, filename: str = "voice.ogg") -> dict[str, Any]:
    """Bir necha oyat yoki butun sura — bitta uzun yozuv (15 daqiqagacha). Javob /analyze bilan bir xil shaklda."""
    data = {"ayah_id": str(ayah_id), "ayah_to": str(ayah_to), "riwaya": "0"}
    try:
        r = await client().post("/analyze_long", data=data, files={"audio": (filename, audio, "audio/ogg")},
                                timeout=httpx.Timeout(360.0))  # fmt: skip
    except httpx.HTTPError as e:
        log.warning("tajweed service unreachable: %s", e)
        raise TajweedUnavailable(str(e)) from e
    if r.status_code == 400:
        try:
            code = str(r.json().get("detail", "audio_invalid"))
        except ValueError:
            code = "audio_invalid"
        raise TajweedRejected(code)
    if r.status_code >= 400:
        log.warning("tajweed service error %s: %s", r.status_code, r.text[:200])
        raise TajweedUnavailable(f"HTTP {r.status_code}")
    return r.json()


async def health() -> bool:
    try:
        r = await client().get("/health", timeout=5)
        return r.status_code == 200 and r.json().get("status") == "ok"
    except (httpx.HTTPError, ValueError):
        return False


async def search(audio: bytes, limit: int = 5, filename: str = "voice.ogg") -> dict[str, Any]:
    """Ovoz → eng mos oyatlar: {"matches": [{"ayah_id", "score"}], "duration_sec", "phonetic"}."""
    try:
        r = await client().post("/search", data={"limit": str(limit)}, files={"audio": (filename, audio, "audio/ogg")})
    except httpx.HTTPError as e:
        raise TajweedUnavailable(str(e)) from e
    if r.status_code == 400:
        try:
            code = str(r.json().get("detail", "audio_invalid"))
        except ValueError:
            code = "audio_invalid"
        raise TajweedRejected(code)
    if r.status_code >= 400:
        raise TajweedUnavailable(f"HTTP {r.status_code}")
    return r.json()


def confident(matches: list[dict[str, Any]], min_score: float = 85.0, margin: float = 6.0) -> bool:
    """Birinchi natija yetarlicha aniq va ikkinchisidan ajralib turadimi."""
    if not matches or matches[0]["score"] < min_score:
        return False
    return len(matches) == 1 or matches[0]["score"] - matches[1]["score"] >= margin
