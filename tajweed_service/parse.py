"""imam.listen() chiqishini servis JSON formatiga aylantirish (sof funksiyalar).

Engine yozuvi (har so'z):  {'word', 'index', 'ok', 'stop', 'notes': [...], 'madd': [...]}
note: {'rule', 'severity': 'jali'|'khafi', 'expected', 'heard', 'pos', 'msg': {'en': ...}}
"""

from __future__ import annotations

from collections import Counter
from typing import Any

# imam.py qoida klasslari → servis qoida kalitlari (bot texts/tajweed_uz.py shu kalitlardan foydalanadi)
MADD_RULES: dict[str, str] = {
    "NormalMaddRule": "madd_tabiiy",
    "MonfaselMaddRule": "madd_munfasil",
    "MottaselMaddRule": "madd_muttasil",
    "MottaselMaddPauseRule": "madd_muttasil_waqf",
    "LazemMaddRule": "madd_lozim",
    "AaredMaddRule": "madd_oriz",
    "LeenMaddRule": "madd_lin",
    "BadalMadd": "madd_badal",
    "LeenHamzaMadd": "madd_lin_hamza",
}
OTHER_RULES: dict[str, str] = {
    "qalqalah": "qalqala",
    "ikhfa": "ikhfo",
    "iqlab": "iqlob",
    "idgham": "idgom",
    "idgham_ghunnah": "idgom",
    "ghunnah": "gunna",
    "shadda": "shadda",
    "vowel": "harakat",
    "letter": "harf",
    "dropped": "tushgan_tovush",
    "added": "ortiqcha_tovush",
    "madd_added": "ortiqcha_madd",
    "word": "soz_tushgan",
}
WARNING_WEIGHT = 0.5  # TZ 7: tajvid ogohlantirishi so'zga 0.5 hisoblanadi

# Fonetik skriptdagi undoshlar (harakat, cho'ziq unli va tajvid belgilari bundan tashqari)
CONSONANTS = frozenset("ءبتثجحخدذرزسشصضطظعغفقكلمنهوي")
MISSING_SIMILARITY = 0.5  # so'z undoshlarining yarmidan kami eshitilsa — so'z tushib qolgan
WORD_HEARD_SIMILARITY = 0.75  # so'z undoshlarining 3/4 qismi eshitilgan — so'zning o'zi joyida


def normalize_rule(engine_rule: str) -> tuple[str, str | None]:
    """'MonfaselMaddRule:uneven' → ('madd_munfasil', 'uneven'). Noma'lum qoida o'zgarmasdan qaytadi."""
    base, _, suffix = engine_rule.partition(":")
    rule = MADD_RULES.get(base) or OTHER_RULES.get(base) or base
    return rule, (suffix or None)


def _kind(engine_rule: str, rule: str, suffix: str | None, note: dict[str, Any]) -> str:
    if suffix:
        return suffix
    exp, got = note.get("expected"), note.get("heard")
    if engine_rule in MADD_RULES:
        if not got:
            return "missing"
        lo = min(exp) if isinstance(exp, list) and exp else exp
        return "short" if isinstance(lo, int) and isinstance(got, int) and got < lo else "long"
    if engine_rule == "ikhfa":
        return "izhar" if not got else "short"
    if engine_rule == "idgham":
        return "missed"
    if engine_rule in ("ghunnah", "idgham_ghunnah"):
        return "short"
    if engine_rule in ("qalqalah", "shadda", "word"):
        return "missing"
    if engine_rule == "iqlab":
        return "missed"
    return "wrong"


def _jsonable(v: Any) -> Any:
    if isinstance(v, list | tuple | set):
        return [_jsonable(x) for x in (sorted(v) if isinstance(v, set) else v)]
    if v is None or isinstance(v, int | float | str | bool):
        return v
    return str(v)


def convert_note(note: dict[str, Any]) -> dict[str, Any]:
    engine_rule = str(note.get("rule", ""))
    rule, suffix = normalize_rule(engine_rule)
    msg = note.get("msg") or {}
    return {
        "rule": rule,
        "kind": _kind(engine_rule.partition(":")[0], rule, suffix, note),
        "severity": note.get("severity"),
        "expected": _jsonable(note.get("expected")),
        "got": _jsonable(note.get("heard")),
        "raw": msg.get("en") or next(iter(msg.values()), ""),
    }


def skeleton(script: str) -> str:
    return "".join(c for c in script if c in CONSONANTS)


def similarity(a: str, b: str) -> float:
    """1 - normallashtirilgan Levenshtein masofasi (0..1)."""
    if not a and not b:
        return 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return 1 - prev[-1] / max(len(a), len(b))


