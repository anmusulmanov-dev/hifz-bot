import httpx
import pytest

from bot.services import recite as rc
from bot.services import tajweed_client as tc
from bot.services.recite import Segment
from bot.texts import tajweed_uz as tu

# ── O'zbekcha izohlar ──


def r(rule, kind, exp=None, got=None, sev="khafi"):
    return {"rule": rule, "kind": kind, "severity": sev, "expected": exp, "got": got, "raw": "raw"}


def test_counts():
    assert tu.counts([2, 4, 5]) == "2, 4 yoki 5"
    assert tu.counts([4, 5, 6]) == "4–6"
    assert tu.counts([6]) == "6"
    assert tu.counts(2) == "2"
    assert tu.counts([]) == "?"


def test_madd_texts():
    assert tu.remark_text(r("madd_munfasil", "short", [4, 5], 2)) == (
        "Madd: ehtimol 2 harakat choʻzildi (kam), 4–5 kerak (munfasil madd)"
    )
    assert "ortiq" in tu.remark_text(r("madd_tabiiy", "long", [2], 4))
    assert "choʻzilmadi" in tu.remark_text(r("madd_lozim", "missing", 6, 0, "jali"))
    assert "(2 / 4)" in tu.remark_text(r("madd_munfasil", "uneven", "same", [2, 4]))


@pytest.mark.parametrize(
    "rule,kind,needle",
    [
        ("gunna", "short", "Gʻunna"),
        ("ikhfo", "izhar", "Ixfo"),
        ("ikhfo", "short", "Ixfo"),
        ("iqlob", "missed", "Iqlob"),
        ("idgom", "missed", "Idgʻom"),
        ("idgom", "short", "Idgʻom"),
        ("qalqala", "missing", "Qalqala"),
        ("shadda", "missing", "Shadda"),
        ("tushgan_tovush", "wrong", "tushib qoldi"),
        ("ortiqcha_tovush", "wrong", "Ortiqcha"),
        ("ortiqcha_madd", "wrong", "Madd"),
        ("soz_tushgan", "missing", "Soʻz tushib qoldi"),
    ],
)
def test_every_rule_has_uzbek_text(rule, kind, needle):
    assert needle in tu.remark_text(r(rule, kind, "x", "y"))
    assert rule in tu.RULE_NAMES and rule in tu.EXPLAIN


def test_vowel_and_letter():
    assert tu.remark_text(r("harakat", "wrong", "َ", "ِ", "jali")) == "Harakat: fatha (a) oʻrniga kasra (i) eshitildi"
    assert tu.remark_text(r("harf", "wrong", "ق", "ك", "jali")) == "Harf: ق oʻrniga ك eshitildi"


def test_unknown_rule_falls_back_to_raw():
    assert tu.remark_text(r("new_rule", "x")) == "new_rule: raw"


def test_explanations_fit_alert():
    assert all(len(v) <= 200 for v in tu.EXPLAIN.values())
    assert set(tu.EXPLAIN) == set(tu.RULE_NAMES)


# ── Segmentlar ──


def test_split_range_into_ayahs():
    assert rc.split_segment(Segment(10, ayah_to=12), lambda a: None) == [Segment(10), Segment(11), Segment(12)]


def test_split_long_ayah_into_parts():
    parts = {262: [[0, 12], [12, 19], [19, 50]]}
    out = rc.split_segment(Segment(262), parts.get)
    assert out == [
        Segment(262, word_start=0, word_end=12, part_index=0),
        Segment(262, word_start=12, word_end=19, part_index=1),
        Segment(262, word_start=19, word_end=50, part_index=2),
    ]


def test_split_impossible():
    assert rc.split_segment(Segment(1), lambda a: None) is None
    assert rc.split_segment(Segment(262, word_start=0, word_end=12, part_index=0), lambda a: [[0, 1], [1, 2]]) is None


def test_segment_roundtrip():
    s = Segment(262, word_start=1, word_end=4, part_index=0)
    assert Segment.from_dict(s.to_dict()) == s


# ── Natija ──

