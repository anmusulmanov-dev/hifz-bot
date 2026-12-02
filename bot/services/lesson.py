"""Yangi oyatlar tartibi va kunlik dars rejasi (sof funksiyalar).

Yo'nalishlar:
- forward:  1:1 → 114:6 (Mus'haf tartibi).
- backward: "orqadan oldinga" — poralar 30 → 1, har pora ichida oyatlar odatdagi tartibda
  (30-pora Naba'dan Nos'gacha, keyin 29-pora Mulk'dan Mursalot'gacha va h.k.).
Boshlash nuqtasi — tanlangan suraning 1-oyati. Tartib aylana: oxiriga yetgach boshiga qaytadi va
yodlangan oyatlar o'tkazib yuboriladi, shuning uchun boshlash nuqtasidan oldingi oyatlar ham oxir-oqibat keladi.
"""

from __future__ import annotations

from collections.abc import Container, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class QuranIndex:
    """Oyatlar meta-ma'lumoti, Mus'haf tartibida. `ids` berilmasa — 1..N (to'liq Qur'onda shunday)."""

    surah: Sequence[int]
    juz: Sequence[int]
    ids: Sequence[int] | None = None

    @property
    def total(self) -> int:
        return len(self.surah)

    @property
    def last_id(self) -> int:
        return max(self._ids()) if self.total else 0

    def _ids(self) -> Sequence[int]:
        return self.ids if self.ids is not None else range(1, self.total + 1)

    def first_of_surah(self, surah: int) -> int:
        for aid, s in zip(self._ids(), self.surah, strict=True):
            if s == surah:
                return aid
        raise ValueError(f"no surah {surah}")

    def order(self, direction: str) -> list[int]:
        rows = list(zip(self._ids(), self.juz, strict=True))
        if direction == "forward":
            return [a for a, _ in rows]
        if direction == "backward":
            return [a for a, _ in sorted(rows, key=lambda r: (-r[1], r[0]))]
        raise ValueError(direction)


def new_ayah_sequence(index: QuranIndex, direction: str, start_surah: int) -> list[int]:
    """Boshlash nuqtasidan aylana tartib."""
    order = index.order(direction)
    start = order.index(index.first_of_surah(start_surah))
    return order[start:] + order[:start]


def next_new_ayahs(
    sequence: Sequence[int], learned: Container[int], count: int, skip: Container[int] = ()
) -> list[int]:
    """Navbatdagi `count` ta yodlanmagan (va bugun o'tkazib yuborilmagan) oyat."""
    out: list[int] = []
    if count <= 0:
        return out
    for a in sequence:
        if a in learned or a in skip:
            continue
        out.append(a)
        if len(out) >= count:
            break
    return out


@dataclass(frozen=True)
class DayPlan:
    new: int
    reviews: int

    @property
    def empty(self) -> bool:
        return self.new == 0 and self.reviews == 0


def day_plan(
    daily_new: int, new_done_today: int, due_count: int, review_limit: int, reviews_done_today: int
) -> DayPlan:
    """Bugun qancha yangi oyat va takror qoldi.

    Kunlik hajm bajarilmasa ham ertaga yangi dars ustiga qo'shilmaydi: har kuni faqat `daily_new` ta.
    """
    return DayPlan(
        new=max(0, daily_new - new_done_today),
        reviews=max(0, min(due_count, review_limit - reviews_done_today)),
    )


def hint_words(words: Sequence[str], n: int | None = None) -> str:
    """Takror kartochkasi uchun oyat boshi: 2–3 so'z (qisqa oyatlarda kamroq)."""
    if n is None:
        n = 2 if len(words) <= 4 else 3
    n = max(1, min(n, len(words) - 1)) if len(words) > 1 else 1
    return " ".join(words[:n])
