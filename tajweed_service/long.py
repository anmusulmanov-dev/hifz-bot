"""Uzun o'qishni (bir necha oyat, butun sura — 15 daqiqagacha) tekshirish.

Ovoz pauzalar bo'yicha ≤ 25 s iboralarga bo'linadi; har ibora "kursor"dan (qayergacha o'qilgan) keyingi oyatlar
ichida ovoz-qidiruv bilan joylashtiriladi, so'ng faqat o'sha oyatlar bilan tekshiriladi. Hech bir iborada eshitilmagan
so'zlar — "tushib qolgan" (tashlab ketilgan oyat ham shunday aniqlanadi).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from tajweed_service.audio import SAMPLE_RATE

MAX_CHUNK = 25.0
MIN_CHUNK = 6.0
MIN_PAUSE = 0.35
FRAME = 0.02
WORDS_PER_SEC = 2.5


def split_on_pauses(
    pcm: np.ndarray, max_sec: float = MAX_CHUNK, min_sec: float = MIN_CHUNK, first: bool = False
) -> list[tuple[int, int]]:
    """[(boshi, oxiri)] namunalarda. Kesish — [min_sec, max_sec] oralig'idagi eng oxirgi (first=True: birinchi)
    pauza o'rtasida; pauza bo'lmasa max_sec da."""
    n = len(pcm)
    if n == 0:
        return []
    hop = int(SAMPLE_RATE * FRAME)
    frames = max(1, n // hop)
    energy = np.sqrt(np.mean(pcm[: frames * hop].reshape(frames, hop) ** 2, axis=1))
    thr = max(1e-3, float(np.percentile(energy, 20)) * 1.8)
    silent = energy < thr
    # pauzalar: kamida MIN_PAUSE uzunlikdagi jim kadrlar ketma-ketligi → o'rtasi (kadr indeksi)
    pauses: list[int] = []
    run = 0
    for i, s in enumerate(silent):
        if s:
            run += 1
        else:
            if run * FRAME >= MIN_PAUSE:
                pauses.append(i - run // 2)
            run = 0
    out: list[tuple[int, int]] = []
    start = 0
    max_f, min_f = int(max_sec / FRAME), int(min_sec / FRAME)
    while start < frames:
        cands = [p for p in pauses if start + min_f <= p <= min(start + max_f, frames - min_f)]
        if frames - start <= max_f and not (first and cands):
            out.append((start * hop, n))
            break
        cut = (cands[0] if first else cands[-1]) if cands else start + max_f
        out.append((start * hop, cut * hop))
        start = cut
    return out


STATUS_RANK = {"ok": 0, "warning": 1, "error": 2, "missing": 3}
LOOKAHEAD = 6  # kursordan keyin kamida nechta oyat ichidan qidiriladi
MIN_PHRASE = 2.0
SUB_MIN = 1.5  # ichki iboralar (taxminan bitta oyat) uchun eng kichik uzunlik
MIN_LOCATE = 55


def analyze_long(
    pcm: np.ndarray,
    groups: list[tuple[int, list[str]]],
    analyze_chunk: Callable[[Any, list[str]], list[dict[str, Any]]],
    hear: Callable[[np.ndarray], Any],
    locate: Callable[[str, list[int]], tuple[int, int, float] | None],
) -> dict[str, Any]:
    """groups: [(ayah_id, so'zlar)]; hear(ovoz) → eshitilgan (`.script` — fonetik yozuv, ValueError — jim);
    locate(yozuv, nomzod oyatlar) → (boshi, oxiri, ball); analyze_chunk(eshitilgan, so'zlar) → build_result so'zlari.

    1-bosqich: ≤ 25 s iboralar kursordan keyingi oyatlar ichida joylashtiriladi va tekshiriladi (kursor ishonchli
    suriladi). 2-bosqich: bir necha oyatni qamragan ibora birinchi pauzalar bo'yicha kichik bo'laklarga bo'linib, har
    biri faqat o'z oyati(lari) bilan qayta tekshiriladi — qori oyat oxirida to'xtaganda model kutgan "ulab o'qish"
    sababli oyat boshlaridagi soxta ⚠️ yo'qoladi. Har so'z uchun eng yaxshi holat olinadi.
    Natija: {"words": [...], "chunks": n}."""
    order = [aid for aid, _ in groups]
    pos = {aid: i for i, aid in enumerate(order)}
    words_of = dict(groups)
    best: dict[tuple[int, int], dict[str, Any]] = {}

    def check(heard: Any, ids: list[int]) -> None:
        flat = [(aid, i) for aid in ids for i in range(len(words_of[aid]))]
        try:
            res = analyze_chunk(heard, [words_of[a][i] for a, i in flat])
        except ValueError:
            return
        for w in res:
            k = int(w["index"])
            if not 0 <= k < len(flat):
                continue
            cur = best.get(flat[k])
            if cur is None or STATUS_RANK.get(w.get("status"), 3) < STATUS_RANK.get(cur.get("status"), 3):
                best[flat[k]] = w

    cursor = 0  # order ichidagi indeks: navbatdagi kutilgan oyat
    phrases = split_on_pauses(pcm, min_sec=MIN_PHRASE)
    for a, b in phrases:
        if cursor >= len(order):
            break
        part = pcm[a:b]
        try:
            heard = hear(part)
        except ValueError:
            continue
        # oldingi oyat ham (ibora uning oxiridan boshlangan bo'lishi mumkin) + kamida LOOKAHEAD ta oyat; qisqa oyatlarda
        # ibora uzunligiga yetguncha (≈ 2 × kutilgan so'zlar) ko'proq oyat olinadi
        need, end, got = (b - a) / SAMPLE_RATE * WORDS_PER_SEC * 2, cursor, 0
        while end < len(order) and (end < cursor + LOOKAHEAD or got < need):
            got += len(words_of[order[end]])
            end += 1
        loc = locate(heard.script, order[max(0, cursor - 1) : end])
        if loc is None or loc[2] < MIN_LOCATE:
            continue
        s_i, e_i = pos[loc[0]], pos[loc[1]]
        ids = order[s_i : e_i + 1]
        check(heard, ids)
        if len(ids) > 1:
            span = order[max(0, s_i - 1) : e_i + 2]
            for sa, sb in split_on_pauses(part, max_sec=MAX_CHUNK, min_sec=SUB_MIN, first=True):
                try:
                    sub = hear(part[sa:sb])
                except ValueError:
                    continue
                sl = locate(sub.script, span)
                if sl is not None and sl[2] >= MIN_LOCATE:
                    check(sub, order[pos[sl[0]] : pos[sl[1]] + 1])
        # kursor: tugash oyati deyarli to'liq o'qilgan bo'lsa — keyingisiga
        e_aid = order[e_i]
        e_words = words_of[e_aid]
        done = sum(1 for i in range(len(e_words)) if best.get((e_aid, i), {}).get("status", "missing") != "missing")
        cursor = max(cursor, e_i + (1 if done >= max(1, len(e_words) * 0.6) else 0))
    out = []
    for aid, ws in groups:
        for i, text in enumerate(ws):
            w = best.get((aid, i))
            base = {"ayah_id": aid, "index": i, "text": text}
            if w is None:
                out.append({**base, "status": "missing", "stop_after": False, "remarks": []})
            else:
                out.append({**w, **base})
    return {"words": out, "chunks": len(phrases)}
