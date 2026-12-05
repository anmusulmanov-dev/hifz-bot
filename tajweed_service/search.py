"""Ovoz bo'yicha oyat qidirish: model eshitgan fonetik yozuv → butun Qur'on ichidan eng mos joy.

Indeks build paytida bir marta yasaladi (`python -m tajweed_service.search build`): har oyatning fonetik
yozuvi (quran-transcript). Solishtirishdan oldin ikkala tomon soddalashtiriladi: bo'sh joylar, takroriy harflar
(madd uzunligi, shadda) va tajvid belgilari olib tashlanadi — shunda qiroat uslubi natijaga kam ta'sir qiladi.
Nomzodlar 3-harfli bo'laklar (trigram) indeksi orqali topiladi, so'ng rapidfuzz bilan aniq solishtiriladi.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from rapidfuzz import fuzz

INDEX_PATH = Path(__file__).parent / "models" / "phonetic_index.json"
_MAP = str.maketrans({"ں": "ن", "۾": "م", "ۦ": "ي", "ۥ": "و", "ا": "ا"})
_DROP = set(" ڇـ")
WINDOW = 3  # so'rov ko'pi bilan 3 oyatga cho'zilishi mumkin
MIN_LEN = 6


def simplify(script: str) -> str:
    """Fonetik yozuv → solishtirish uchun: belgilarsiz, takrorlarsiz."""
    s = "".join(c for c in script.translate(_MAP) if c not in _DROP)
    return "".join(k for k, _ in groupby(s))


@dataclass(frozen=True)
class Match:
    ayah_id: int
    score: float


class Searcher:
    def __init__(self, items: list[tuple[int, int, str]]) -> None:
        """items: (ayah_id, sura, soddalashtirilgan yozuv), Mus'haf tartibida."""
        self.ids = [a for a, _, _ in items]
        self.surah = [s for _, s, _ in items]
        self.text = [t for _, _, t in items]
        self.pos = {a: i for i, a in enumerate(self.ids)}
        self.grams: dict[str, list[int]] = defaultdict(list)
        for i, t in enumerate(self.text):
            for g in {t[k : k + 3] for k in range(len(t) - 2)}:
                self.grams[g].append(i)

    @classmethod
    def load(cls, path: Path = INDEX_PATH) -> Searcher:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls([(int(a), int(s), simplify(t)) for a, s, t in data])

    def _window(self, i: int) -> tuple[str, list[int]]:
        """i-oyatdan boshlab shu sura ichida WINDOW ta oyat: (matn, har oyat boshlanish o'rni)."""
        parts, starts, off = [], [], 0
        for k in range(i, min(i + WINDOW, len(self.ids))):
            if self.surah[k] != self.surah[i]:
                break
            starts.append(off)
            parts.append(self.text[k])
            off += len(self.text[k])
        return "".join(parts), starts

    def search(self, heard: str, limit: int = 5, candidates: int = 80) -> list[Match]:
        q = simplify(heard)
        if len(q) < MIN_LEN:
            return []
        counts: dict[int, int] = defaultdict(int)
        for g in {q[k : k + 3] for k in range(len(q) - 2)}:
            for i in self.grams.get(g, ()):
                counts[i] += 1
                if i > 0:
                    counts[i - 1] += 1  # so'rov oldingi oyat oxiridan boshlangan bo'lishi mumkin
        best: dict[int, float] = {}
        for i, _ in sorted(counts.items(), key=lambda x: -x[1])[:candidates]:
            text, starts = self._window(i)
            al = fuzz.partial_ratio_alignment(q, text)
            if al is None:
                continue
            # moslik qaysi oyatda boshlangan
            k = max(j for j, st in enumerate(starts) if st <= al.dest_start)
            aid = self.ids[i + k]
            if al.score > best.get(aid, -1):
                best[aid] = al.score
        ranked = sorted(best.items(), key=lambda x: (-x[1], x[0]))[:limit]
        return [Match(a, round(s, 1)) for a, s in ranked]


def build(path: Path = INDEX_PATH) -> None:
    from quran_transcript import Aya, MoshafAttributes, quran_phonetizer

    moshaf = MoshafAttributes(rewaya="hafs", madd_monfasel_len=4, madd_mottasel_len=4, madd_mottasel_waqf=4,
                              madd_aared_len=2)  # fmt: skip
    from tajweed_service.quran_meta import AYAH_COUNTS

    out = []
    aid = 0
    for s, n in enumerate(AYAH_COUNTS, start=1):
        for a in range(1, n + 1):
            aid += 1
            out.append([aid, s, quran_phonetizer(Aya(s, a).get().uthmani, moshaf).phonemes])
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"indeks: {len(out)} oyat → {path}")


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "build":
    build()


def locate(
    searcher: Searcher, heard: str, candidates: list[int], span: int | None = None
) -> tuple[int, int, float] | None:
    """Iborani berilgan oyatlar ketma-ketligi ichida joylashtirish → (boshlanish oyati, tugash oyati, ball).

    Faqat `candidates` (Mus'haf tartibida, kursordan keyingi oyatlar) ko'riladi — o'xshash oyatlar (mutashobihot)
    uzoqda bo'lsa ham chalg'itmaydi. Teng ballda oldingi oyat afzal (qori tartib bilan o'qiydi).
    """
    q = simplify(heard)
    if len(q) < 4 or not candidates:
        return None
    best: tuple[float, int, int] | None = None
    for i in range(len(candidates)):
        if span is not None:
            ids = candidates[i : i + span]
        else:  # qisqa oyatlar: iboraga sig'adigan darajada ko'p oyat olinadi (matn ≥ 1.4 × ibora)
            ids, size = [], 0
            for a in candidates[i:]:
                ids.append(a)
                size += len(searcher.text[searcher.pos[a]]) if a in searcher.pos else 0
                if size >= len(q) * 1.4 + 10:
                    break
        texts = [searcher.text[searcher.pos[a]] for a in ids if a in searcher.pos]
        if not texts:
            continue
        joined = "".join(texts)
        al = fuzz.partial_ratio_alignment(q, joined)
        if al is None:
            continue
        starts, off = [], 0
        for tx in texts:
            starts.append(off)
            off += len(tx)
        s_k = max(j for j, st in enumerate(starts) if st <= al.dest_start)
        e_k = max(j for j, st in enumerate(starts) if st < max(al.dest_end, al.dest_start + 1))
        score = al.score - 0.5 * i  # uzoqdagi nomzodga kichik jarima: tartib saqlansin
        if best is None or score > best[0]:
            best = (score, ids[s_k], ids[e_k])
    if best is None:
        return None
    return best[1], best[2], round(best[0], 1)
