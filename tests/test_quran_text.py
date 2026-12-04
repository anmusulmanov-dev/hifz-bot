from bot.services import quran_text as qt

BISM = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ"
B = BISM.split()


def test_parse_tanzil_skips_comments():
    lines = ["1|1|" + BISM, "", "# copyright", "2|1|" + BISM + " الٓمٓ\n"]
    out = qt.parse_tanzil(lines)
    assert [(a.surah, a.ayah) for a in out] == [(1, 1), (2, 1)]
    assert out[1].text.endswith("الٓمٓ")


def test_bismillah_stripped_except_fatiha_and_tawba():
    assert qt.split_words(2, 1, BISM + " الٓمٓ", B)[0] == ["الٓمٓ"]
    assert qt.split_words(1, 1, BISM, B)[0] == B
    assert qt.split_words(9, 1, "بَرَآءَةٌ مِّنَ", B)[0] == ["بَرَآءَةٌ", "مِّنَ"]
    # 2-oyat basmala bilan boshlanmaydi
    assert qt.split_words(27, 30, "إِنَّهُۥ مِن سُلَيْمَـٰنَ وَإِنَّهُۥ " + BISM, B)[0][-4:] == B


def test_marks_removed_and_stops_recorded():
    words, stops = qt.split_words(2, 2, "ذَٰلِكَ ٱلْكِتَـٰبُ لَا رَيْبَ ۛ فِيهِ ۛ هُدًى لِّلْمُتَّقِينَ", B)
    assert words == ["ذَٰلِكَ", "ٱلْكِتَـٰبُ", "لَا", "رَيْبَ", "فِيهِ", "هُدًى", "لِّلْمُتَّقِينَ"]
    assert stops == []  # ۛ (mu'anaqa) — bo'lak chegarasi emas
    words, stops = qt.split_words(2, 5, "a b ۚ c d ۖ e ۩", B)
    assert words == ["a", "b", "c", "d", "e"] and stops == [2, 4]


def test_is_mark():
    assert qt.is_mark("ۚ") and qt.is_mark("۩") and not qt.is_mark("لَا") and not qt.is_mark("")


def test_make_parts_short_ayah_is_none():
    assert qt.make_parts(12, [3, 6]) is None


def _check(parts, n, max_words=qt.PART_MAX_WORDS):
    assert parts[0][0] == 0 and parts[-1][1] == n
    assert all(a < b for a, b in parts)
    assert all(parts[i][1] == parts[i + 1][0] for i in range(len(parts) - 1))
    assert all(b - a <= max_words + qt.PART_MIN_WORDS // 2 for a, b in parts)


def test_make_parts_uses_stop_marks():
    # Oyatul-kursi: 50 so'z, to'xtash belgilari
    stops = [7, 12, 19, 26, 32, 38, 44]
    parts = qt.make_parts(50, stops)
    _check(parts, 50)
    assert all(a in [0, *stops] for a, _ in parts)


def test_make_parts_without_marks_splits_evenly():
    parts = qt.make_parts(30, [])
    _check(parts, 30)
    assert len(parts) == 3


def test_make_parts_tiny_tail_merged():
    parts = qt.make_parts(14, [12])
    assert parts is None or parts[-1][1] - parts[-1][0] >= qt.PART_MIN_WORDS


def test_locate():
    starts = [(1, 1), (2, 142), (2, 253)]
    assert qt.locate(starts, 1, 7) == 1
    assert qt.locate(starts, 2, 141) == 1
    assert qt.locate(starts, 2, 142) == 2
    assert qt.locate(starts, 3, 1) == 3


def test_parse_meta():
    xml = """<quran><suras><sura index="1" ayas="7" start="0" name="الفاتحة" tname="Al-Faatiha"
    ename="The Opening" type="Meccan" order="5" rukus="1"/></suras>
    <juzs><juz index="1" sura="1" aya="1"/></juzs><hizbs><quarter index="1" sura="1" aya="1"/></hizbs>
    <pages><page index="1" sura="1" aya="1"/><page index="2" sura="2" aya="1"/></pages></quran>"""
    m = qt.parse_meta(xml)
    assert m.surahs[0].tname == "Al-Faatiha" and m.surahs[0].ayas == 7 and m.surahs[0].type == "Meccan"
    assert m.page_starts == [(1, 1), (2, 1)] and m.juz_starts == [(1, 1)] and m.quarter_starts == [(1, 1)]


def test_clean_translation_latin():
    raw = 'Hamd olamlarning Robbi — Allohgadir.<sup foot_note="170569">1</sup> bo`lgan g`alaba o\'z'
    assert qt.clean_translation(raw, latin=True) == "Hamd olamlarning Robbi — Allohgadir. boʻlgan gʻalaba oʻz"


def test_clean_translation_cyrillic():
    raw = "Жазо куни­ эгаси. <sup foot_note=144868>1</sup> &quot;x&quot;"
    assert qt.clean_translation(raw, latin=False) == 'Жазо куни эгаси. "x"'


def test_simple_text():
    assert qt.simple_text("ٱلْحَمْدُ لِلَّهِ") == "الحمد لله"


def test_uzbek_surah_names():
    from bot.texts.surah_names_uz import SURAH_NAMES_UZ, surah_name_uz

    assert len(SURAH_NAMES_UZ) == 114 and len(set(SURAH_NAMES_UZ)) == 114
    assert (surah_name_uz(1), surah_name_uz(2), surah_name_uz(78), surah_name_uz(114)) == (
        "Fotiha",
        "Baqara",
        "Nabaʼ",
        "Nos",
    )
    assert all("'" not in n and "`" not in n for n in SURAH_NAMES_UZ)  # oʻ/gʻ va ʼ to'g'ri belgilarda
