"""Statistika: tajvid xatolari, haftalik hisobot, ustoz uchun shogird holati (sof funksiyalar)."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

WEEKLY_WEEKDAY = 6  # yakshanba (Monday=0)
WEEKLY_HOUR = 20


def rule_totals(rule_errors: Iterable[dict[str, int] | None]) -> Counter[str]:
    """recitation_attempts.rule_errors ro'yxatidan umumiy hisob. So'z tushishi tajvid emas — hisobga olinmaydi."""
    total: Counter[str] = Counter()
    for re_ in rule_errors:
        for rule, n in (re_ or {}).items():
            if rule != "soz_tushgan" and isinstance(n, int):
                total[rule] += n
    return total


def top_errors(rule_errors: Iterable[dict[str, int] | None], n: int = 3) -> list[tuple[str, int]]:
    return sorted(rule_totals(rule_errors).items(), key=lambda x: (-x[1], x[0]))[:n]


def active_in_last(days: Sequence[dt.date], today: dt.date, n: int = 7) -> list[bool]:
    """Oxirgi n kun (eskidan yangiga) bo'yicha faollik."""
    s = set(days)
    return [today - dt.timedelta(days=k) in s for k in range(n - 1, -1, -1)]


def activity_bar(flags: Sequence[bool]) -> str:
    return "".join("🟩" if f else "⬜" for f in flags)


def weekly_due(local_now: dt.datetime, last_date: dt.date | None) -> bool:
    """Yakshanba 20:00 dan keyin, shu yakshanba hali yuborilmagan bo'lsa (3 soatlik oyna)."""
    today = local_now.date()
    if local_now.weekday() != WEEKLY_WEEKDAY or (last_date is not None and last_date >= today):
        return False
    return WEEKLY_HOUR <= local_now.hour < WEEKLY_HOUR + 3


@dataclass(frozen=True)
class Week:
    new: int
    reviews: int
    recitations: int
    avg_score: int | None
    active_days: int


def week_summary(logs: Iterable[tuple[int, int, int]], scores: Sequence[int], active_days: int) -> Week:
    """logs: (new, review, recite) har kun uchun."""
    new = rev = rec = 0
    for a, b, c in logs:
        new, rev, rec = new + a, rev + b, rec + c
    avg = round(sum(scores) / len(scores)) if scores else None
    return Week(new, rev, rec, avg, active_days)


_TASK = re.compile(
    r"^\s*(\d{1,3})\s*:\s*(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?(?:\s+(\d{1,2})\.(\d{1,2}))?(?:\s+(.*))?$", re.S
)


@dataclass(frozen=True)
class TaskSpec:
    surah: int
    ayah_from: int
    ayah_to: int
    due: dt.date
    note: str | None


def parse_task(text: str, today: dt.date) -> TaskSpec | None:
    """'67:1-10' (ertaga), '67:1-10 05.12', '67:1-10 05.12 yoddan aytib bering' → TaskSpec."""
    m = _TASK.match(text or "")
    if not m:
        return None
    s, a1 = int(m.group(1)), int(m.group(2))
    a2 = int(m.group(3)) if m.group(3) else a1
    if a2 < a1 or s < 1 or s > 114 or a1 < 1:
        return None
    if m.group(4):
        day, month = int(m.group(4)), int(m.group(5))
        try:
            due = dt.date(today.year, month, day)
        except ValueError:
            return None
        if due < today:
            due = dt.date(today.year + 1, month, day)
    else:
        due = today + dt.timedelta(days=1)
    note = (m.group(6) or "").strip()[:250] or None
    return TaskSpec(s, a1, a2, due, note)
