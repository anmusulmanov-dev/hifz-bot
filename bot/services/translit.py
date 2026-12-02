"""Arabcha o'qilishni o'zbek lotin yozuviga o'girish (sof funksiya).

Kirish — quran-transcript fonetizatorining "Quran phonetic script" chiqishi (import paytida hisoblanadi).
Bu skriptda tajvid allaqachon qo'llangan: o'qilmaydigan harflar yo'q, idg'om/iqlob/ixfo yozilgan, oyat oxiri
vaqf shaklida. Shuning uchun Uthmani imlodan to'g'ridan-to'g'ri o'girishdan ancha aniq.

Qoidalar (o'zbek an'anaviy yozuviga yaqin):
- cho'ziq unli ikki harf bilan: aa, ii, uu (madd 4–6 ham "aa" — uzunlik audioda eshitiladi);
- og'ir harflardan (خ ص ض ط ظ غ ق, fatha/damma bilan ر, "Alloh" lafzi) keyin fatha → "o";
- shadda — qo'sh undosh (rr, ll); g'unna, ixfo, iqlob → n / m;
- so'z boshidagi unlisiz undosh oldingi so'zga chiziqcha bilan ulanadi: "Bismil-laahir-rohmaanir-rohiim".
"""

from __future__ import annotations

from itertools import groupby

CONS: dict[str, str] = {
    "ء": "ʼ", "ب": "b", "ت": "t", "ث": "s", "ج": "j", "ح": "h", "خ": "x", "د": "d", "ذ": "z",
    "ر": "r", "ز": "z", "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "ʼ",
    "غ": "gʻ", "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "و": "v", "ي": "y",
}  # fmt: skip
HEAVY = frozenset("خصضطظغق")
VOWELS = {"َ": "a", "ُ": "u", "ِ": "i"}
LONG = {"ا": "a", "ۥ": "u", "ۦ": "i"}
NASAL_MARK = {"ں": "n", "۾": "m"}  # ixfo, iqlob


def _word(word: str, prev_vowel: str | None) -> list[str]:
    """Bitta fonetik so'z → [birinchi unlisiz undosh (yoki ""), qolgan qism]."""
    runs = [(c, len(list(g))) for c, g in groupby(word)]
    out: list[str] = []
    head = ""
    last_vowel = prev_vowel
    heavy = False
    pos = 0  # joriy run'ning so'zdagi boshlanish indeksi
    for k, (c, n) in enumerate(runs):
        start, pos = pos, pos + n
        if c in CONS:
            nxt = runs[k + 1][0] if k + 1 < len(runs) else ""
            letter = CONS[c]
            if c in ("ء", "ع") and k == 0 and not out:
                letter = "" if c == "ء" else letter
            text = letter * min(n, 2)
            if (k == 0 and nxt in CONS and nxt != c and n == 1) or (k == 0 and n >= 2 and c not in ("ء", "ع")):
                # so'z boshida unlisiz: oldingi so'zga ulanadi (ٱل, idg'om, shamsiy harflar)
                head, text = letter, letter * (min(n, 2) - 1)
            out.append(text)
            # "Alloh" lafzi: لل + fatha + cho'ziq alif + ه; oldin fatha/damma (yoki boshlanish) bo'lsa og'ir
            rest = word[start + n :]
            is_allah = c == "ل" and n >= 2 and rest.startswith("َا") and rest.lstrip("َا").startswith("ه")
            heavy = (
                c in HEAVY or (c == "ر" and nxt in ("َ", "ُ", "ا")) or (is_allah and last_vowel in ("a", "o", "u", None))
            )
        elif c in VOWELS:
            v = VOWELS[c]
            if c == "َ" and heavy:
                v = "o"
            out.append(v * n)
            last_vowel = v
        elif c in LONG:
            v = LONG[c]
            if c == "ا" and heavy:
                v = "o"
            out.append(v)
            last_vowel = v
        elif c in NASAL_MARK:
            out.append(NASAL_MARK[c])
        # ڇ (qalqala), ـ ۪ ٲ ۜ ؙ va boshqa belgilar yozilmaydi
    return [head, "".join(out)]


def transliterate(phonetic: str) -> str:
    words = [w for w in phonetic.split() if w]
    pieces: list[str] = []
    prev_vowel: str | None = None
    for w in words:
        head, body = _word(w, prev_vowel)
        if head and pieces:
            pieces[-1] += head + "-"
            pieces.append(body)
        else:
            pieces.append(head + body)
        if body:
            prev_vowel = next((ch for ch in reversed(body) if ch in "aiou"), prev_vowel)
    text = " ".join(pieces).replace("- ", "-").replace(" -", "-")
    text = text.replace("-  ", "-").strip()
    # "x- y" ko'rinishini "x-y" ga
    out = []
    for part in text.split(" "):
        if out and out[-1].endswith("-"):
            out[-1] += part
        else:
            out.append(part)
    result = " ".join(p for p in out if p)
    i = next((k for k, ch in enumerate(result) if ch.isalpha() and ch.isascii()), None)
    return result if i is None else result[:i] + result[i].upper() + result[i + 1 :]
