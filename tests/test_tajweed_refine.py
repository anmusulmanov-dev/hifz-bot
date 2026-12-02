from tajweed_service.parse import refine, similarity, skeleton


def test_skeleton_and_similarity():
    assert skeleton("ررَحِۦۦمِ") == "ررحم"
    assert similarity("abc", "abc") == 1.0
    assert similarity("abcd", "") == 0.0
    assert similarity("", "") == 1.0
    assert similarity("abcd", "abed") == 0.75


def _spans(parts):
    spans, pos = [], 0
    for p in parts:
        spans.append((pos, pos + len(p)))
        pos += len(p)
    return spans, "".join(parts)


def _word(i, notes=()):
    return {"word": f"w{i}", "index": i, "ok": not notes, "stop": False, "notes": list(notes), "madd": []}


def test_marks_word_missing_when_only_neighbour_sounds_heard():
    # Alafasy holati (1:2 + 1:4 audio, 1:3 matnda): ٱلرَّحِيمِ ga faqat oldingi so'z cho'zig'i (ۦۦن) to'g'ri keldi
    parts = ["لعَاالَمِۦۦنَ", "ررَحِۦۦمِ", "مَاالِكِ"]
    spans, expected = _spans(parts)
    h0, h1, h2 = "لعَاالَمِۦۦ", "ۦۦن", "مَاالِكِ"
    heard = h0 + h1 + h2
    (a0, z0), (a1, z1), (a2, z2) = spans
    b = [0] * (len(expected) + 1)
    for i in range(a0, z0 + 1):
        b[i] = round(len(h0) * (i - a0) / (z0 - a0))
    for i in range(a1, z1 + 1):
        b[i] = len(h0) + round(len(h1) * (i - a1) / (z1 - a1))
    for i in range(a2, z2 + 1):
        b[i] = len(h0) + len(h1) + (i - a2)
    words = [_word(0), _word(1), _word(2)]
    out = refine(words, spans, expected, heard, b)
    assert [w["ok"] for w in out] == [True, False, True]
    assert out[1]["notes"][0]["rule"] == "word"
    assert words[1]["notes"] == []  # kirish o'zgartirilmaydi


def test_drops_cross_word_deletion_note():
    # 1-so'zning faqat oxirgi harakati + keyingi so'z tushgan: izoh 1-so'zga tegishli emas
    parts = ["لعَاالَمِۦۦنَ", "ررَحِۦۦمِ"]
    spans, expected = _spans(parts)
    z0 = spans[0][1]
    heard = expected[: z0 - 1]
    b = [min(i, len(heard)) for i in range(len(expected) + 1)]
    dropped = {
        "rule": "dropped",
        "severity": "jali",
        "expected": expected[z0 - 1 :],
        "heard": "",
        "pos": z0 - 1,
        "msg": {"en": "a sound was dropped"},
    }
    out = refine([_word(0, [dropped]), _word(1)], spans, expected, heard, b)
    assert out[0]["ok"] is True and out[0]["notes"] == []
    assert out[1]["notes"][0]["rule"] == "word"


def test_keeps_real_notes():
    parts = ["رَببِ", "لعَاالَمِۦۦنَ"]
    spans, expected = _spans(parts)
    b = list(range(len(expected) + 1))
    n = {"rule": "letter", "severity": "jali", "expected": "ب", "heard": "ف", "pos": 2, "msg": {"en": "x"}}
    out = refine([_word(0, [n]), _word(1)], spans, expected, expected, b)
    assert out[0]["notes"] == [n] and out[0]["ok"] is False
    assert out[1]["ok"] is True


def test_short_words_not_judged_by_skeleton():
    # bir undoshli so'z (masalan بِ) skelet bo'yicha "tushgan" deb belgilanmaydi
    parts = ["بِ", "سمِ"]
    spans, expected = _spans(parts)
    b = [0] * (len(expected) + 1)
    out = refine([_word(0), _word(1)], spans, expected, "", b)
    assert out[0]["ok"] is True
    assert out[1]["ok"] is False


def test_drops_cross_word_note_when_word_itself_heard():
    # Opus ovozda: ٱلْعَـٰلَمِينَ ning oxirgi ن si ham qo'shilib, keyingi (tushgan) so'zlar bilan bitta izohga tushgan
    parts = ["لعَاالَمِۦۦنَ", "ررَحمَاانِ", "مَاالِكِ"]
    spans, expected = _spans(parts)
    z0 = spans[0][1]
    heard = expected[: z0 - 2] + parts[2]
    b = [0] * (len(expected) + 1)
    for i in range(z0 + 1):
        b[i] = min(i, z0 - 2)
    for i in range(z0, spans[1][1] + 1):
        b[i] = z0 - 2
    for i in range(spans[2][0], len(expected) + 1):
        b[i] = z0 - 2 + (i - spans[2][0])
    dropped = {
        "rule": "dropped",
        "severity": "jali",
        "expected": expected[z0 - 2 : spans[1][1]],
        "heard": "",
        "pos": z0 - 2,
        "msg": {"en": "a sound was dropped"},
    }
    out = refine([_word(0, [dropped]), _word(1), _word(2)], spans, expected, heard, b)
    assert out[0]["ok"] is True
    assert out[1]["notes"][0]["rule"] == "word"
    assert out[2]["ok"] is True
