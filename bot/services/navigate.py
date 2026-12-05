"""Qidiruv qatoridan manzilni aniqlash (sof funksiya).

Tushunadi: "2:255", "2 255", "2.255", "2" (sura boshi), "Baqara 255", "al-baqara:255", "oyatul kursi"
emas — faqat nom + raqam; "50-sahifa", "sahifa 50", "p 50", "page 50"; "30-pora", "pora 30", "juz 30".
"""

from __future__ import annotations

import re
from difflib import get_close_matches

from bot.texts.surah_names_uz import SURAH_NAMES_UZ

_APOS = re.compile(r"[ʼʻ'`’‘\-\s]")
_PREFIX = re.compile(r"^(al|an|as|at|ad|az|ar|ash|ath)(?=[a-z])")


def _norm(name: str) -> str:
    s = _APOS.sub("", name.lower()).replace("oʻ", "o").replace("gʻ", "g")
    return _PREFIX.sub("", s)


_NAMES = {_norm(n): i for i, n in enumerate(SURAH_NAMES_UZ, start=1)}
# keng tarqalgan boshqa yozilishlar (arabcha transliteratsiya)
_ALIASES = {
    "fatiha": 1, "baqarah": 2, "imran": 3, "aliimran": 3, "nisa": 4, "maidah": 5, "anam": 6, "araf": 7,
    "anfal": 8, "tawba": 9, "taubah": 9, "yasin": 36, "yaseen": 36, "rahman": 55, "waqia": 56, "waqiah": 56,
    "mulk": 67, "naba": 78, "kahf": 18, "maryam": 19, "taha": 20, "ikhlas": 112, "falaq": 113, "nas": 114,
    "kawthar": 108, "kafirun": 109, "asr": 103, "fil": 105, "quraysh": 106, "maun": 107, "nasr": 110,
    "masad": 111, "lahab": 111, "duha": 93, "inshirah": 94, "sharh": 94, "zalzalah": 99, "adiyat": 100,
    "qariah": 101, "takathur": 102, "humazah": 104, "alaq": 96, "qadr": 97, "bayyinah": 98,
}  # fmt: skip


def surah_by_name(text: str) -> int | None:
    key = _norm(text)
    if not key:
        return None
    if key in _NAMES:
        return _NAMES[key]
    if key in _ALIASES:
        return _ALIASES[key]
    pool = {**_NAMES, **_ALIASES}
    m = get_close_matches(key, list(pool), n=1, cutoff=0.75)
    return pool[m[0]] if m else None


_PAGE = re.compile(r"^\s*(?:(\d{1,3})\s*-?\s*(?:sahifa|bet|page|p)|(?:sahifa|bet|page|p)\s*(\d{1,3}))\s*$", re.I)
_JUZ = re.compile(r"^\s*(?:(\d{1,2})\s*-?\s*(?:pora|juz|para)|(?:pora|juz|para)\s*(\d{1,2}))\s*$", re.I)
_REF = re.compile(r"^\s*(\d{1,3})\s*(?:[:\s.\-]\s*(\d{1,3}))?\s*$")
_NAME_REF = re.compile(r"^\s*(.+?)\s*[:\s.\-]?\s*(\d{1,3})?\s*$")


def parse_goto(text: str) -> tuple[str, int, int] | None:
    """→ ("ayah", sura, oyat) | ("page", n, 0) | ("juz", n, 0) | None."""
    t = (text or "").strip()
    if not t:
        return None
    if m := _PAGE.match(t):
        n = int(m.group(1) or m.group(2))
        return ("page", n, 0) if 1 <= n <= 604 else None
    if m := _JUZ.match(t):
        n = int(m.group(1) or m.group(2))
        return ("juz", n, 0) if 1 <= n <= 30 else None
    if m := _REF.match(t):
        s, a = int(m.group(1)), int(m.group(2) or 1)
        return ("ayah", s, a) if 1 <= s <= 114 and a >= 1 else None
    if m := _NAME_REF.match(t):
        name, num = m.group(1), m.group(2)
        s = surah_by_name(name)
        if s:
            return ("ayah", s, int(num) if num else 1)
    return None
