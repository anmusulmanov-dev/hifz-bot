import datetime as dt

import pytest

from bot.services import srs
from bot.services.srs import Card, new_card, pick_due, result_from_score, review

D0 = dt.date(2026, 12, 2)


def days(n: int) -> dt.date:
    return D0 + dt.timedelta(days=n)


def test_new_card_due_tomorrow():
    c = new_card(D0)
    assert c.status == "learning" and c.interval_days == 1 and c.due_date == days(1)
    assert c.ease == 2.5 and c.reps == 0 and c.lapses == 0


def test_ladder_1_3_7_then_formula():
    c = new_card(D0)
    c = review(c, "good", days(1))
    assert (c.interval_days, c.due_date, c.status) == (3, days(4), "review")
    c = review(c, "good", days(4))
    assert (c.interval_days, c.due_date) == (7, days(11))
    ease_before = c.ease
    c = review(c, "good", days(11))
    assert c.interval_days == round(7 * ease_before)
    assert c.ease == pytest.approx(ease_before + 0.05)


def test_good_formula_uses_current_ease():
    c = Card(interval_days=10, ease=2.0, reps=5)
    r = review(c, "good", D0)
    assert r.interval_days == 20 and r.ease == pytest.approx(2.05) and r.due_date == days(20)


def test_ease_capped_at_3():
    c = Card(interval_days=10, ease=2.98, reps=5)
    assert review(c, "good", D0).ease == 3.0


def test_hard():
    c = Card(interval_days=10, ease=2.5, reps=4)
    r = review(c, "hard", D0)
    assert r.interval_days == 12 and r.ease == pytest.approx(2.35) and r.reps == 4 and r.last_result == "hard"


def test_hard_min_interval_and_min_ease():
    c = Card(interval_days=1, ease=1.35, reps=0)
    r = review(c, "hard", D0)
    assert r.interval_days == 1 and r.ease == 1.3


def test_fail_resets():
    c = Card(interval_days=30, ease=2.5, reps=6, lapses=1, status="review")
    r = review(c, "fail", D0)
    assert r.interval_days == 1 and r.lapses == 2 and r.reps == 0
    assert r.ease == pytest.approx(2.3) and r.due_date == days(1) and r.status == "learning"


def test_fail_then_ladder_restarts():
    c = review(Card(interval_days=30, ease=2.5, reps=6), "fail", D0)
    assert review(c, "good", days(1)).interval_days == 3


def test_fail_ease_floor():
    assert review(Card(ease=1.4), "fail", D0).ease == 1.3


def test_mastered_at_60_and_stays_in_rotation():
    c = Card(interval_days=30, ease=2.5, reps=5)
    r = review(c, "good", D0)
    assert r.interval_days == 75 and r.status == "mastered" and r.due_date == days(75)
    # mastered ham takrorga chiqadi va fail bo'lsa qaytadi
    assert review(r, "fail", days(75)).status == "learning"


@pytest.mark.parametrize(
    "score,missing,expected",
    [
        (100, 0, "good"),
        (90, 0, "good"),
        (89, 0, "hard"),
        (70, 0, "hard"),
        (69, 0, "fail"),
        (95, 1, "fail"),
        (0, 0, "fail"),
    ],
)
def test_result_from_score(score, missing, expected):
    assert result_from_score(score, missing) == expected


def test_pick_due_orders_overdue_first_and_limits():
    items = [(days(0), "a"), (days(-5), "b"), (days(1), "future"), (days(-1), "c"), (days(-5), "d")]
    assert pick_due(items, D0, 10) == ["b", "d", "c", "a"]
    assert pick_due(items, D0, 2) == ["b", "d"]
    assert pick_due(items, D0, 0) == []


def test_constants_match_spec():
    assert srs.LADDER == (1, 3, 7)
    assert (srs.EASE_MIN, srs.EASE_MAX, srs.MASTERED_DAYS) == (1.3, 3.0, 60)
