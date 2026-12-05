"""Ovozli tekshiruv: segmentlar (oyat / bo'lak / oyatlar diapazoni), natijalarni birlashtirish va formatlash.

Sof funksiyalar — Telegram va DB'ga bog'liq emas.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from html import escape
from typing import Any

from bot.i18n import t
from bot.services import srs
from bot.texts.tajweed_uz import remark_text

MAX_VOICE_SEC = 30  # bundan uzun ovoz — uzun tekshiruv (/analyze_long)
MAX_LONG_SEC = 15 * 60
ICONS = {"ok": "✅", "warning": "⚠️", "error": "❌", "missing": "❌"}
WEIGHT = {"ok": 1.0, "warning": 0.5, "error": 0.0, "missing": 0.0}


@dataclass(frozen=True)
class Segment:
    """Bir ovozli xabarda tekshiriladigan qism."""

    ayah_id: int
    ayah_to: int | None = None  # bir necha oyat (bog'lab yodlash)
    word_start: int | None = None  # oyat bo'lagi
    word_end: int | None = None
    part_index: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Segment:
        return cls(**d)


def split_segment(seg: Segment, parts_of: Callable[[int], list[list[int]] | None]) -> list[Segment] | None:
    """Ovoz 30 s dan uzun bo'lsa: diapazon → alohida oyatlar; uzun oyat → vaqf bo'laklari. Bo'linmasa None."""
    if seg.ayah_to is not None and seg.ayah_to > seg.ayah_id:
        return [Segment(a) for a in range(seg.ayah_id, seg.ayah_to + 1)]
    if seg.word_start is None and seg.word_end is None:
        parts = parts_of(seg.ayah_id)
        if parts and len(parts) > 1:
            return [Segment(seg.ayah_id, word_start=a, word_end=b, part_index=i) for i, (a, b) in enumerate(parts)]
    return None


@dataclass(frozen=True)
class Summary:
    score: int
    words: int
    warnings: int  # ehtimoliy tajvid xatolari (izohlar soni)
    errors: int  # aniq xato so'zlar
    missing: int  # tushib qolgan so'zlar
    rule_errors: dict[str, int]

    @property
    def srs_result(self) -> srs.Result:
        return srs.result_from_score(self.score, self.missing)


def summarize(words: Sequence[dict[str, Any]]) -> Summary:
    statuses = [w.get("status", "ok") for w in words]
    n = len(statuses)
    score = round(100 * sum(WEIGHT.get(s, 0.0) for s in statuses) / n) if n else 0
    warnings = sum(len(w.get("remarks") or []) for w in words if w.get("status") == "warning")
    rules: Counter[str] = Counter(r["rule"] for w in words for r in (w.get("remarks") or []) if r.get("rule"))
    return Summary(
        score=score,
        words=n,
        warnings=warnings,
        errors=statuses.count("error"),
        missing=statuses.count("missing"),
        rule_errors=dict(rules),
    )


