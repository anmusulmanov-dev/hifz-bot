"""Oyat global ID (1..6236) ↔ (sura, oyat). Standart Hafs hisobi."""

from __future__ import annotations

from itertools import accumulate

AYAH_COUNTS: tuple[int, ...] = (
    7,
    286,
    200,
    176,
    120,
    165,
    206,
    75,
    129,
    109,
    123,
    111,
    43,
    52,
    99,
    128,
    111,
    110,
    98,
    135,
    112,
    78,
    118,
    64,
    77,
    227,
    93,
    88,
    69,
    60,
    34,
    30,
    73,
    54,
    45,
    83,
    182,
    88,
    75,
    85,
    54,
    53,
    89,
    59,
    37,
    35,
    38,
    29,
    18,
    45,
    60,
    49,
    62,
    55,
    78,
    96,
    29,
    22,
    24,
    13,
    14,
    11,
    11,
    18,
    12,
    12,
    30,
    52,
    52,
    44,
    28,
    28,
    20,
    56,
    40,
    31,
    50,
    40,
    46,
    42,
    29,
    19,
    36,
    25,
    22,
    17,
    19,
    26,
    30,
    20,
    15,
    21,
    11,
    8,
    8,
    19,
    5,
    8,
    8,
    11,
    11,
    8,
    3,
    9,
    5,
    4,
    7,
    3,
    6,
    3,
    5,
    4,
    5,
    6,
)
TOTAL_AYAHS = 6236
_STARTS = (0, *accumulate(AYAH_COUNTS))  # _STARTS[s-1] = s-suradan oldingi oyatlar soni


def ayah_key(ayah_id: int) -> tuple[int, int]:
    if not 1 <= ayah_id <= TOTAL_AYAHS:
        raise ValueError(f"ayah_id out of range: {ayah_id}")
    lo, hi = 0, 114
    while lo < hi:  # _STARTS[lo] < ayah_id <= _STARTS[lo+1]
        mid = (lo + hi) // 2
        if _STARTS[mid + 1] < ayah_id:
            lo = mid + 1
        else:
            hi = mid
    return lo + 1, ayah_id - _STARTS[lo]


def ayah_id(surah: int, ayah: int) -> int:
    if not 1 <= surah <= 114 or not 1 <= ayah <= AYAH_COUNTS[surah - 1]:
        raise ValueError(f"no such ayah: {surah}:{ayah}")
    return _STARTS[surah - 1] + ayah
