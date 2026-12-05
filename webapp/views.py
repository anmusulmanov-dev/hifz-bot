"""Mini App uchun sof funksiyalar: tajvidli HTML, sahifa/oyat ma'lumoti, vazifa bajarilishi."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from html import escape

from bot.services.render import COLORS, add_tafxim, parse_tajweed, split_words

ALLOWED = frozenset(COLORS)  # faqat ma'lum tajvid klasslari CSS klassiga aylanadi


def tajweed_html(markup: str) -> str:
    """quran.com tajvid belgilari → xavfsiz HTML: har so'z <span class="w">, qoida <span class="tj-...">.

    Matn har doim escape qilinadi; manbadagi teglar HTML'ga to'g'ridan-to'g'ri o'tmaydi.
    """
    words_html = []
    for word in split_words(add_tafxim(parse_tajweed(markup))):
        parts: list[str] = []
        cur_cls: str | None = None
        buf = ""
        for ch, cls in word:
            cls = cls if cls in ALLOWED else None
            if cls != cur_cls and buf:
                parts.append(_span(buf, cur_cls))
                buf = ""
            cur_cls = cls
            buf += ch
        if buf:
            parts.append(_span(buf, cur_cls))
        words_html.append(f'<span class="w">{"".join(parts)}</span>')
    return " ".join(words_html)


def _span(text: str, cls: str | None) -> str:
    return f'<span class="tj-{cls}">{escape(text)}</span>' if cls else escape(text)


def plain_html(text: str) -> str:
    """Tajvid belgilari bo'lmasa (zaxira): faqat so'zlarga bo'lingan."""
    return " ".join(f'<span class="w">{escape(w)}</span>' for w in text.split())


def hint(words: Sequence[str]) -> str:
    from bot.services.lesson import hint_words

    return hint_words(words)


def task_completion(ayah_ids: Iterable[int], done: set[int]) -> tuple[int, int]:
    """(bajarilgan, jami): vazifa oralig'idagi oyatlardan nechtasi yodlangan yoki o'qib tekshirilgan."""
    ids = list(ayah_ids)
    return sum(1 for a in ids if a in done), len(ids)


def activity_series(days: Iterable[dt.date], today: dt.date, n: int = 119) -> list[int]:
    """Oxirgi n kun (eskidan yangiga) — 1 faol, 0 nofaol (kalendar issiqlik xaritasi uchun)."""
    s = set(days)
    return [1 if today - dt.timedelta(days=k) in s else 0 for k in range(n - 1, -1, -1)]
