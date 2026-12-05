"""Uzun o'qishni tekshirish: pauzalar bo'yicha bo'lish va iboralarni oyatlarga joylashtirish (model soxta)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from tajweed_service.audio import SAMPLE_RATE
from tajweed_service.long import analyze_long, split_on_pauses
from tajweed_service.search import Searcher, locate, simplify


def tone(sec: float) -> np.ndarray:
    t = np.arange(int(sec * SAMPLE_RATE)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def silence(sec: float) -> np.ndarray:
    return np.zeros(int(sec * SAMPLE_RATE), np.float32)


def secs(chunks: list[tuple[int, int]]) -> list[tuple[float, float]]:
    return [(round(a / SAMPLE_RATE, 1), round(b / SAMPLE_RATE, 1)) for a, b in chunks]


def test_split_on_pauses():
    pcm = np.concatenate([tone(3), silence(1.5), tone(3), silence(1.5), tone(3)])  # 12 s
    assert secs(split_on_pauses(pcm, max_sec=25, min_sec=2)) == [(0.0, 12.0)]  # sig'adi — bo'linmaydi
    # eng oxirgi mos pauzada kesiladi
    assert secs(split_on_pauses(pcm, max_sec=9, min_sec=2)) == [(0.0, 8.3), (8.3, 12.0)]
    # first=True — har pauzada (≈ har oyat alohida)
    assert secs(split_on_pauses(pcm, max_sec=25, min_sec=1.5, first=True)) == [(0.0, 3.8), (3.8, 8.3), (8.3, 12.0)]
    # pauza yo'q — max_sec da majburan
    assert secs(split_on_pauses(tone(10), max_sec=4, min_sec=2)) == [(0.0, 4.0), (4.0, 8.0), (8.0, 10.0)]
    assert split_on_pauses(np.zeros(0, np.float32)) == []


def test_analyze_long_finds_skipped_ayah_and_clears_false_warnings():
    # 1- va 3-oyat o'qildi, 2-oyat tashlab ketildi
    pcm = np.concatenate([tone(2), silence(1.5), tone(3)])
    groups = [(1, ["a1w0", "a1w1"]), (2, ["a2w0", "a2w1"]), (3, ["a3w0", "a3w1"])]

    def hear(part):
        dur = len(part) / SAMPLE_RATE
        return SimpleNamespace(script="big" if dur > 5 else "one" if dur < 3.2 else "three")

    located: list[tuple[str, list[int]]] = []

    def fake_locate(script, cands):
        located.append((script, list(cands)))
        return {"big": (1, 3, 90.0), "one": (1, 1, 95.0), "three": (3, 3, 95.0)}[script]

    def chunk(heard, words):
        if heard.script == "big":  # bir necha oyat birga: oyat boshlarida soxta ⚠️, 2-oyat eshitilmagan
            return [{"index": i, "status": "missing" if w.startswith("a2") else "warning" if w.endswith("w0") else "ok",
                     "remarks": []} for i, w in enumerate(words)]  # fmt: skip
        return [{"index": i, "status": "ok", "remarks": []} for i in range(len(words))]

    res = analyze_long(pcm, groups, chunk, hear, fake_locate)
    assert [(w["ayah_id"], w["text"], w["status"]) for w in res["words"]] == [
        (1, "a1w0", "ok"), (1, "a1w1", "ok"),
        (2, "a2w0", "missing"), (2, "a2w1", "missing"),
        (3, "a3w0", "ok"), (3, "a3w1", "ok"),
    ]  # fmt: skip
    assert res["chunks"] == 1
    assert located[0] == ("big", [1, 2, 3])
    assert [s for s, _ in located[1:]] == ["one", "three"]


def test_analyze_long_skips_unlocatable_phrase():
    pcm = np.concatenate([tone(3), silence(1.5)])
    groups = [(1, ["a", "b"])]
    res = analyze_long(pcm, groups, lambda h, w: [], lambda p: SimpleNamespace(script="x"), lambda s, c: (1, 1, 30.0))
    assert [w["status"] for w in res["words"]] == ["missing", "missing"]


def test_locate_prefers_order_and_spans_short_ayahs():
    texts = ["قُل هُوَ للَااهُ ءَحَد", "ءَللَااهُ صصَمَد", "لَم يَلِد وَلَم يُۥۥلَد", "وَلَم يَكُللَهُۥۥ كُفُوَن ءَحَد"]
    s = Searcher([(i + 1, 112, simplify(t)) for i, t in enumerate(texts)])
    # butun sura bitta iborada — boshlanish 1-, tugash 4-oyat (span chegaralanmagan)
    start, end, score = locate(s, " ".join(texts), [1, 2, 3, 4])
    assert (start, end) == (1, 4) and score > 90
    assert locate(s, "لَم يَلِد وَلَم", [1, 2, 3, 4])[:2] == (3, 3)
    assert locate(s, "", [1, 2]) is None
