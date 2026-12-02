"""Spaced repetition: soddalashtirilgan SM-2 (TZ 6.3). Sof funksiyalar, DB'ga bog'liq emas.

- good: interval = max(1, round(interval * ease)), ease += 0.05 (max 3.0)
- hard: interval = max(1, round(interval * 1.2)), ease -= 0.15 (min 1.3)
- fail: interval = 1, lapses += 1, ease -= 0.2 (min 1.3)
- birinchi intervallar 1 → 3 → 7 kun (ketma-ket "good"lar), keyin formula
- interval ≥ 60 → mastered (takrordan chiqmaydi)
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from typing import Literal

Result = Literal["good", "hard", "fail"]

EASE_DEFAULT = 2.5
EASE_MIN, EASE_MAX = 1.3, 3.0
LADDER = (1, 3, 7)  # Yodladim → 1 kun; 1-good → 3; 2-good → 7; keyin interval * ease
MASTERED_DAYS = 60


@dataclass(frozen=True)
class Card:
    interval_days: int = LADDER[0]
    ease: float = EASE_DEFAULT
    reps: int = 0  # ketma-ket muvaffaqiyatli takrorlar (fail'da 0 ga tushadi)
    lapses: int = 0
    status: str = "learning"  # learning | review | mastered
    due_date: dt.date | None = None
    last_result: Result | None = None


def new_card(today: dt.date) -> Card:
    """✅ Yodladim: learning holatida, ertaga takrorga chiqadi."""
    return Card(interval_days=LADDER[0], due_date=today + dt.timedelta(days=LADDER[0]))


def _clamp(x: float) -> float:
    return round(min(EASE_MAX, max(EASE_MIN, x)), 4)


def status_for(interval: int, reps: int) -> str:
    if interval >= MASTERED_DAYS:
        return "mastered"
    return "review" if reps > 0 else "learning"


def review(card: Card, result: Result, today: dt.date) -> Card:
    if result == "good":
        reps = card.reps + 1
        interval = LADDER[reps] if reps < len(LADDER) else max(1, round(card.interval_days * card.ease))
        ease = _clamp(card.ease + 0.05)
        lapses = card.lapses
    elif result == "hard":
        reps = card.reps  # qiynalgan bo'lsa zinapoyada ko'tarilmaydi
        interval = max(1, round(card.interval_days * 1.2))
        ease = _clamp(card.ease - 0.15)
        lapses = card.lapses
    elif result == "fail":
        reps = 0
        interval = 1
        ease = _clamp(card.ease - 0.2)
        lapses = card.lapses + 1
    else:  # pragma: no cover
        raise ValueError(result)
    return replace(
        card,
        interval_days=interval,
        ease=ease,
        reps=reps,
        lapses=lapses,
        status=status_for(interval, reps),
        due_date=today + dt.timedelta(days=interval),
        last_result=result,
    )


def result_from_score(score: int, missing_words: int) -> Result:
    """Ovozli tekshiruv natijasidan baho (TZ 6.3)."""
    if missing_words > 0 or score < 70:
        return "fail"
    return "good" if score >= 90 else "hard"


def pick_due[T](items: list[tuple[dt.date, T]], today: dt.date, limit: int) -> list[T]:
    """Bugun takrorlanadiganlar: due ≤ bugun, eng kechikkanlari birinchi, limitgacha (qolgani ertaga)."""
    due = sorted((d, i) for i, (d, _) in enumerate(items) if d <= today)
    return [items[i][1] for _, i in due[: max(0, limit)]]
