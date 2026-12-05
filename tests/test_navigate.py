import pytest

from bot.services.navigate import parse_goto, surah_by_name


@pytest.mark.parametrize(
    "q,expected",
    [
        ("1:7", ("ayah", 1, 7)),
        ("2 255", ("ayah", 2, 255)),
        ("2.255", ("ayah", 2, 255)),
        ("2-255", ("ayah", 2, 255)),
        ("67", ("ayah", 67, 1)),
        ("Baqara 255", ("ayah", 2, 255)),
        ("baqara:255", ("ayah", 2, 255)),
        ("Al-Baqarah 255", ("ayah", 2, 255)),
        ("Oli Imron 5", ("ayah", 3, 5)),
        ("Mulk", ("ayah", 67, 1)),
        ("nabaʼ 3", ("ayah", 78, 3)),
        ("yasin 1", ("ayah", 36, 1)),
        ("Ixlos", ("ayah", 112, 1)),
        ("50-sahifa", ("page", 50, 0)),
        ("sahifa 50", ("page", 50, 0)),
        ("p 604", ("page", 604, 0)),
        ("30-pora", ("juz", 30, 0)),
        ("juz 1", ("juz", 1, 0)),
    ],
)
def test_parse_goto(q, expected):
    assert parse_goto(q) == expected


@pytest.mark.parametrize("q", ["", "115:1", "0:1", "605-sahifa", "31-pora", "xyzzy 5"])
def test_parse_goto_invalid(q):
    assert parse_goto(q) is None


def test_surah_by_name_fuzzy():
    assert surah_by_name("Baqaraa") == 2
    assert surah_by_name("Fotixa") == 1
    assert surah_by_name("") is None
