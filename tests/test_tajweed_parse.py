from tajweed_service.parse import build_result, convert_note, normalize_rule, score, word_status


def note(rule, sev="khafi", exp=None, heard=None, msg="m"):
    return {"rule": rule, "severity": sev, "expected": exp, "heard": heard, "pos": 0, "msg": {"en": msg}}


def word(i, text, notes=(), stop=False):
    return {"word": text, "index": i, "ok": not notes, "stop": stop, "notes": list(notes), "madd": []}


def test_normalize_rule():
    assert normalize_rule("MonfaselMaddRule") == ("madd_munfasil", None)
    assert normalize_rule("AaredMaddRule:uneven") == ("madd_oriz", "uneven")
    assert normalize_rule("qalqalah") == ("qalqala", None)
    assert normalize_rule("something_new") == ("something_new", None)


def test_convert_madd_short_and_long_and_missing():
    short = convert_note(note("MonfaselMaddRule", exp=[2, 4, 5], heard=1, msg="too short"))
    assert short == {
        "rule": "madd_munfasil",
        "kind": "short",
        "severity": "khafi",
        "expected": [2, 4, 5],
        "got": 1,
        "raw": "too short",
    }
    assert convert_note(note("LazemMaddRule", exp=[6], heard=8))["kind"] == "long"
    assert convert_note(note("NormalMaddRule", sev="jali", exp=2, heard=0))["kind"] == "missing"


def test_convert_other_kinds():
    assert convert_note(note("ikhfa", exp=2, heard=0))["kind"] == "izhar"
    assert convert_note(note("ikhfa", exp=3, heard=1))["kind"] == "short"
    assert convert_note(note("MottaselMaddRule:uneven", exp="same", heard=[4, 2]))["kind"] == "uneven"
    assert convert_note(note("letter", sev="jali", exp="ق", heard="ك"))["kind"] == "wrong"
    assert convert_note(note("qalqalah", exp="ڇ", heard=""))["rule"] == "qalqala"


def test_set_expected_is_serialisable():
    assert convert_note(note("MonfaselMaddRule", exp={4, 2}, heard=6))["expected"] == [2, 4]


def test_word_status():
    assert word_status([]) == "ok"
    assert word_status([note("ghunnah")]) == "warning"
    assert word_status([note("ghunnah"), note("letter", sev="jali")]) == "error"
    assert word_status([note("word", sev="jali")]) == "missing"


def test_score():
    assert score(["ok"] * 4) == 100
    assert score(["ok", "warning"]) == 75
    assert score(["ok", "error", "missing", "ok"]) == 50
    assert score([]) == 0


def test_build_result_full():
    engine = [
        word(0, "ٱللَّهُ"),
        word(1, "لَآ"),
        word(2, "إِلَّا", [note("MonfaselMaddRule", exp=[2, 4, 5], heard=1)]),
        word(3, "ٱلْحَىُّ", [note("word", sev="jali", exp="x", heard="")]),
    ]
    r = build_result(engine, ayah_id=262, part_index=None, duration_sec=14.234, phonetic="abc")
    assert r["ayah_id"] == 262 and r["part_index"] is None
    assert r["duration_sec"] == 14.23
    assert [w["status"] for w in r["words"]] == ["ok", "ok", "warning", "missing"]
    assert r["score"] == round(100 * 2.5 / 4)
    assert r["rule_errors"] == {"madd_munfasil": 1, "soz_tushgan": 1}
    assert r["phonetic"] == "abc"


def test_build_result_repeat_keeps_best_and_offsets():
    # qori 1-so'zdan keyin to'xtab, 1-so'zni qayta o'qidi va bu safar to'g'ri o'qidi
    engine = [
        word(0, "a"),
        word(1, "b", [note("letter", sev="jali")], stop=True),
        word(1, "b"),
        word(2, "c"),
    ]
    r = build_result(engine, ayah_id=1, part_index=1, duration_sec=3, phonetic="", index_offset=5)
    assert [w["index"] for w in r["words"]] == [5, 6, 7]
    assert [w["status"] for w in r["words"]] == ["ok", "ok", "ok"]
    assert r["words"][1]["stop_after"] is True
    assert r["rule_errors"] == {}
    assert r["score"] == 100
