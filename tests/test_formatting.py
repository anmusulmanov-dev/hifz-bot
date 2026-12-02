import datetime as dt
import json
import re
from pathlib import Path

import pytest

from bot.handlers.common import parse_int, parse_time, parse_tz
from bot.i18n import LOCALES_DIR, load, t
from bot.scheduler.reminders import evening_due, morning_due
from bot.services.formatting import AyahView, ayah_card, ayah_range, pack, percent, review_card, streaks

D = dt.date(2026, 12, 2)


def view(**kw):
    base = dict(
        id=262,
        surah_id=2,
        surah_name="Al-Baqara",
        ayah_number=255,
        text_uthmani="ٱللَّهُ لَآ إِلَـٰهَ",
        words=["ٱللَّهُ", "لَآ", "إِلَـٰهَ", "إِلَّا", "هُوَ"],
        juz=3,
        page=42,
    )
    base.update(kw)
    return AyahView(**base)


def test_ayah_card_contains_parts():
    (msg,) = ayah_card(view(translation="Alloh <b>", transliteration="Alloohu"))
    assert "<b>Al-Baqara, 255</b>" in msg and "42-sahifa" in msg and "3-pora" in msg
    assert "<i>Alloohu</i>" in msg
    assert "Alloh &lt;b&gt;" in msg  # tarjima HTML-escape qilinadi


def test_ayah_card_without_translation():
    (msg,) = ayah_card(view())
    assert msg.count("\n\n") == 1


def test_long_card_is_split_under_limit():
    long_tr = " ".join(["soʻz"] * 2000)
    msgs = ayah_card(view(translation=long_tr, text_uthmani=" ".join(["كَلِمَةٌ"] * 400)))
    assert len(msgs) > 1 and all(len(m) <= 3900 for m in msgs)
    assert msgs[0].startswith("<b>Al-Baqara")
    for m in msgs:  # bo'lingan <b> bloklar yopilgan
        assert m.count("<b>") == m.count("</b>")


def test_pack_merges_small_blocks():
    assert pack(["a", "b"]) == ["a\n\nb"]
    assert pack(["a" * 10, "b" * 10], limit=15) == ["a" * 10, "b" * 10]


def test_review_card_shows_only_hint():
    txt = review_card(view(), 3, 12)
    assert "3/12" in txt and "ٱللَّهُ لَآ إِلَـٰهَ …" in txt and "إِلَّا" not in txt
    one = review_card(view(words=["طه"]), 1, 1)
    assert "طه" not in one


def test_ayah_range():
    names = {78: "An-Naba", 79: "An-Naziat"}
    assert ayah_range(names, [(78, 1), (78, 3)]) == "An-Naba 1–3"
    assert ayah_range(names, [(78, 5)]) == "An-Naba 5"
    assert ayah_range(names, [(78, 40), (79, 2)]) == "An-Naba 40 – An-Naziat 2"


def test_streaks():
    d = [D - dt.timedelta(days=i) for i in (0, 1, 2, 5, 6, 7, 8)]
    assert streaks(d, D) == (3, 4)
    # bugun hali mashq yo'q — kechagi streak saqlanadi
    assert streaks([D - dt.timedelta(days=1), D - dt.timedelta(days=2)], D) == (2, 2)
    assert streaks([D - dt.timedelta(days=2)], D) == (0, 1)
    assert streaks([], D) == (0, 0)


def test_percent():
    assert percent(0, 6236) == "0" and percent(37, 6236) == "0.6" and percent(6236, 6236) == "100"
    assert percent(1, 0) == "0"


@pytest.mark.parametrize(
    "s,expected",
    [
        ("05:30", dt.time(5, 30)),
        ("5:30", dt.time(5, 30)),
        ("0530", dt.time(5, 30)),
        ("21.00", dt.time(21, 0)),
        ("24:00", None),
        ("abc", None),
        ("", None),
    ],
)
def test_parse_time(s, expected):
    assert parse_time(s) == expected


def test_parse_tz_and_int():
    assert parse_tz("Asia/Tashkent") == "Asia/Tashkent"
    assert parse_tz("Mars/Olympus") is None and parse_tz("Tashkent") is None
    assert parse_int("7", 1, 50) == 7 and parse_int("0", 1, 50) is None and parse_int("x", 1, 50) is None


def _local(h, m, day=D):
    from zoneinfo import ZoneInfo

    return dt.datetime.combine(day, dt.time(h, m), tzinfo=ZoneInfo("Asia/Tashkent"))


def test_morning_due():
    six = dt.time(6, 0)
    assert not morning_due(_local(5, 59), six, None)
    assert morning_due(_local(6, 0), six, None)
    assert morning_due(_local(7, 30), six, D - dt.timedelta(days=1))  # kechikkan, lekin oyna ichida
    assert not morning_due(_local(6, 1), six, D)  # bugun yuborilgan
    assert not morning_due(_local(10, 0), six, None)  # 3 soatdan ko'p kechikdi


def test_evening_due():
    assert evening_due(_local(21, 0), 21, None, active_today=False)
    assert not evening_due(_local(21, 0), 21, None, active_today=True)
    assert not evening_due(_local(20, 59), 21, None, active_today=False)
    assert not evening_due(_local(22, 0), 21, D, active_today=False)


# ── Matnlar ──

USED_KEY = re.compile(r"""\bt\(\s*(?:f?["'])([a-z_.]+)(?:\{[^}]*\})?["']""")


def test_all_used_keys_exist():
    data = load("uz")
    used = set()
    dyn = set()
    for path in Path("bot").rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        for m in re.finditer(r"""\bt\(\s*(f?)(["'])([^"']+)\2""", src):
            (dyn if m.group(1) else used).add(m.group(3))
    missing = sorted(k for k in used if k not in data and not k.endswith("."))  # "dir." + qiymat — pastda
    assert not missing, missing
    # dinamik kalitlar: tr.{latn,cyrl,none}, dir.{..}, settings.{field}
    for k in ["tr.latn", "tr.cyrl", "tr.none", "dir.backward", "dir.forward"]:
        assert k in data
    for f in ["daily", "reciter", "time", "tz", "translation", "translit", "repeat", "limit", "direction", "reset"]:
        assert f"settings.{f}" in data


def test_locale_is_valid_latin_uzbek_json():
    raw = json.loads((LOCALES_DIR / "uz.json").read_text(encoding="utf-8"))
    assert raw and all(isinstance(v, str | list) for v in raw.values())
    text = json.dumps(raw, ensure_ascii=False)
    assert not re.search(r"[А-Яа-яЁёЎўҚқҒғҲҳ]", text)  # interfeys lotinda


def test_t_formats_and_falls_back():
    assert t("today.summary", new=3, reviews=12).startswith("📅 Bugun: <b>3</b>")
    assert t("no.such.key") == "no.such.key"
