import io

import pytest

from bot.services import render as r

PIL = pytest.importorskip("PIL")
pytest.importorskip("uharfbuzz")
pytest.importorskip("freetype")
from PIL import Image  # noqa: E402

AYATUL_KURSI_START = (
    "ٱللَّهُ ل<tajweed class=madda_obligatory>َآ</tajweed> إِلَ<tajweed class=madda_normal>ـٰ</tajweed>هَ "
    "إِلَّا هُوَ <tajweed class=ham_wasl>ٱ</tajweed>لْقَيُّومُ‌ۚ و<tajweed class=madda_normal>َٲ</tajweed>تِ "
    "<span class=end>٢٥٥</span>"
)


def test_parse_tajweed_classes_and_normalisation():
    chars = r.parse_tajweed(AYATUL_KURSI_START)
    text = "".join(c for c, _ in chars)
    assert "‌" not in text  # ZWNJ olib tashlandi — vaqf belgisi so'zga yopishadi
    assert "ٲ" not in text and "ٰ" in text  # ٲ → ٰ
    assert "٢٥٥" not in text  # oyat raqami rasm tomonidan chiziladi
    assert ("آ", "madda_obligatory") in chars and ("ٱ", "ham_wasl") in chars
    assert chars[0] == ("ٱ", None)


def test_split_words():
    words = r.split_words(r.parse_tajweed("ab <tajweed class=x>c</tajweed>d  e"))
    assert ["".join(c for c, _ in w) for w in words] == ["ab", "cd", "e"]
    assert words[1][0] == ("c", "x")


def test_every_quran_class_has_a_colour():
    classes = {
        "ghunnah", "ham_wasl", "idgham_ghunnah", "idgham_mutajanisayn", "idgham_shafawi", "idgham_wo_ghunnah",
        "ikhafa", "ikhafa_shafawi", "iqlab", "laam_shamsiyah", "madda_necessary", "madda_normal",
        "madda_obligatory", "madda_permissible", "qalaqah", "slnt",
    }  # fmt: skip
    assert classes <= set(r.COLORS)


def _img(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png)).convert("RGB")


def test_render_png_size_and_colours():
    (png,) = r.render(AYATUL_KURSI_START, 255, width=1080, size=58)
    img = _img(png)
    assert img.width == 1080 and 150 < img.height < 400
    colours = {c for _, c in img.getcolors(10**6)}
    assert r.BACKGROUND in colours
    assert any(abs(c[0] - 240) < 30 and c[1] < 80 and c[2] < 80 for c in colours)  # vojib madd (qizil) bor


def test_render_uncoloured_has_no_blue():
    (png,) = r.render(AYATUL_KURSI_START, None, colored=False)
    assert not any(c[0] > 200 and c[1] < 80 and c[2] < 80 for _, c in _img(png).getcolors(10**6))


def test_long_text_is_split_into_pages():
    pngs = r.render(" ".join(["كَلِمَةٌ"] * 300), 1, max_lines=5)
    assert len(pngs) > 1
    assert all(_img(p).height < 5 * 58 * 2.3 + 200 for p in pngs)


def test_legend():
    assert len(r.LEGEND) >= 6 and all(icon and name for icon, name in r.LEGEND)


def test_nested_tags_take_innermost_class():
    chars = r.parse_tajweed("تَرْتَابُ<tajweed class=madda_normal>ُو<tajweed class=slnt>ا</tajweed></tajweed> إِلَّا")
    text = "".join(c for c, _ in chars)
    assert "<" not in text and "tajweed" not in text
    assert ("و", "madda_normal") in chars and ("ا", "slnt") in chars
    assert chars[-1] == ("ا", None)


def test_tafxim_heavy_letters_and_ra():
    # ٱلصِّرَٰطَ: ص — doim yo'g'on; رَ (fatha) — yo'g'on; ط — yo'g'on
    chars = r.add_tafxim(r.parse_tajweed("ٱل<tajweed class=laam_shamsiyah>ص</tajweed>ِّرَٰطَ"))
    cls = {c: k for c, k in chars if c in "صرط"}
    assert cls["ر"] == "tafxim" and cls["ط"] == "tafxim"
    assert cls["ص"] == "laam_shamsiyah"  # mavjud belgi o'zgarmaydi
    # رِ (kasra) — ingichka
    assert ("ر", None) in r.add_tafxim(r.parse_tajweed("رِجَالٌ"))
    # sukunli ر oldidan fatha bo'lsa — yo'g'on (مَرْيَم), kasra bo'lsa — ingichka (فِرْعَوْن)
    assert ("ر", "tafxim") in r.add_tafxim(r.parse_tajweed("مَرْيَمَ"))
    assert ("ر", None) in r.add_tafxim(r.parse_tajweed("فِرْعَوْنَ"))
    # qalqala bilan belgilangan ق o'z rangida
    assert ("ق", "qalaqah") in r.add_tafxim(r.parse_tajweed("ٱلْفَلَ<tajweed class=qalaqah>ق</tajweed>ِ"))


def test_palette_groups():
    assert r.COLORS["madda_necessary"] == r.LOZIM and r.COLORS["madda_obligatory"] == r.VOJIB
    assert r.COLORS["madda_permissible"] == r.JOIZ and r.COLORS["madda_normal"] == r.TABIIY
    assert r.COLORS["ikhafa"] == r.COLORS["ghunnah"] == r.COLORS["iqlab"] == r.GUNNA
    assert r.COLORS["idgham_ghunnah"] == r.COLORS["slnt"] == r.GREY
    assert r.COLORS["tafxim"] == r.TAFXIM and r.COLORS["qalaqah"] == r.QALQALA
    assert len(r.LEGEND) == 8


def test_tafxim_allah_lam():
    heavy = [c for c, k in r.add_tafxim(r.parse_tajweed("هُوَ ٱللَّهُ")) if k == "tafxim"]
    assert "ل" in heavy  # fathadan keyin — yo'g'on
    assert ("ل", "tafxim") not in r.add_tafxim(r.parse_tajweed("بِسْمِ ٱللَّهِ"))  # kasradan keyin — ingichka
    assert "ل" in [c for c, k in r.add_tafxim(r.parse_tajweed("ٱللَّهُ لَآ")) if k == "tafxim"]  # gap boshi
