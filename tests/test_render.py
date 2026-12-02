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
    assert any(abs(c[2] - 193) < 30 and c[0] < 80 for c in colours)  # madd ko'k rangi bor


def test_render_uncoloured_has_no_blue():
    (png,) = r.render(AYATUL_KURSI_START, None, colored=False)
    assert not any(c[2] > 150 and c[0] < 80 and c[1] < 120 for _, c in _img(png).getcolors(10**6))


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