SAMPLE = {  # TZ 7 dagi namuna (Oyatul-kursi boshi)
    "ayah_id": 262,
    "part_index": None,
    "duration_sec": 14.2,
    "score": 64,
    "words": [
        {"index": 0, "ayah_id": 262, "text": "ٱللَّهُ", "status": "ok", "remarks": []},
        {"index": 1, "ayah_id": 262, "text": "لَآ", "status": "ok", "remarks": []},
        {"index": 2, "ayah_id": 262, "text": "إِلَـٰهَ", "status": "ok", "remarks": []},
        {
            "index": 3,
            "ayah_id": 262,
            "text": "إِلَّا",
            "status": "warning",
            "remarks": [r("madd_munfasil", "short", [4, 5], 2)],
        },
        {"index": 4, "ayah_id": 262, "text": "هُوَ", "status": "ok", "remarks": []},
        {
            "index": 5,
            "ayah_id": 262,
            "text": "ٱلْحَىُّ",
            "status": "missing",
            "remarks": [r("soz_tushgan", "missing", sev="jali")],
        },
    ],
    "rule_errors": {"madd_munfasil": 1, "soz_tushgan": 1},
}


def test_summarize():
    s = rc.summarize(SAMPLE["words"])
    assert s.score == round(100 * 4.5 / 6) and s.words == 6
    assert (s.warnings, s.errors, s.missing) == (1, 0, 1)
    assert s.rule_errors == {"madd_munfasil": 1, "soz_tushgan": 1}
    assert s.srs_result == "fail"  # so'z tushib qolgan


def test_summarize_grades():
    ok = [{"status": "ok", "remarks": []}] * 10
    assert rc.summarize(ok).srs_result == "good"
    some = ok[:8] + [{"status": "warning", "remarks": [r("gunna", "short")]}] * 2
    assert rc.summarize(some).score == 90 and rc.summarize(some).srs_result == "good"
    worse = ok[:6] + [{"status": "warning", "remarks": [r("gunna", "short")]}] * 4
    assert rc.summarize(worse).srs_result == "hard"
    assert rc.summarize([]).score == 0


def test_format_result_matches_spec_layout():
    s = rc.summarize(SAMPLE["words"])
    db_words = {262: ["ٱللَّهُ", "لَآ", "إِلَـٰهَ", "إِلَّا", "هُوَ", "ٱلْحَىُّ"]}
    txt = rc.format_result(SAMPLE["words"], {262: "Al-Baqara, 255"}, db_words, s)
    lines = txt.split("\n")
    assert lines[0] == f"📖 Al-Baqara, 255 · Natija: <b>{s.score}/100</b>"
    assert lines[2] == "✅ ٱللَّهُ  ✅ لَآ  ✅ إِلَـٰهَ  ⚠️ إِلَّا"
    assert lines[3].startswith("   └ Madd: ehtimol 2 harakat")
    assert lines[4] == "✅ هُوَ  ❌ ٱلْحَىُّ"
    assert lines[5] == "   └ Soʻz tushib qoldi"
    assert "Tajvid: 1 ta ehtimoliy xato · Hifz: 1 ta soʻz tushib qolgan" in txt
    assert "qori audiosi bilan solishtiring" in txt


def test_format_uses_db_words_and_groups_ayahs():
    words = [
        {"index": 0, "ayah_id": 7, "text": "x", "status": "ok", "remarks": []},
        {"index": 0, "ayah_id": 8, "text": "y", "status": "ok", "remarks": []},
    ]
    txt = rc.format_result(words, {7: "An-Naba, 1", 8: "An-Naba, 2"}, {7: ["عَمَّ"], 8: ["عَنِ"]}, rc.summarize(words))
    assert "An-Naba, 1 – 2" in txt.split("\n")[0]
    assert "<i>An-Naba, 1</i>" in txt and "✅ عَمَّ" in txt and "✅ عَنِ" in txt
    assert "xato yoʻq" in txt


