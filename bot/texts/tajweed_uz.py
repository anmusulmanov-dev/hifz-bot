"""Tajvid qoidalari: o'zbekcha nomlar, izoh shablonlari va qisqa tushuntirishlar (ℹ️).

Kalitlar tajvid servisi qaytaradigan `rule` / `kind` qiymatlari (tajweed_service/NOTES.md).
Model xato qilishi mumkin, shuning uchun lahn xafiy (tajvid) izohlari "ehtimol" ohangida yoziladi.
"""

from __future__ import annotations

from typing import Any

MADD_NAMES: dict[str, str] = {
    "madd_tabiiy": "tabiiy madd",
    "madd_munfasil": "munfasil madd",
    "madd_muttasil": "muttasil madd",
    "madd_muttasil_waqf": "muttasil madd (vaqfda)",
    "madd_lozim": "lozim madd",
    "madd_oriz": "oriz madd (vaqf oldidan)",
    "madd_lin": "lin madd",
    "madd_badal": "badal madd",
    "madd_lin_hamza": "lin madd (hamzadan oldin)",
}

RULE_NAMES: dict[str, str] = {
    **{k: v[0].upper() + v[1:] for k, v in MADD_NAMES.items()},
    "gunna": "Gʻunna",
    "ikhfo": "Ixfo",
    "iqlob": "Iqlob",
    "idgom": "Idgʻom",
    "qalqala": "Qalqala",
    "shadda": "Shadda",
    "harakat": "Harakat",
    "harf": "Harf",
    "tushgan_tovush": "Tushib qolgan tovush",
    "ortiqcha_tovush": "Ortiqcha tovush",
    "ortiqcha_madd": "Ortiqcha madd",
    "soz_tushgan": "Tushib qolgan soʻz",
}

# ℹ️ — 2–3 jumla (Telegram alert: ≤ 200 belgi)
EXPLAIN: dict[str, str] = {
    "madd_tabiiy": "Tabiiy madd: choʻziq unli (ا و ي) 2 harakat choʻziladi — ortiq ham, kam ham emas.",
    "madd_munfasil": "Munfasil madd: choʻziq unlidan keyin keyingi soʻz hamza bilan boshlansa. "
    "Hafsda 2, 4 yoki 5 harakat; tanlangan uzunlik butun qiroatda bir xil boʻlsin.",
    "madd_muttasil": "Muttasil madd: choʻziq unlidan keyin hamza shu soʻzning oʻzida kelsa. "
    "4–5 harakat (vaqfda 6 gacha) choʻziladi.",
    "madd_muttasil_waqf": "Muttasil madd vaqfda: soʻz oxirida toʻxtalganda 4–6 harakat choʻziladi.",
    "madd_lozim": "Lozim madd: choʻziq unlidan keyin doimiy sukun yoki shadda kelsa (masalan ٱلضَّآلِّينَ). "
    "Har doim 6 harakat.",
    "madd_oriz": "Oriz madd: oyat oxirida toʻxtalganda choʻziq unlidan keyingi harf sukunli boʻladi. "
    "2, 4 yoki 6 harakat.",
    "madd_lin": "Lin madd: sukunli و yoki ي dan oldin fatha boʻlib, vaqf qilinsa (masalan خَوْفٍ). 2, 4 yoki 6 harakat.",
    "madd_badal": "Badal madd: hamzadan keyin choʻziq unli kelsa (masalan ءَامَنُوا). Hafsda 2 harakat.",
    "madd_lin_hamza": "Lin madd hamzadan oldin: sukunli و/ي dan keyin hamza kelsa. 4 yoki 6 harakat.",
    "gunna": "Gʻunna: shaddali ن va م da burundan chiqadigan tovush 2 harakat ushlab turiladi.",
    "ikhfo": "Ixfo: sukunli ن yoki tanvindan keyin ixfo harflari kelsa, nun aniq aytilmaydi — "
    "yashirin, gʻunna bilan oʻqiladi.",
    "iqlob": "Iqlob: sukunli ن yoki tanvindan keyin ب kelsa, nun yashirin م ga aylanadi va gʻunna bilan oʻqiladi.",
    "idgom": "Idgʻom: sukunli ن yoki tanvindan keyin ي ر م ل و ن kelsa, nun keyingi harfga qoʻshib yuboriladi "
    "(ي ن م و da gʻunna bilan).",
    "qalqala": "Qalqala: sukunli ق ط ب ج د harflari aytilganda tovush biroz «sakraydi» (aks-sado beradi).",
    "shadda": "Shadda: harf ikki marta — avval sukunli, keyin harakatli — aytiladi; bosib talaffuz qilinadi.",
    "harakat": "Harakat xatosi (lahn jaliy): fatha (a), kasra (i), damma (u) almashsa, maʼno oʻzgarishi mumkin.",
    "harf": "Harf xatosi (lahn jaliy): boshqa harf aytilgan. Maxraj va sifatni qori audiosi bilan solishtiring.",
    "tushgan_tovush": "Biror tovush tushib qolgan (lahn jaliy). Shu joyni qori audiosi bilan solishtiring.",
    "ortiqcha_tovush": "Ortiqcha tovush qoʻshilgan (lahn jaliy). Shu joyni qori audiosi bilan solishtiring.",
    "ortiqcha_madd": "Madd yoʻq joyda unli choʻzilgan. Qisqa unlini qisqa oʻqing.",
    "soz_tushgan": "Soʻz eshitilmadi: tashlab ketilgan yoki juda past/tez oʻqilgan.",
}

