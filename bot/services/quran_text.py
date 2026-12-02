"""Qur'on matni va meta-ma'lumotini tahlil qilish (import uchun, sof funksiyalar).

Tanzil Uthmani matni o'zgartirilmasdan saqlanadi (`text_uthmani`). Undan faqat hosila maydonlar yasaladi:
- `words` — basmala (2–114 suralar 1-oyatiga Tanzil qo'shgan, 9-suradan tashqari) va vaqf belgilarisiz so'zlar.
  Bu ro'yxat quran-transcript (tajvid servisi) so'zlari bilan 6236 oyatda bir xil uzunlikda (0-bosqichda tekshirilgan);
- `parts` — uzun oyatlar uchun vaqf belgilaridagi bo'laklar ([start, end) so'z indekslari).
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass

# Tanzil "pause marks": alohida token sifatida keladi. ۩ — sajda belgisi.
STOP_MARKS = frozenset("ۖۗۚۘ")  # vaqf mumkin/afzal/lozim
OTHER_MARKS = frozenset("ۙۛۜ۩")  # "to'xtama" (ۙ), mu'anaqa (ۛ), sakt (ۜ), sajda (۩)
ALL_MARKS = STOP_MARKS | OTHER_MARKS
BISMILLAH_WORDS = 4

PART_MAX_WORDS = 12  # ~30 s ichida sekin (murattal) o'qilishi mumkin bo'lgan so'zlar
PART_MIN_WORDS = 4


def is_mark(token: str) -> bool:
    return bool(token) and all(c in ALL_MARKS for c in token)


@dataclass(frozen=True)
class TanzilAyah:
    surah: int
    ayah: int
    text: str


def parse_tanzil(lines: Iterable[str]) -> list[TanzilAyah]:
    """`sura|aya|matn` formati (txt-2). Izoh (#) va bo'sh qatorlar tashlanadi."""
    out = []
    for line in lines:
        line = line.rstrip("\r\n")
        if not line or line.startswith("#"):
            continue
        s, a, t = line.split("|", 2)
        out.append(TanzilAyah(int(s), int(a), t))
    return out


def has_bismillah_prefix(surah: int, ayah: int, tokens: list[str], bismillah: list[str]) -> bool:
    return ayah == 1 and surah not in (1, 9) and tokens[:BISMILLAH_WORDS] == bismillah


def split_words(surah: int, ayah: int, text: str, bismillah: list[str]) -> tuple[list[str], list[int]]:
    """→ (so'zlar, har so'zdan keyin to'xtash belgisi bormi: so'z indekslari ro'yxati)."""
    tokens = text.split()
    if has_bismillah_prefix(surah, ayah, tokens, bismillah):
        tokens = tokens[BISMILLAH_WORDS:]
    words: list[str] = []
    stops: list[int] = []
    for t in tokens:
        if is_mark(t):
            if words and any(c in STOP_MARKS for c in t):
                stops.append(len(words))  # shu indeksdan oldin to'xtash mumkin
            continue
        words.append(t)
    return words, stops


def make_parts(
    n_words: int, stops: list[int], max_words: int = PART_MAX_WORDS, min_words: int = PART_MIN_WORDS
) -> list[list[int]] | None:
    """Uzun oyatni vaqf belgilarida bo'laklarga bo'lish. Qisqa oyat → None.

    Bo'laklar max_words dan oshmaslikka harakat qiladi; belgisiz uzun qism teng bo'linadi.
    """
    if n_words <= max_words:
        return None
    cuts = sorted({c for c in stops if 0 < c < n_words})
    segments: list[list[int]] = []
    prev = 0
    for c in [*cuts, n_words]:
        segments.append([prev, c])
        prev = c
    # belgisiz juda uzun segmentlarni teng bo'laklarga
    split: list[list[int]] = []
    for a, b in segments:
        n = b - a
        if n <= max_words:
            split.append([a, b])
            continue
        k = -(-n // max_words)
        step = n / k
        edges = [a + round(step * i) for i in range(k)] + [b]
        split.extend([edges[i], edges[i + 1]] for i in range(k))
    # yonma-yon segmentlarni max_words gacha birlashtirish (ochko'z)
    merged: list[list[int]] = []
    for a, b in split:
        if merged and b - merged[-1][0] <= max_words:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    # juda kichik oxirgi bo'lak oldingisiga qo'shiladi (biroz oshsa ham)
    slack = max_words + min_words // 2
    if len(merged) > 1 and merged[-1][1] - merged[-1][0] < min_words and merged[-1][1] - merged[-2][0] <= slack:
        last = merged.pop()
        merged[-1][1] = last[1]
    return merged if len(merged) > 1 else None


# ── Tanzil meta (quran-data.xml) ──


@dataclass(frozen=True)
class SurahMeta:
    index: int
    ayas: int
    name_ar: str
    tname: str
    type: str


@dataclass(frozen=True)
class QuranMeta:
    surahs: list[SurahMeta]
    juz_starts: list[tuple[int, int]]  # (sura, aya), 30 ta
    quarter_starts: list[tuple[int, int]]  # rub' al-hizb, 240 ta
    page_starts: list[tuple[int, int]]  # 604 ta


def parse_meta(xml_text: str) -> QuranMeta:
    root = ET.fromstring(xml_text)

    def starts(path: str) -> list[tuple[int, int]]:
        return [(int(e.get("sura", "0")), int(e.get("aya", "0"))) for e in root.iterfind(path)]

    surahs = [
        SurahMeta(
            int(e.get("index", "0")), int(e.get("ayas", "0")), e.get("name", ""), e.get("tname", ""), e.get("type", "")
        )
        for e in root.iterfind("./suras/sura")
    ]
    return QuranMeta(surahs, starts("./juzs/juz"), starts("./hizbs/quarter"), starts("./pages/page"))


def locate(starts: list[tuple[int, int]], surah: int, ayah: int) -> int:
    """(sura, oyat) qaysi bo'limda: 1-asosli raqam (juz/chorak/sahifa)."""
    key = (surah, ayah)
    lo, hi = 0, len(starts)
    while lo < hi:
        mid = (lo + hi) // 2
        if starts[mid] <= key:
            lo = mid + 1
        else:
            hi = mid
    return max(1, lo)


# ── Tarjima matnini tozalash ──

_FOOTNOTE = re.compile(r"<sup\b[^>]*>.*?</sup>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t]+")
_UZ_APOS = re.compile(r"(?<=[OoGg])[`‘'ʻ]")


def clean_translation(text: str, latin: bool) -> str:
    """Izoh raqamlari (<sup>), HTML teglar va yumshoq tirelar olib tashlanadi; lotin matnida o`/g` → oʻ/gʻ."""
    t = _FOOTNOTE.sub("", text)
    t = _TAG.sub("", t)
    t = html.unescape(t).replace("­", "")
    if latin:
        t = _UZ_APOS.sub("ʻ", t)
        t = t.replace("`", "ʼ")
    return _SPACES.sub(" ", t).strip()


_ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")


def simple_text(text: str) -> str:
    """Diakritiksiz matn (qidiruv uchun), Tanzil simple-clean bo'lmasa zaxira."""
    return _SPACES.sub(" ", _ARABIC_DIACRITICS.sub("", text).replace("ٱ", "ا")).strip()
