"""Hifz usullari — sof funksiyalar: sabqi/manzil, imtihon savollari, yutuqlar, guruh reytingi.

- Sabaq — bugungi yangi dars (mavjud oqim).
- Sabqi — oxirgi N kunda yodlangan oyatlar: har kuni bir marta o'qib chiqiladi (yangi yod mustahkamlanadi).
- Manzil — eski yod: yodlangan sahifalar aylana tartibda kuniga M sahifadan o'qiladi; oxiriga yetganda yana
  boshidan (bir aylanish — "manzil xatmi").
"""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

PAGE_MIN_SHARE = 0.5  # sahifa manzilga kirishi uchun undagi oyatlarning yarmi yodlangan bo'lsin


def manzil_pages(learned_per_page: Mapping[int, int], page_totals: Mapping[int, int]) -> list[int]:
    """Manzilga kiradigan sahifalar (o'sish tartibida)."""
    return sorted(p for p, n in learned_per_page.items() if page_totals.get(p) and n / page_totals[p] >= PAGE_MIN_SHARE)


def manzil_today(pages: Sequence[int], cursor: int, count: int) -> tuple[list[int], int, bool]:
    """Kursordan boshlab `count` ta sahifa → (bugungi sahifalar, yangi kursor, aylanish tugadimi).

    Kursor — keyingi o'qiladigan sahifa raqami (0 — boshidan). Sahifalar ro'yxati o'zgarsa ham kursor sahifa raqami
    bo'yicha ishlaydi: undan katta yoki teng birinchi sahifadan davom etiladi.
    """
    if not pages or count <= 0:
        return [], cursor, False
    start = next((i for i, p in enumerate(pages) if p >= cursor), 0)
    out: list[int] = []
    wrapped = False
    i = start
    for _ in range(min(count, len(pages))):
        out.append(pages[i])
        i += 1
        if i >= len(pages):
            i = 0
            wrapped = True
    new_cursor = pages[i] if not (wrapped and i == 0 and len(out) == len(pages)) else pages[0]
    return out, new_cursor, wrapped


def sabqi_ids(learned_at: Mapping[int, dt.date], today: dt.date, days: int) -> list[int]:
    """Oxirgi `days` kunda (bugundan oldin) yodlangan oyatlar, Mus'haf tartibida."""
    if days <= 0:
        return []
    start = today - dt.timedelta(days=days)
    return sorted(a for a, d in learned_at.items() if start <= d < today)


def exam_questions(pool: Sequence[int], n: int, rng: random.Random | None = None) -> list[int]:
    """Imtihon: yodlangan oyatlardan tasodifiy n ta (takrorsiz)."""
    rng = rng or random.Random()
    pool = list(dict.fromkeys(pool))
    return rng.sample(pool, min(n, len(pool)))


# ── Yutuqlar ──


@dataclass(frozen=True)
class Achievement:
    code: str
    icon: str
    title: str


def _ach(code: str, icon: str, title: str) -> Achievement:
    return Achievement(code, icon, title)


STATIC: tuple[Achievement, ...] = (
    _ach("first_ayah", "🌱", "Birinchi oyat yodlandi"),
    _ach("ayah_10", "📗", "10 oyat"),
    _ach("ayah_100", "📘", "100 oyat"),
    _ach("ayah_500", "📙", "500 oyat"),
    _ach("ayah_1000", "📕", "1000 oyat"),
    _ach("hafiz", "👑", "Butun Qurʼon yodlandi"),
    _ach("streak_7", "🔥", "7 kunlik streak"),
    _ach("streak_30", "🔥", "30 kunlik streak"),
    _ach("streak_100", "💎", "100 kunlik streak"),
    _ach("first_recite", "🎙", "Birinchi ovozli tekshiruv"),
    _ach("recite_100", "🎤", "100 ta ovozli tekshiruv"),
    _ach("perfect_10", "💯", "10 marta 100/100"),
    _ach("manzil_1", "🔄", "Birinchi manzil aylanishi"),
    _ach("exam_90", "🏆", "Imtihonda 90+ ball"),
)
BY_CODE = {a.code: a for a in STATIC}


def describe(code: str, surah_names: Mapping[int, str] | None = None) -> Achievement:
    if code in BY_CODE:
        return BY_CODE[code]
    kind, _, num = code.partition(":")
    if kind == "surah" and num.isdigit():
        name = (surah_names or {}).get(int(num), num)
        return Achievement(code, "⭐", f"«{name}» surasi toʻliq yodlandi")
    if kind == "juz" and num.isdigit():
        return Achievement(code, "🌟", f"{num}-pora toʻliq yodlandi")
    return Achievement(code, "🏅", code)


@dataclass(frozen=True)
class Stats:
    learned: int
    total_ayahs: int
    streak: int
    recitations: int
    perfect: int
    manzil_cycles: int
    best_exam: int
    surahs_done: Iterable[int]
    juz_done: Iterable[int]


def earned(st: Stats) -> set[str]:
    out: set[str] = set()
    for n, code in ((1, "first_ayah"), (10, "ayah_10"), (100, "ayah_100"), (500, "ayah_500"), (1000, "ayah_1000")):
        if st.learned >= n:
            out.add(code)
    if st.total_ayahs and st.learned >= st.total_ayahs:
        out.add("hafiz")
    for n in (7, 30, 100):
        if st.streak >= n:
            out.add(f"streak_{n}")
    if st.recitations >= 1:
        out.add("first_recite")
    if st.recitations >= 100:
        out.add("recite_100")
    if st.perfect >= 10:
        out.add("perfect_10")
    if st.manzil_cycles >= 1:
        out.add("manzil_1")
    if st.best_exam >= 90:
        out.add("exam_90")
    out |= {f"surah:{s}" for s in st.surahs_done}
    out |= {f"juz:{j}" for j in st.juz_done}
    return out


# ── Guruh reytingi ──

POINTS = {"new": 10, "review": 2, "recite": 3}


def points(new: int, reviews: int, recitations: int) -> int:
    return new * POINTS["new"] + reviews * POINTS["review"] + recitations * POINTS["recite"]


def leaderboard(rows: Iterable[tuple[str, int, int, int]]) -> list[dict]:
    """[(ism, yangi, takror, tekshiruv)] → o'rin bo'yicha tartiblangan ro'yxat (teng ballda bir xil o'rin)."""
    scored = sorted(
        ({"name": n, "new": a, "reviews": b, "recitations": c, "points": points(a, b, c)} for n, a, b, c in rows),
        key=lambda r: (-r["points"], r["name"]),
    )
    place, prev = 0, None
    for i, r in enumerate(scored, start=1):
        if r["points"] != prev:
            place, prev = i, r["points"]
        r["place"] = place
    return scored
