import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from bot.services.stats import (
    TaskSpec,
    active_in_last,
    activity_bar,
    parse_task,
    rule_totals,
    top_errors,
    week_summary,
    weekly_due,
)

TODAY = dt.date(2026, 12, 2)  # chorshanba
SUNDAY = dt.date(2026, 12, 6)


def test_rule_totals_skip_missing_words():
    totals = rule_totals([{"gunna": 2, "soz_tushgan": 5}, None, {"gunna": 1, "qalqala": 4}, {}])
    assert totals == {"gunna": 3, "qalqala": 4}


def test_top_errors_order_and_limit():
    data = [{"gunna": 14, "ikhfo": 3}, {"qalqala": 5, "madd_tabiiy": 5}, {"ikhfo": 1}]
    assert top_errors(data, 3) == [("gunna", 14), ("madd_tabiiy", 5), ("qalqala", 5)]
    assert top_errors([], 3) == []


def test_activity():
    days = [TODAY, TODAY - dt.timedelta(days=2), TODAY - dt.timedelta(days=10)]
    flags = active_in_last(days, TODAY, 7)
    assert flags == [False, False, False, False, True, False, True]
    assert activity_bar(flags) == "⬜⬜⬜⬜🟩⬜🟩"


def _at(day, h, m=0):
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=ZoneInfo("Asia/Tashkent"))


def test_weekly_due():
    assert weekly_due(_at(SUNDAY, 20), None)
    assert weekly_due(_at(SUNDAY, 22, 59), SUNDAY - dt.timedelta(days=7))
    assert not weekly_due(_at(SUNDAY, 19, 59), None)
    assert not weekly_due(_at(SUNDAY, 23, 0), None)  # 3 soatlik oynadan tashqarida
    assert not weekly_due(_at(SUNDAY, 21), SUNDAY)  # bugun yuborilgan
    assert not weekly_due(_at(TODAY, 20), None)  # yakshanba emas


def test_week_summary():
    w = week_summary([(3, 10, 2), (0, 5, 0), (2, 0, 1)], [80, 90, 100], 3)
    assert (w.new, w.reviews, w.recitations, w.avg_score, w.active_days) == (5, 15, 3, 90, 3)
    assert week_summary([], [], 0).avg_score is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("67:1-10", TaskSpec(67, 1, 10, TODAY + dt.timedelta(days=1), None)),
        ("67:1–10 05.12", TaskSpec(67, 1, 10, dt.date(2026, 12, 5), None)),
        ("67:5", TaskSpec(67, 5, 5, TODAY + dt.timedelta(days=1), None)),
        ("67 : 1 - 3 10.12 yoddan aytib bering", TaskSpec(67, 1, 3, dt.date(2026, 12, 10), "yoddan aytib bering")),
        ("1:1-7 01.01", TaskSpec(1, 1, 7, dt.date(2027, 1, 1), None)),  # o'tgan sana → keyingi yil
    ],
)
def test_parse_task(text, expected):
    assert parse_task(text, TODAY) == expected


@pytest.mark.parametrize("text", ["", "Mulk 1-10", "67:10-1", "115:1", "67:1-10 31.02", "0:1"])
def test_parse_task_invalid(text):
    assert parse_task(text, TODAY) is None
