"""So'zma-so'z yoritish uchun quran.com so'z vaqtlari (segments).

quran.com API v4: /recitations/{id}/by_chapter/{sura}?fields=segments → har oyat uchun audio va
segments = [[i, so'z_o'rni (1..), boshlanish_ms, tugash_ms], ...]. Vaqtlar aynan o'sha audio faylga tegishli,
shuning uchun yoritishda shu fayl ijro etiladi. Ba'zi qorilarda quran.com fayli everyayah bilan bir xil.
"""

from __future__ import annotations

from typing import Any

from bot.config import EVERYAYAH_URL

API = "https://api.qurancdn.com/api/v4"
AUDIO_HOST = "https://audio.qurancdn.com/"

# everyayah papkasi → (quran.com recitation id, audio manbasi: "qcdn" — quran.com fayli, "everyayah" — o'zimizniki)
RECITATIONS: dict[str, tuple[int, str]] = {
    "Alafasy_128kbps": (7, "qcdn"),
    "Abdul_Basit_Murattal_192kbps": (2, "qcdn"),
    "Abdurrahmaan_As-Sudais_192kbps": (3, "qcdn"),
    "Abu_Bakr_Ash-Shaatree_128kbps": (4, "qcdn"),
    "Hani_Rifai_192kbps": (5, "qcdn"),
    "Minshawy_Murattal_128kbps": (9, "qcdn"),
    "Saood_ash-Shuraym_128kbps": (10, "qcdn"),
    "Husary_128kbps": (6, "everyayah"),
    "Mohammad_al_Tablaway_128kbps": (11, "everyayah"),
    "Husary_Muallim_128kbps": (12, "everyayah"),
}


def supported(reciter: str) -> bool:
    return reciter in RECITATIONS


def parse(reciter: str, surah: int, audio_files: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """API javobi → {oyat_raqami: {"audio": url, "segments": [[so'z_o'rni, start_ms, end_ms], ...]}}."""
    _, source = RECITATIONS[reciter]
    out: dict[int, dict[str, Any]] = {}
    for f in audio_files:
        try:
            s, a = (int(x) for x in str(f["verse_key"]).split(":"))
        except (KeyError, ValueError):
            continue
        if s != surah:
            continue
        url = str(f.get("url") or "")
        if source == "everyayah" or not url:
            audio = EVERYAYAH_URL.format(reciter=reciter, surah=s, ayah=a)
        elif url.startswith("//"):
            audio = "https:" + url
        elif url.startswith("http"):
            audio = url
        else:
            audio = AUDIO_HOST + url.lstrip("/")
        segs = []
        for seg in f.get("segments") or []:
            if len(seg) >= 4:
                segs.append([int(seg[1]), int(seg[2]), int(seg[3])])
            elif len(seg) == 3:  # ba'zi yozuvlarda indeks yo'q
                segs.append([int(seg[0]), int(seg[1]), int(seg[2])])
        out[a] = {"audio": audio, "segments": segs}
    return out


async def fetch(client: Any, reciter: str, surah: int) -> dict[int, dict[str, Any]]:
    rec_id, _ = RECITATIONS[reciter]
    r = await client.get(f"{API}/recitations/{rec_id}/by_chapter/{surah}", params={"fields": "segments",
                                                                                  "per_page": 300})  # fmt: skip
    r.raise_for_status()
    return parse(reciter, surah, r.json().get("audio_files", []))
