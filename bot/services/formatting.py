"""Xabar matnlarini yasash (sof funksiyalar, HTML parse_mode)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from bot.i18n import t
from bot.services.lesson import hint_words

TG_LIMIT = 4096
SAFE_LIMIT = 3900


@dataclass(frozen=True)
class AyahView:
    id: int
    surah_id: int
    surah_name: str
    ayah_number: int
    text_uthmani: str
    words: Sequence[str]
    juz: int
    page: int
    translation: str | None = None
    transliteration: str | None = None
    text_tajweed: str | None = None
    as_image: bool = False  # arabcha matn rasm sifatida (tajvid ranglari bilan)


def header(a: AyahView) -> str:
    return t("card.header", surah=escape(a.surah_name), ayah=a.ayah_number, page=a.page, juz=a.juz)


def ayah_card(a: AyahView) -> list[str]:
    """Yangi oyat kartasi. Uzun oyatlar Telegram limitidan oshsa, bir necha xabarga bo'linadi."""
    blocks = [header(a), f"<b>{escape(a.text_uthmani)}</b>"]
    if a.transliteration:
        blocks.append(f"<i>{escape(a.transliteration)}</i>")
    if a.translation:
        blocks.append(escape(a.translation))
    return pack(blocks)


def extras(a: AyahView) -> list[str]:
    """Rasm ostidagi matn bloklari: transliteratsiya va tarjima."""
    out = []
    if a.transliteration:
        out.append(f"<i>{escape(a.transliteration)}</i>")
    if a.translation:
        out.append(escape(a.translation))
    return out


def pack(blocks: Sequence[str], limit: int = SAFE_LIMIT) -> list[str]:
    """Bloklarni (\\n\\n bilan) limitdan oshmaydigan xabarlarga yig'ish; juda uzun blok so'zlab bo'linadi."""
    messages: list[str] = []
    cur = ""
    for block in blocks:
        for piece in _split_block(block, limit):
            candidate = f"{cur}\n\n{piece}" if cur else piece
            if len(candidate) <= limit:
                cur = candidate
            else:
                messages.append(cur)
                cur = piece
    if cur:
        messages.append(cur)
    return messages


def _split_block(block: str, limit: int) -> list[str]:
    if len(block) <= limit:
        return [block]
    # teglar ichida bo'lmaslik uchun: <b>..</b> / <i>..</i> o'ralgan bloklarni qayta o'raymiz
    wrap = ""
    inner = block
    for tag in ("b", "i"):
        if block.startswith(f"<{tag}>") and block.endswith(f"</{tag}>"):
            wrap, inner = tag, block[len(tag) + 2 : -(len(tag) + 3)]
    budget = limit - (2 * len(wrap) + 5 if wrap else 0)
    parts, cur = [], ""
    for word in inner.split(" "):
        candidate = f"{cur} {word}" if cur else word
        if len(candidate) > budget and cur:
            parts.append(cur)
            cur = word
        else:
            cur = candidate
    if cur:
        parts.append(cur)
    return [f"<{wrap}>{p}</{wrap}>" if wrap else p for p in parts]


def review_card(a: AyahView, i: int, n: int) -> str:
    hint = f"<b>{escape(hint_words(a.words))} …</b>" if len(a.words) > 1 else t("review.hint_none")
    return t("review.card", i=i, n=n, surah=escape(a.surah_name), ayah=a.ayah_number, hint=hint)


def ayah_range(names: dict[int, str], ayahs: Sequence[tuple[int, int]]) -> str:
    """[(sura, oyat), ...] → "An-Naba 1–3" yoki "An-Naba 40 – An-Naziat 2"."""
    if not ayahs:
        return ""
    (s1, a1), (s2, a2) = ayahs[0], ayahs[-1]
    if s1 == s2:
        return f"{names.get(s1, s1)} {a1}" + (f"–{a2}" if a2 != a1 else "")
    return f"{names.get(s1, s1)} {a1} – {names.get(s2, s2)} {a2}"


# ── Statistika ──


def streaks(active_days: Sequence[dt.date], today: dt.date) -> tuple[int, int]:
    """(joriy, eng uzun). Bugun hali mashq qilinmagan bo'lsa, kechagi kun bilan tugagan streak hisoblanadi."""
    days = sorted(set(active_days))
    best = run = 0
    prev: dt.date | None = None
    for d in days:
        run = run + 1 if prev is not None and (d - prev).days == 1 else 1
        best = max(best, run)
        prev = d
    current = 0
    if days and (today - days[-1]).days <= 1:
        current = 1
        for k in range(len(days) - 1, 0, -1):
            if (days[k] - days[k - 1]).days == 1:
                current += 1
            else:
                break
    return current, best


def percent(part: int, whole: int) -> str:
    if whole <= 0:
        return "0"
    p = 100 * part / whole
    return f"{p:.1f}" if 0 < p < 10 else f"{p:.0f}"