VOWELS = {"َ": "fatha (a)", "ُ": "damma (u)", "ِ": "kasra (i)"}


def counts(value: Any) -> str:
    """[2, 4, 5] → '2, 4 yoki 5'; [4, 5, 6] → '4–6'; 6 → '6'."""
    if isinstance(value, list):
        vals = sorted({int(v) for v in value if isinstance(v, int | float)})
        if not vals:
            return "?"
        if len(vals) == 1:
            return str(vals[0])
        if vals == list(range(vals[0], vals[-1] + 1)):
            return f"{vals[0]}–{vals[-1]}"
        return ", ".join(map(str, vals[:-1])) + f" yoki {vals[-1]}"
    return str(value)


def _sound(s: Any) -> str:
    s = str(s or "")
    return VOWELS.get(s, s)


def remark_text(r: dict[str, Any]) -> str:
    """Bitta izoh → o'zbekcha matn (HTML emas; chaqiruvchi escape qiladi)."""
    rule, kind = r.get("rule", ""), r.get("kind", "")
    exp, got = r.get("expected"), r.get("got")
    if rule in MADD_NAMES:
        name = MADD_NAMES[rule]
        if kind == "uneven":
            lens = " / ".join(map(str, got)) if isinstance(got, list) else str(got)
            return f"Madd: {name} turli uzunlikda oʻqilgan ({lens}) — bir xil boʻlishi kerak"
        if kind == "missing":
            return f"Madd: ehtimol {name} choʻzilmadi ({counts(exp)} harakat kerak)"
        verb = "kam" if kind == "short" else "ortiq"
        return f"Madd: ehtimol {got} harakat choʻzildi ({verb}), {counts(exp)} kerak ({name})"
    templates = {
        ("gunna", "short"): "Gʻunna: ehtimol qisqa — 2 harakat ushlab turing",
        ("ikhfo", "izhar"): "Ixfo: ehtimol nun aniq aytildi — yashirin, gʻunna bilan oʻqiladi",
        ("ikhfo", "short"): "Ixfo: ehtimol gʻunna qisqa",
        ("iqlob", "missed"): "Iqlob: ehtimol nun mimga aylantirilmadi (ب dan oldin)",
        ("idgom", "missed"): "Idgʻom: ehtimol nun aniq aytildi — keyingi harfga qoʻshiladi",
        ("idgom", "short"): "Idgʻom: ehtimol gʻunna yetishmadi",
        ("qalqala", "missing"): "Qalqala: ehtimol harfning «sakrashi» bilinmadi",
        ("shadda", "missing"): "Shadda: harf bosib (ikki marta) aytilmadi",
        ("harakat", "wrong"): f"Harakat: {_sound(exp)} oʻrniga {_sound(got)} eshitildi",
        ("harf", "wrong"): f"Harf: {_sound(exp)} oʻrniga {_sound(got)} eshitildi",
        ("tushgan_tovush", "wrong"): f"Tovush tushib qoldi: {_sound(exp)}",
        ("ortiqcha_tovush", "wrong"): f"Ortiqcha tovush: {_sound(got)}",
        ("ortiqcha_madd", "wrong"): "Madd yoʻq joyda unli choʻzildi",
        ("soz_tushgan", "missing"): "Soʻz tushib qoldi",
    }
    text = templates.get((rule, kind))
    if text:
        return text.replace("  ", " ")
    return f"{RULE_NAMES.get(rule, rule)}: {r.get('raw') or kind}"


def rule_name(rule: str) -> str:
    return RULE_NAMES.get(rule, rule)


def explain(rule: str) -> str:
    return EXPLAIN.get(rule, RULE_NAMES.get(rule, rule))