def refine(
    engine_words: list[dict[str, Any]], spans: list[tuple[int, int]], expected: str, heard: str, bounds: list[int]
) -> list[dict[str, Any]]:
    """imam.listen natijasini so'z darajasida aniqlashtirish.

    1) Engine so'zni faqat uning tovushlarining 1/4 qismidan kami eshitilganda "tushib qolgan" deydi; qo'shni
       so'zdan 2-3 tovush "yopishsa", so'z to'g'ri ko'rinadi. Shu sababli undoshlar skeleti solishtiriladi.
    2) Bir necha so'zni qamragan "tovush tushdi" izohi engine'da birinchi so'zga yoziladi; so'zning o'z qismida
       undosh bo'lmasa (faqat harakat) yoki so'zning o'zi deyarli to'liq eshitilgan bo'lsa (undoshlar ≥ 75%),
       izoh olib tashlanadi — u keyingi, tushib qolgan so'zlarga tegishli.
    spans: har so'zning kutilgan skriptdagi [a, z) oralig'i; bounds: kutilgan pozitsiya -> eshitilgan pozitsiya.
    """
    out = []
    for k, w in enumerate(engine_words):
        w = {**w, "notes": list(w.get("notes") or [])}
        if k < len(spans):
            a, z = spans[k]
            exp_sk = skeleton(expected[a:z])
            got = heard[bounds[a] : bounds[z]]
            if len(exp_sk) >= 2 and similarity(exp_sk, skeleton(got)) < MISSING_SIMILARITY:
                w["notes"] = [
                    {
                        "rule": "word",
                        "severity": "jali",
                        "expected": expected[a:z],
                        "heard": got,
                        "pos": a,
                        "msg": {"en": "this word was not heard"},
                    }
                ]
            else:
                word_heard = similarity(exp_sk, skeleton(got)) >= WORD_HEARD_SIMILARITY
                w["notes"] = [
                    n
                    for n in w["notes"]
                    if not (
                        n.get("rule") == "dropped"
                        and isinstance(n.get("pos"), int)
                        and isinstance(n.get("expected"), str)
                        and n["pos"] + len(n["expected"]) > z  # keyingi so'z(lar)ga o'tib ketgan
                        and (not skeleton(expected[n["pos"] : z]) or word_heard)
                    )
                ]
            w["ok"] = not w["notes"]
        out.append(w)
    return out


def word_status(notes: list[dict[str, Any]]) -> str:
    """ok · warning (faqat lahn xafiy) · error (lahn jaliy) · missing (so'z eshitilmadi)."""
    if any(n.get("rule") == "word" for n in notes):
        return "missing"
    if any(n.get("severity") == "jali" for n in notes):
        return "error"
    return "warning" if notes else "ok"


def score(statuses: list[str]) -> int:
    if not statuses:
        return 0
    pts = sum(1.0 if s == "ok" else WARNING_WEIGHT if s == "warning" else 0.0 for s in statuses)
    return round(100 * pts / len(statuses))


STATUS_RANK = {"ok": 0, "warning": 1, "error": 2, "missing": 3}


def build_result(
    engine_words: list[dict[str, Any]],
    *,
    ayah_id: int,
    part_index: int | None,
    duration_sec: float,
    phonetic: str,
    index_offset: int = 0,
) -> dict[str, Any]:
    """Qori to'xtab, bir necha so'z orqadan qayta boshlasa (ibtido), engine o'sha so'zlarni ikki marta
    qaytaradi. Bir indeksdagi yozuvlardan eng yaxshisi olinadi: o'zi tuzatgan so'z xato hisoblanmaydi."""
    best: dict[int, dict[str, Any]] = {}
    for k, w in enumerate(engine_words):
        notes = list(w.get("notes") or [])
        idx = w.get("index", k)
        idx = idx if isinstance(idx, int) else k
        entry = {
            "index": idx + index_offset,
            "text": w.get("word", ""),
            "status": word_status(notes),
            "stop_after": bool(w.get("stop")),
            "remarks": [convert_note(n) for n in notes],
        }
        cur = best.get(idx)
        if cur is None:
            best[idx] = entry
            continue
        stopped = cur["stop_after"] or entry["stop_after"]
        if STATUS_RANK[entry["status"]] < STATUS_RANK[cur["status"]]:
            best[idx] = cur = entry
        cur["stop_after"] = stopped
    words = [best[i] for i in sorted(best)]
    rule_errors: Counter[str] = Counter(r["rule"] for w in words for r in w["remarks"])
    return {
        "ayah_id": ayah_id,
        "part_index": part_index,
        "duration_sec": round(duration_sec, 2),
        "score": score([w["status"] for w in words]),
        "words": words,
        "rule_errors": dict(rule_errors),
        "phonetic": phonetic,
    }


def select_words(
    groups: list[tuple[int, list[str]]], word_start: int | None = None, word_end: int | None = None
) -> tuple[list[str], list[tuple[int, int]]]:
    """Tekshiriladigan so'zlar va har birining (ayah_id, oyat ichidagi indeks) manzili.

    groups: [(ayah_id, so'zlar), ...] ketma-ket oyatlar. word_start/word_end faqat bitta oyat uchun ([start, end)).
    """
    if not groups:
        raise ValueError("no ayahs")
    if word_start is not None or word_end is not None:
        if len(groups) != 1:
            raise ValueError("word range needs a single ayah")
        aid, ws = groups[0]
        a = word_start or 0
        b = len(ws) if word_end is None else word_end
        if not 0 <= a < b <= len(ws):
            raise ValueError(f"bad word range {a}..{b} for {len(ws)} words")
        return ws[a:b], [(aid, i) for i in range(a, b)]
    words: list[str] = []
    refs: list[tuple[int, int]] = []
    for aid, ws in groups:
        words.extend(ws)
        refs.extend((aid, i) for i in range(len(ws)))
    return words, refs


def attach_refs(result: dict[str, Any], refs: list[tuple[int, int]]) -> dict[str, Any]:
    """build_result() indekslari (birlashtirilgan ro'yxatda) → har so'zga ayah_id va oyat ichidagi indeks."""
    for w in result["words"]:
        k = w["index"]
        if 0 <= k < len(refs):
            w["ayah_id"], w["index"] = refs[k]
        else:
            w["ayah_id"] = result["ayah_id"]
    return result
