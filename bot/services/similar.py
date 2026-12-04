"""O'xshash oyatlar (mutashobihot) — sof funksiyalar.

Matn diakritiksiz (Tanzil simple-clean) so'zlarga bo'linadi. Nomzodlar so'z uchliklari (trigram) indeksi orqali
topiladi, so'ng difflib bilan so'z darajasida solishtiriladi. Farqli so'zlar ko'rsatish uchun ham shu diff ishlatiladi.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher

MIN_WORDS = 3
MIN_SCORE = 0.6
MIN_COMMON_RUN = 3  # kamida 3 so'z ketma-ket bir xil bo'lsin
MAX_PER_AYAH = 8
_HAMZA = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def normalize(text: str) -> list[str]:
    """simple-clean matn → solishtirish uchun so'zlar (alif/hamza shakllari bir xillashtiriladi)."""
    t = re.sub(r"[ً-ٰٟۖ-ۭـ]", "", text).translate(_HAMZA)
    return [w for w in t.split() if w]


def score(a: Sequence[str], b: Sequence[str]) -> tuple[float, int]:
    """(o'xshashlik 0..1, eng uzun umumiy ketma-ketlik so'zlarda)."""
    m = SequenceMatcher(None, a, b, autojunk=False)
    longest = max((blk.size for blk in m.get_matching_blocks()), default=0)
    return m.ratio(), longest


def find_similar(ayahs: Iterable[tuple[int, str]]) -> list[tuple[int, int, float]]:
    """[(ayah_id, simple_text)] → [(ayah_id, other_id, score)] — ikki tomonlama, har oyat uchun ko'pi bilan 8 ta."""
    words: dict[int, list[str]] = {}
    index: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for aid, text in ayahs:
        ws = normalize(text)
        if len(ws) < MIN_WORDS:
            continue
        words[aid] = ws
        for tri in {tuple(ws[i : i + 3]) for i in range(len(ws) - 2)}:
            index[tri].append(aid)  # type: ignore[index]
    pairs: dict[tuple[int, int], float] = {}
    for aid, ws in words.items():
        counts: dict[int, int] = defaultdict(int)
        for tri in {tuple(ws[i : i + 3]) for i in range(len(ws) - 2)}:
            for other in index[tri]:  # type: ignore[index]
                if other > aid:
                    counts[other] += 1
        for other, shared in counts.items():
            if shared < 1:
                continue
            ow = words[other]
            if min(len(ws), len(ow)) / max(len(ws), len(ow)) < MIN_SCORE:
                continue  # uzunligi juda farqli
            sc, run = score(ws, ow)
            if sc >= MIN_SCORE and run >= MIN_COMMON_RUN:
                pairs[(aid, other)] = round(sc, 3)
    per: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for (a, b), sc in pairs.items():
        per[a].append((sc, b))
        per[b].append((sc, a))
    out = []
    for a, lst in per.items():
        for sc, b in sorted(lst, key=lambda x: (-x[0], x[1]))[:MAX_PER_AYAH]:
            out.append((a, b, sc))
    return out


def diff_words(a: Sequence[str], b: Sequence[str]) -> tuple[list[bool], list[bool]]:
    """Ikkala oyat so'zlari uchun "farqli" bayroqlari (ko'rsatishda ajratib beriladi)."""
    na, nb = [normalize(w)[0] if normalize(w) else w for w in a], [normalize(w)[0] if normalize(w) else w for w in b]
    da, db = [True] * len(a), [True] * len(b)
    for blk in SequenceMatcher(None, na, nb, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            da[blk.a + k] = False
            db[blk.b + k] = False
    return da, db