def merge_results(results: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bo'laklar natijalarini bitta so'zlar ro'yxatiga (ayah_id, index bo'yicha tartiblangan)."""
    words: dict[tuple[int, int], dict[str, Any]] = {}
    for r in results:
        for w in r.get("words", []):
            key = (int(w.get("ayah_id", r.get("ayah_id", 0))), int(w.get("index", 0)))
            words[key] = {**w, "ayah_id": key[0], "index": key[1]}
    return [words[k] for k in sorted(words)]


def format_result(
    words: Sequence[dict[str, Any]],
    headers: dict[int, str],
    db_words: dict[int, Sequence[str]],
    summary: Summary,
) -> str:
    """TZ 6.4 dagi ko'rinish. headers: ayah_id → "Al-Baqara, 255"; db_words: ayah_id → bazadagi so'zlar."""
    lines: list[str] = []
    by_ayah: dict[int, list[dict[str, Any]]] = {}
    for w in words:
        by_ayah.setdefault(int(w["ayah_id"]), []).append(w)
    ayahs = sorted(by_ayah)
    title = headers.get(ayahs[0], "") if ayahs else ""
    if len(ayahs) > 1:
        title = f"{headers.get(ayahs[0], '')} – {headers.get(ayahs[-1], '').split(', ')[-1]}"
    lines.append(t("recite.result_title", title=escape(title), score=summary.score))
    for aid in ayahs:
        lines.append("")
        if len(ayahs) > 1:
            lines.append(f"<i>{escape(headers.get(aid, str(aid)))}</i>")
        row: list[str] = []
        ws = db_words.get(aid, [])
        for w in by_ayah[aid]:
            k = int(w.get("index", 0))
            text = ws[k] if 0 <= k < len(ws) else str(w.get("text", ""))
            row.append(f"{ICONS.get(w.get('status', 'ok'), '❓')} {escape(text)}")
            remarks = w.get("remarks") or []
            if w.get("status") != "ok" and remarks:
                lines.append("  ".join(row))
                row = []
                seen = set()
                for r in remarks:
                    msg = remark_text(r)
                    if msg not in seen:
                        seen.add(msg)
                        lines.append(f"   └ {escape(msg)}")
        if row:
            lines.append("  ".join(row))
    lines.append("")
    parts = [t("recite.sum_tajweed", n=summary.warnings)]
    hifz = []
    if summary.missing:
        hifz.append(t("recite.sum_missing", n=summary.missing))
    if summary.errors:
        hifz.append(t("recite.sum_errors", n=summary.errors))
    parts.append(t("recite.sum_hifz", text=", ".join(hifz) if hifz else t("recite.sum_hifz_ok")))
    lines.append(" · ".join(parts))
    lines.append(f"<i>{t('recite.disclaimer')}</i>")
    return "\n".join(lines)


def top_rules(rule_errors: dict[str, int], n: int = 3) -> list[str]:
    return [r for r, _ in sorted(rule_errors.items(), key=lambda x: (-x[1], x[0]))[:n]]


def parse_ref(text: str) -> tuple[int, int] | None:
    """'2:255', '2 255', '2-255' → (2, 255)."""
    import re

    m = re.match(r"^\s*(\d{1,3})\s*[:\s.\-]\s*(\d{1,3})\s*$", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def parse_check(text: str) -> tuple[int, int | None, int | None] | None:
    """/tekshir argumenti: '67' → (67, None, None) butun sura; '67:1-10' → (67, 1, 10); '2:255' → (2, 255, 255)."""
    import re

    m = re.match(r"^\s*(\d{1,3})\s*(?:[:\s.]\s*(\d{1,3})\s*(?:[-–]\s*(\d{1,3}))?)?\s*$", text or "")
    if not m:
        return None
    s, a, b = int(m.group(1)), m.group(2), m.group(3)
    if a is None:
        return s, None, None
    a_i = int(a)
    b_i = int(b) if b is not None else a_i
    return (s, a_i, b_i) if b_i >= a_i else None


def frontier(words: Sequence[dict[str, Any]], miss_penalty: float = 1.5) -> int | None:
    """Jonli kuzatish: qori qayergacha yetgani — ro'yxatdagi indeks.

    Oxirgi "eshitilgan" so'z ishonchsiz: model o'qilmagan so'zni ham tasodifan topilgan deb belgilashi mumkin.
    Shuning uchun birinchi eshitilgan so'zdan boshlab: eshitilgan +1, tushib qolgan −1.5; yig'indi eng katta
    bo'lgan nuqta — chegara (yakka-yakka "eshitilgan" so'zlar uni oldinga sudray olmaydi).
    """
    start = next((i for i, w in enumerate(words) if w.get("status") != "missing"), None)
    if start is None:
        return None
    score, best, best_i = 0.0, float("-inf"), start
    for i in range(start, len(words)):
        score += 1.0 if words[i].get("status") != "missing" else -miss_penalty
        if score > best:
            best, best_i = score, i
    return best_i
