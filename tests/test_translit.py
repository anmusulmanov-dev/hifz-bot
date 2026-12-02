import pytest

from bot.services.translit import transliterate

# Kirish — quran-transcript fonetizatori chiqishi (import paytida yasaladi), haqiqiy namunalar


@pytest.mark.parametrize(
    "phonetic,expected",
    [
        ("بِسمِ للَااهِ ررَحمَاانِ ررَحِۦۦم", "Bismil-laahir-rohmaanir-rohiim"),
        ("ءَلحَمدُ لِللَااهِ رَببِ لعَاالَمِۦۦن", "Alhamdu lillaahi robbil-ʼaalamiin"),
        ("قُل هُوَ للَااهُ ءَحَدڇ", "Qul huval-loohu ahad"),
        ("ءَللَااهُ صصَمَد", "Alloohus-somad"),
        ("مِںںںشَررِ لوَسوَااسِ لخَننننَااس", "Minsharril-vasvaasil-xonnaas"),
    ],
)
def test_known_ayahs(phonetic, expected):
    assert transliterate(phonetic) == expected


def test_heavy_letters_give_o():
    out = transliterate("صِرَااطَ للَذِۦۦنَ")
    assert out.startswith("Siroo") and "-laziina" in out


def test_allah_light_after_kasra_heavy_after_fatha():
    assert transliterate("لِللَااهِ") == "Lillaahi"
    assert "loohu" in transliterate("هُوَ للَااهُ")


def test_ayn_and_capitalisation():
    out = transliterate("عَمممَ يَتَسَاا ءَلُۥۥن")
    assert out.startswith("ʼA")


def test_iqlab_and_ikhfa():
    assert transliterate("مِ۾۾۾بَعدِ") == "Mimbaʼdi"
    assert "n" in transliterate("مَںںںذَ")


def test_empty():
    assert transliterate("") == ""
