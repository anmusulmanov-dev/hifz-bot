"""Oyatni katta, tajvid ranglari bilan rasm (PNG) qilib chizish.

Telegram matnida shrift o'lchami va rangini boshqarib bo'lmaydi, shuning uchun arabcha matn rasm sifatida yuboriladi.
- Matn: quran.com `text_uthmani_tajweed` (har qoida `<tajweed class=...>` bilan belgilangan); bo'lmasa Tanzil matni.
- Shakllantirish: HarfBuzz (arab harflarining ulanishi, harakatlar joylashuvi) — butun so'z bir marta shakllanadi,
  har glif o'z harfining (cluster) qoidasi rangida chiziladi, shuning uchun rang chegarasida ulanish buzilmaydi.
- Chizish: FreeType + Pillow. Shrift: Amiri Quran (SIL OFL 1.1), bot/assets/fonts.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FONT_PATH = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "AmiriQuran-Regular.ttf"

# Tajvid ranglari — o'zbek mus'haflaridagi sxema (cho'zish uzunligi qizildan sariqqacha):
#   to'q qizil — 6 harakat lozim; qizil — 4/5 vojib; to'q sariq — 2/4/6 joiz; sariq — 2 (tabiiy);
#   yashil — ixfo, g'unna (iqlob ham ixfo); kulrang — idg'om va o'qilmaydigan harflar;
#   to'q ko'k — tafxim (yo'g'on harflar); och ko'k — qalqala.
LOZIM = (178, 0, 0)
VOJIB = (240, 20, 20)
JOIZ = (255, 125, 0)
TABIIY = (204, 150, 0)
GUNNA = (16, 150, 16)
GREY = (150, 150, 150)
TAFXIM = (60, 60, 225)
QALQALA = (25, 160, 235)

COLORS: dict[str, tuple[int, int, int]] = {
    "madda_necessary": LOZIM,
    "madda_obligatory": VOJIB,
    "madda_permissible": JOIZ,
    "madda_normal": TABIIY,
    "ikhafa": GUNNA,
    "ikhafa_shafawi": GUNNA,
    "ghunnah": GUNNA,
    "iqlab": GUNNA,
    "idgham_ghunnah": GREY,
    "idgham_wo_ghunnah": GREY,
    "idgham_shafawi": GREY,
    "idgham_mutajanisayn": GREY,
    "idgham_mutaqaribayn": GREY,
    "ham_wasl": GREY,
    "laam_shamsiyah": GREY,
    "slnt": GREY,
    "tafxim": TAFXIM,
    "qalaqah": QALQALA,
}
TEXT = (26, 26, 26)
BACKGROUND = (255, 253, 245)
MARKER = (120, 100, 60)

# afsona (o'zbekcha)
LEGEND: list[tuple[str, str]] = [
    ("🟥", "6 harakat choʻzish lozim"),
    ("🔴", "4–5 harakat choʻzish vojib"),
    ("🟠", "2, 4, 6 harakat choʻzish joiz"),
    ("🟡", "2 harakat choʻziladi"),
    ("🟢", "Ixfo va gʻunna oʻrinlari (2 harakat)"),
    ("⚪", "Idgʻom oʻrinlari va oʻqilmaydigan harflar"),
    ("🔵", "Tafxim — yoʻgʻon oʻqiladigan harflar"),
    ("🩵", "Qalqala — tebratib oʻqiladigan harflar"),
]

# Tafxim: quran.com belgilarida yo'q — matndan hisoblanadi
HEAVY = frozenset("خصضغطقظ")
RA = "ر"
FATHA_DAMMA = frozenset("ًٌَُ")  # fatha, fathatan, damma, dammatan
KASRA = frozenset("ٍِ")
SUKUN = frozenset("ْۡ")
SHADDA = "ّ"
MARKS = frozenset(chr(c) for c in range(0x064B, 0x0660)) | frozenset("ٰۡۢۥۦ۪ۭٓ")


def _is_letter(ch: str) -> bool:
    return "ء" <= ch <= "ي" or ch in "ٱیے"


def add_tafxim(chars: list[tuple[str, str | None]]) -> list[tuple[str, str | None]]:
    """Belgilanmagan yo'g'on harflarga (va ularning harakatlariga) "tafxim" klassini berish.

    - خ ص ض غ ط ق ظ — har doim (qalqala bilan belgilangan ق/ط o'z rangida qoladi);
    - ر — fatha/damma bilan, yoki sukunli bo'lib oldingi harakat fatha/damma bo'lsa;
    - "Alloh" lafzidagi lom (لّ + ه) — oldingi harakat fatha/damma bo'lsa yoki gap boshida.
    Harakatsiz (o'qilmaydigan) harflar oldingi harakatni o'zgartirmaydi.
    """
    out = list(chars)
    n = len(out)
    # harflar va ularning harakatlari: (boshi, oxiri)
    letters: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if not _is_letter(out[i][0]):
            i += 1
            continue
        j = i + 1
        while j < n and out[j][0] in MARKS:
            j += 1
        letters.append((i, j))
        i = j
    prev_vowel: str | None = None  # None — gap boshi
    for k, (i, j) in enumerate(letters):
        ch, cls = out[i]
        marks = {c for c, _ in out[i + 1 : j]}
        heavy = ch in HEAVY or (
            ch == RA and (bool(marks & FATHA_DAMMA) or (bool(marks & SUKUN) and prev_vowel == "fd"))
        )
        if ch == "ل" and SHADDA in marks and 0 < k < len(letters) - 1:
            before, after = out[letters[k - 1][0]][0], out[letters[k + 1][0]][0]
            if before == "ل" and after == "ه" and prev_vowel in (None, "fd"):
                heavy = True
        if heavy and cls is None:
            for m in range(i, j):
                if out[m][1] is None:
                    out[m] = (out[m][0], "tafxim")
        if marks & FATHA_DAMMA:
            prev_vowel = "fd"
        elif marks & KASRA:
            prev_vowel = "k"
    return out


_TOKEN = re.compile(r"<(/?)([a-z]+)(?:\s+class=([a-z_]+))?[^>]*>")
ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
NORMALIZE = {"ٲ": "ٰ"}
DROP = {"‌", "<", ">"}  # ZWNJ va manbadagi buzuq teg qoldiqlari (masalan 32:3)


def parse_tajweed(markup: str) -> list[tuple[str, str | None]]:
    """'ل<tajweed class=madda_obligatory>َآ</tajweed>' → [('ل', None), ('َ', 'madda_obligatory'), ('آ', ...)].
    Teglar ichma-ich bo'lishi mumkin (madd ichida o'qilmaydigan alif) — eng ichki qoida rangi olinadi.
    Oyat raqami (<span class=end>) tashlanadi — uni rasm o'zi qo'shadi."""
    out: list[tuple[str, str | None]] = []
    stack: list[str | None] = []  # ochiq teglar: tajvid klassi yoki None (span va boshqalar)
    skip = 0  # <span class=end> ichida
    pos = 0
    for m in _TOKEN.finditer(markup):
        text = markup[pos : m.start()]
        if text and not skip:
            cls = next((c for c in reversed(stack) if c), None)
            out.extend((ch, cls) for ch in text)
        pos = m.end()
        closing, name, attr = m.group(1), m.group(2), m.group(3)
        if closing:
            if stack:
                stack.pop()
            if name == "span" and skip:
                skip -= 1
        else:
            stack.append(attr if name == "tajweed" else None)
            if name == "span" and attr == "end":
                skip += 1
    if not skip:
        cls = next((c for c in reversed(stack) if c), None)
        out.extend((ch, cls) for ch in markup[pos:])
    # normallashtirish: ZWNJ vaqf belgisini so'zdan ajratib, uni "uchib yuradigan" qiladi — olib tashlanadi;
    # U+0672 (quran.com/KFGQPC imlosidagi tik alif) Amiri shriftida yo'q — Tanzil'dagi U+0670 bilan bir xil o'qiladi
    out = [(NORMALIZE.get(c, c), cls) for c, cls in out if c not in DROP]
    # bosh/oxiridagi bo'sh joylar
    while out and out[-1][0].isspace():
        out.pop()
    while out and out[0][0].isspace():
        out.pop(0)
    return out


def split_words(chars: list[tuple[str, str | None]]) -> list[list[tuple[str, str | None]]]:
    words: list[list[tuple[str, str | None]]] = []
    cur: list[tuple[str, str | None]] = []
    for c, cls in chars:
        if c == " ":
            if cur:
                words.append(cur)
                cur = []
        else:
            cur.append((c, cls))
    if cur:
        words.append(cur)
    return words


@dataclass
class _Glyph:
    gid: int
    x: float  # so'z boshidan (chapdan) px
    dx: float
    dy: float
    color: tuple[int, int, int]
    size: int = 0  # shrift o'lchami (oyat raqami kichikroq)


@dataclass
class _Word:
    glyphs: list[_Glyph]
    width: float


@lru_cache(maxsize=4)
def _fonts(size: int):  # type: ignore[no-untyped-def]
    import freetype
    import uharfbuzz as hb

    data = FONT_PATH.read_bytes()
    hb_font = hb.Font(hb.Face(hb.Blob(data)))
    hb_font.scale = (size * 64, size * 64)
    ft = freetype.Face(str(FONT_PATH))
    ft.set_char_size(size * 64)
    return hb_font, ft


def _shape(
    word: list[tuple[str, str | None]], size: int, color_of: dict[str, tuple[int, int, int]], direction: str = "rtl"
) -> _Word:
    import uharfbuzz as hb

    hb_font, _ = _fonts(size)
    buf = hb.Buffer()
    buf.add_codepoints([ord(c) for c, _ in word])
    buf.direction, buf.script, buf.language = direction, "Arab", "ar"
    buf.cluster_level = hb.BufferClusterLevel.MONOTONE_CHARACTERS
    hb.shape(hb_font, buf, {})
    glyphs: list[_Glyph] = []
    x = 0.0
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions, strict=True):
        cls = word[info.cluster][1] if info.cluster < len(word) else None
        color = color_of.get(cls, TEXT) if cls else TEXT
        glyphs.append(_Glyph(info.codepoint, x, pos.x_offset / 64, pos.y_offset / 64, color, size))
        x += pos.x_advance / 64
    return _Word(glyphs, x)


def _bbox(g: _Glyph) -> tuple[float, float, float, float]:
    """Glifning (chap, yuqori, kenglik, balandlik) — baseline'ga nisbatan px."""
    import freetype

    _, ft = _fonts(g.size)
    ft.load_glyph(g.gid, freetype.FT_LOAD_DEFAULT)
    m = ft.glyph.metrics
    return m.horiBearingX / 64, m.horiBearingY / 64, m.width / 64, m.height / 64


def _marker(number: int, size: int) -> _Word:
    """Oyat oxiri belgisi ۝ va uning ichida o'rtalangan arabcha raqam."""
    orn = _shape([("۝", None)], size, {})
    for g in orn.glyphs:
        g.color = MARKER
    # raqamlar chapdan o'ngga yoziladi (255 → ٢٥٥)
    digits = _shape([(c, None) for c in str(number).translate(ARABIC_DIGITS)], int(size * 0.5), {}, "ltr")
    ox, otop, ow, oh = _bbox(orn.glyphs[0])
    tops = [_bbox(g) for g in digits.glyphs]
    dtop = max(b[1] for b in tops)
    dbottom = min(b[1] - b[3] for b in tops)
    cx = ox + ow / 2 - digits.width / 2
    cy = (otop - oh / 2) - (dtop + dbottom) / 2  # ornament markazi = raqamlar markazi
    for g in digits.glyphs:
        g.x += cx
        g.dy += cy
        g.color = MARKER
    return _Word(orn.glyphs + digits.glyphs, max(orn.width, cx + digits.width))


def render(
    markup: str,
    number: int | None = None,
    *,
    width: int = 1080,
    size: int = 58,
    colored: bool = True,
    max_lines: int = 14,
) -> list[bytes]:
    """Oyat → PNG(lar). Juda uzun oyat bir necha rasmga bo'linadi (har biri ≤ max_lines qator)."""
    from PIL import Image

    _fonts(size)
    color_of = COLORS if colored else {}
    words = [
        _shape(w, size, color_of)
        for w in split_words(add_tafxim(parse_tajweed(markup)) if colored else parse_tajweed(markup))
    ]
    if number is not None:
        words.append(_marker(number, size))

    margin = int(size * 0.9)
    space = size * 0.32
    usable = width - 2 * margin
    lines: list[list[_Word]] = []
    cur: list[_Word] = []
    cur_w = 0.0
    for w in words:
        need = w.width + (space if cur else 0)
        if cur and cur_w + need > usable:
            lines.append(cur)
            cur, cur_w = [], 0.0
            need = w.width
        cur.append(w)
        cur_w += need
    if cur:
        lines.append(cur)

    line_h = int(size * 2.25)
    pages = [lines[i : i + max_lines] for i in range(0, len(lines), max_lines)] or [[]]
    out = []
    for page in pages:
        height = line_h * len(page) + int(size * 1.1)
        img = Image.new("RGB", (width, height), BACKGROUND)
        for li, line in enumerate(page):
            baseline = int(size * 0.55) + line_h * li + int(size * 1.35)
            line_w = sum(w.width for w in line) + space * (len(line) - 1)
            # o'ngdan chapga; agar qator to'liq bo'lmasa — o'ngga tekislangan
            x_right = width - margin if len(line) > 1 or line_w > usable * 0.5 else (width + line_w) / 2
            for w in line:
                x_left = x_right - w.width
                for g in w.glyphs:
                    _draw_glyph(img, _fonts(g.size or size)[1], g, x_left, baseline)
                x_right = x_left - space
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        out.append(buf.getvalue())
    return out


def _draw_glyph(img, ft, g: _Glyph, x_left: float, baseline: int) -> None:  # type: ignore[no-untyped-def]
    import freetype
    from PIL import Image

    ft.load_glyph(g.gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_NORMAL)
    bm = ft.glyph.bitmap
    if bm.width == 0 or bm.rows == 0:
        return
    mask = Image.frombytes("L", (bm.width, bm.rows), bytes(bm.buffer), "raw", "L", bm.pitch)
    x = round(x_left + g.x + g.dx + ft.glyph.bitmap_left)
    y = round(baseline - g.dy - ft.glyph.bitmap_top)
    img.paste(Image.new("RGB", mask.size, g.color), (x, y), mask)