def test_merge_parts():
    p1 = {"ayah_id": 262, "words": [{"index": 0, "ayah_id": 262, "status": "ok"}]}
    p2 = {"ayah_id": 262, "words": [{"index": 1, "ayah_id": 262, "status": "warning"}]}
    merged = rc.merge_results([p2, p1])
    assert [(w["ayah_id"], w["index"]) for w in merged] == [(262, 0), (262, 1)]


def test_top_rules():
    assert rc.top_rules({"a": 1, "b": 5, "c": 5, "d": 2}, 3) == ["b", "c", "d"]


@pytest.mark.parametrize("s,exp", [("2:255", (2, 255)), ("2 255", (2, 255)), (" 112-1 ", (112, 1)), ("abc", None)])
def test_parse_ref(s, exp):
    assert rc.parse_ref(s) == exp


# ── HTTP klient ──


@pytest.fixture
def mock_service():
    calls = []

    def install(handler):
        def wrapped(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return handler(request)

        tc.set_client(httpx.AsyncClient(base_url="http://tajweed:8000", transport=httpx.MockTransport(wrapped)))
        return calls

    yield install
    tc.set_client(None)


async def test_client_success_sends_segment(mock_service):
    calls = mock_service(lambda req: httpx.Response(200, json={"score": 100, "words": []}))
    res = await tc.analyze(b"OggS", Segment(262, word_start=12, word_end=19, part_index=1))
    assert res["score"] == 100
    body = calls[0].content.decode(errors="ignore")
    for field, value in [("ayah_id", "262"), ("word_start", "12"), ("word_end", "19"), ("part_index", "1")]:
        assert f'name="{field}"\r\n\r\n{value}' in body
    assert 'name="ayah_to"' not in body


async def test_client_rejected(mock_service):
    mock_service(lambda req: httpx.Response(400, json={"detail": "audio_empty"}))
    with pytest.raises(tc.TajweedRejected) as e:
        await tc.analyze(b"x", Segment(1))
    assert e.value.code == "audio_empty"


async def test_client_unavailable(mock_service):
    def boom(req):
        raise httpx.ConnectError("refused", request=req)

    mock_service(boom)
    with pytest.raises(tc.TajweedUnavailable):
        await tc.analyze(b"x", Segment(1))
    mock_service(lambda req: httpx.Response(503))
    with pytest.raises(tc.TajweedUnavailable):
        await tc.analyze(b"x", Segment(1))


def test_frontier_ignores_stray_hits():
    from bot.services.recite import frontier

    W = lambda st: {"status": st}  # noqa: E731
    # bitta so'z tashlandi, keyin o'qish davom etdi (5–6) — chegara oldinga siljiydi;
    # 10-so'z — uzilishdan keyingi yakka tasodifiy "eshitilgan", chegara emas
    words = [W("missing"), W("ok"), W("ok"), W("warning"), W("missing"), W("ok"), W("ok"), W("missing"),
             W("missing"), W("missing"), W("ok"), W("missing")]  # fmt: skip
    assert frontier(words) == 6
    assert frontier([W("missing")] * 3) is None
    assert frontier([W("ok")] * 4) == 3


@pytest.mark.parametrize(
    "s,exp",
    [("67", (67, None, None)), ("67:1-10", (67, 1, 10)), ("2:255", (2, 255, 255)), ("2 255", (2, 255, 255)),
     ("78:3 - 5", (78, 3, 5)), ("78:5-3", None), ("abc", None), ("", None)],
)  # fmt: skip
def test_parse_check(s, exp):
    assert rc.parse_check(s) == exp


async def test_client_long(mock_service):
    calls = mock_service(lambda req: httpx.Response(200, json={"score": 90, "words": [], "chunks": 3}))
    res = await tc.analyze_long(b"OggS", 5673, 5712)
    assert res["chunks"] == 3 and calls[0].url.path == "/analyze_long"
    body = calls[0].content.decode(errors="ignore")
    assert 'name="ayah_id"\r\n\r\n5673' in body and 'name="ayah_to"\r\n\r\n5712' in body
    mock_service(lambda req: httpx.Response(400, json={"detail": "audio_too_long"}))
    with pytest.raises(tc.TajweedRejected):
        await tc.analyze_long(b"x", 1, 7)
