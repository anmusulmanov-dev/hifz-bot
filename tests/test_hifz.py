import datetime as dt
import random

from bot.services import hifz
from bot.services.monitor import FAIL_AFTER, Monitor, alert_text
from bot.services.similar import diff_words, find_similar, normalize, score

D = dt.date(2026, 12, 4)


def test_manzil_pages_requires_half_page():
    assert hifz.manzil_pages({1: 4, 2: 1, 3: 7}, {1: 7, 2: 8, 3: 7}) == [1, 3]


def test_manzil_today_rotates_and_wraps():
    pages = [580, 581, 582, 583]
    assert hifz.manzil_today(pages, 0, 2) == ([580, 581], 582, False)
    assert hifz.manzil_today(pages, 582, 3) == ([582, 583, 580], 581, True)
    assert hifz.manzil_today(pages, 999, 1) == ([580], 581, False)  # kursor oxiridan o'tib ketgan
    assert hifz.manzil_today(pages, 581, 10) == ([581, 582, 583, 580], 581, True)  # hammasi bir kunda
    assert hifz.manzil_today([], 0, 3) == ([], 0, False)
    assert hifz.manzil_today(pages, 580, 0) == ([], 580, False)


def test_sabqi_ids():
    learned = {5: D, 4: D - dt.timedelta(days=1), 3: D - dt.timedelta(days=7), 2: D - dt.timedelta(days=8)}
    assert hifz.sabqi_ids(learned, D, 7) == [3, 4]
    assert hifz.sabqi_ids(learned, D, 0) == []


def test_exam_questions():
    q = hifz.exam_questions([1, 2, 3, 3, 4], 3, random.Random(1))
    assert len(q) == 3 and len(set(q)) == 3 and set(q) <= {1, 2, 3, 4}
    assert sorted(hifz.exam_questions([1, 2], 5)) == [1, 2]


def test_achievements():
    st = hifz.Stats(learned=120, total_ayahs=6236, streak=8, recitations=1, perfect=10, manzil_cycles=0,
                    best_exam=95, surahs_done=[112], juz_done=[])  # fmt: skip
    got = hifz.earned(st)
    assert {
        "first_ayah",
        "ayah_10",
        "ayah_100",
        "streak_7",
        "first_recite",
        "perfect_10",
        "exam_90",
        "surah:112",
    } == got
    assert hifz.describe("surah:112", {112: "Ixlos"}).title == "«Ixlos» surasi toʻliq yodlandi"
    assert hifz.describe("juz:30").title == "30-pora toʻliq yodlandi"
    assert hifz.describe("streak_7").icon == "🔥"


def test_leaderboard_ties():
    rows = hifz.leaderboard([("A", 1, 0, 0), ("B", 0, 5, 0), ("C", 0, 0, 1), ("D", 1, 0, 0)])
    assert [(r["name"], r["points"], r["place"]) for r in rows] == [("A", 10, 1), ("B", 10, 1), ("D", 10, 1),
                                                                     ("C", 3, 4)]  # fmt: skip


# ── monitoring ──


def test_monitor_transitions():
    m = Monitor("tajweed")
    assert [m.check(False) for _ in range(FAIL_AFTER - 1)] == [None] * (FAIL_AFTER - 1)
    assert m.check(False) == "down"
    assert m.check(False) is None  # takror xabar yo'q
    assert m.check(True) == "up"
    assert m.check(True) is None
    assert "Tajvid servisi ishlamayapti" in alert_text("tajweed", "down")
    assert "qayta ishlayapti" in alert_text("bot", "up")


# ── o'xshash oyatlar ──


def test_normalize_and_score():
    assert normalize("أُولَٰٓئِكَ عَلَىٰ هُدًى") == ["اوليك", "علي", "هدي"]  # hamza shakllari bir xillashadi
    sc, run = score(["a", "b", "c", "d"], ["a", "b", "c", "e"])
    assert run == 3 and 0.7 < sc < 0.8


def test_find_similar_pairs_and_skips_short():
    ayahs = [
        (1, "ولا تقربوا الزنا انه كان فاحشة وساء سبيلا"),
        (2, "ولا تقربوا مال اليتيم الا بالتي هي احسن"),
        (3, "ولا تقربوا الزنا انه كان فاحشة ومقتا وساء سبيلا"),
        (4, "الم"),
        (5, "شيء آخر تماما لا علاقة له"),
    ]
    pairs = find_similar(ayahs)
    assert {(a, b) for a, b, _ in pairs} == {(1, 3), (3, 1)}
    assert all(0.6 <= s <= 1 for _, _, s in pairs)


def test_diff_words():
    da, db = diff_words(["ولا", "تقربوا", "الزنا"], ["ولا", "تقربوا", "مال"])
    assert da == [False, False, True] and db == [False, False, True]
