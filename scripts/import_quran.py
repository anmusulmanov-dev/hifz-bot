"""Qur'on ma'lumotlarini DB'ga import qilish (bir marta; qayta ishga tushirish xavfsiz — upsert).

Manbalar:
- Tanzil.net: Uthmani matni (vaqf belgilari bilan, o'zgartirilmasdan), simple-clean matni, quran-data.xml
  (suralar, pora, hizb choraklari, sahifalar);
- quran.com API v4: o'zbekcha tarjimalar. ID'lar qattiq yozilmaydi: /resources/translations dan
  language_name=uzbek bo'yicha topiladi (lotin — Muhammad Sodiq Muhammad Yusuf, kirill — Alouddin Mansur);
- quran-transcript: transliteratsiya uchun fonetik skript.

    docker compose run --rm bot python -m scripts.import_quran
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from sqlalchemy.dialects.postgresql import insert

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.config import get_settings
from bot.db.models import Ayah, Surah
from bot.db.session import make_engine, make_sessionmaker
from bot.services import quran_text as qt
from bot.services.translit import transliterate
from bot.texts.surah_names_uz import surah_name_uz

log = logging.getLogger("import")

TANZIL = "https://tanzil.net/pub/download/index.php"
TANZIL_UTHMANI = {
    "quranType": "uthmani",
    "outType": "txt-2",
    "marks": "true",
    "sajdah": "true",
    "alef": "true",
    "tatweel": "true",
    "agree": "true",
}  # tanzil.net/download dagi standart belgilar
TANZIL_SIMPLE = {"quranType": "simple-clean", "outType": "txt-2", "agree": "true"}
TANZIL_META = "https://tanzil.net/res/text/metadata/quran-data.xml"
QURAN_COM = ["https://api.quran.com/api/v4", "https://api.qurancdn.com/api/v4"]  # ikkinchisi — rasmiy CDN nusxasi
TOTAL = 6236


def get(client: httpx.Client, url: str, **params: str) -> httpx.Response:
    for attempt in range(3):
        try:
            r = client.get(url, params=params or None)
            r.raise_for_status()
            return r
        except httpx.HTTPError as e:
            log.warning("GET %s failed (%s), retry %d", url, e, attempt + 1)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"cannot fetch {url}")


def quran_com(client: httpx.Client, path: str, **params: str) -> dict:
    last: Exception | None = None
    for base in QURAN_COM:
        try:
            r = client.get(base + path, params=params or None)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            last = e
            log.warning("%s%s failed: %s", base, path, e)
    raise RuntimeError(f"quran.com API unavailable: {last}")


def pick_translation(translations: list[dict], *, latin: bool) -> dict:
    """language_name=uzbek ichidan: lotin → Muhammad Sodiq (Latin); kirill → Alouddin Mansur."""
    uz = [x for x in translations if str(x.get("language_name", "")).lower() == "uzbek"]
    if latin:
        cands = [x for x in uz if "latin" in str(x.get("name", "")).lower()]
    else:
        cands = [
            x
            for x in uz
            if "mansour" in str(x.get("author_name", "")).lower() or "mansur" in str(x.get("author_name", "")).lower()
        ]
    if not cands:
        raise RuntimeError(f"uzbek translation not found (latin={latin}): {[x.get('name') for x in uz]}")
    return cands[0]


def fetch_translation(client: httpx.Client, tid: int, latin: bool) -> dict[str, str]:
    data = quran_com(client, f"/quran/translations/{tid}", fields="verse_key")
    out = {x["verse_key"]: qt.clean_translation(x["text"], latin) for x in data["translations"]}
    if len(out) != TOTAL:
        raise RuntimeError(f"translation {tid}: {len(out)} verses")
    return out


def fetch_tajweed(client: httpx.Client) -> dict[str, str]:
    """quran.com text_uthmani_tajweed: tajvid qoidalari <tajweed class=...> bilan belgilangan (rasm uchun)."""
    data = quran_com(client, "/quran/verses/uthmani_tajweed")
    out = {x["verse_key"]: x["text_uthmani_tajweed"] for x in data["verses"]}
    if len(out) != TOTAL:
        raise RuntimeError(f"tajweed text: {len(out)} verses")
    return out


def phonetic_factory() -> Callable[[int, int], str] | None:
    try:
        from quran_transcript import Aya, MoshafAttributes, quran_phonetizer
    except ImportError:
        log.warning("quran-transcript not installed: transliteration skipped")
        return None
    moshaf = MoshafAttributes(
        rewaya="hafs", madd_monfasel_len=4, madd_mottasel_len=4, madd_mottasel_waqf=4, madd_aared_len=2
    )

    def phon(surah: int, ayah: int) -> str:
        return quran_phonetizer(Aya(surah, ayah).get().uthmani, moshaf).phonemes

    return phon


def build_rows(
    uthmani: list[qt.TanzilAyah],
    simple: list[qt.TanzilAyah],
    meta: qt.QuranMeta,
    tr_latn: dict[str, str],
    tr_cyrl: dict[str, str],
    phonetic: Callable[[int, int], str] | None,
    tajweed: dict[str, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    if len(uthmani) != TOTAL or len(simple) != TOTAL:
        raise RuntimeError(f"tanzil: {len(uthmani)} / {len(simple)} ayahs")
    bismillah = uthmani[0].text.split()
    assert len(bismillah) == qt.BISMILLAH_WORDS
    surahs = [
        {
            "id": m.index,
            "name_ar": m.name_ar,
            "name_uz": surah_name_uz(m.index),
            "ayah_count": m.ayas,
            "revelation_place": m.type.lower(),
        }
        for m in meta.surahs
    ]
    ayahs = []
    for i, (u, sm) in enumerate(zip(uthmani, simple, strict=True), start=1):
        assert (u.surah, u.ayah) == (sm.surah, sm.ayah)
        words, stops = qt.split_words(u.surah, u.ayah, u.text, bismillah)
        key = f"{u.surah}:{u.ayah}"
        translit = None
        if phonetic is not None:
            try:
                translit = transliterate(phonetic(u.surah, u.ayah))
            except Exception as e:  # bitta oyat butun importni to'xtatmasin
                log.warning("translit %s failed: %s", key, e)
        ayahs.append(
            {
                "id": i,
                "surah_id": u.surah,
                "ayah_number": u.ayah,
                "text_uthmani": u.text,
                "text_simple": sm.text,
                "words": words,
                "translation_uz_latn": tr_latn.get(key),
                "translation_uz_cyrl": tr_cyrl.get(key),
                "transliteration": translit,
                "text_tajweed": (tajweed or {}).get(key),
                "juz": qt.locate(meta.juz_starts, u.surah, u.ayah),
                "hizb": (qt.locate(meta.quarter_starts, u.surah, u.ayah) - 1) // 4 + 1,
                "page": qt.locate(meta.page_starts, u.surah, u.ayah),
                "parts": qt.make_parts(len(words), stops),
            }
        )
    return surahs, ayahs


async def save(surahs: list[dict], ayahs: list[dict]) -> None:
    engine = make_engine(get_settings().database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session:
        stmt = insert(Surah).values(surahs)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Surah.id], set_={c: stmt.excluded[c] for c in surahs[0] if c != "id"}
            )
        )
        for i in range(0, len(ayahs), 500):
            batch = ayahs[i : i + 500]
            stmt = insert(Ayah).values(batch)
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=[Ayah.id], set_={c: stmt.excluded[c] for c in batch[0] if c != "id"}
                )
            )
        await session.commit()
    await engine.dispose()


async def save_tajweed(tajweed: dict[str, str]) -> None:
    from sqlalchemy import select, update

    engine = make_engine(get_settings().database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session:
        rows = (await session.execute(select(Ayah.id, Ayah.surah_id, Ayah.ayah_number))).all()
        if len(rows) != TOTAL:
            raise RuntimeError("run the full import first")
        for r in rows:
            text = tajweed.get(f"{r.surah_id}:{r.ayah_number}")
            await session.execute(update(Ayah).where(Ayah.id == r.id).values(text_tajweed=text))
        await session.commit()
    await engine.dispose()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-translit", action="store_true", help="transliteratsiyani hisoblamaslik (tezroq)")
    ap.add_argument("--only-tajweed", action="store_true", help="faqat tajvid matnini yangilash (bir necha soniya)")
    a = ap.parse_args()
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
    if a.only_tajweed:
        with httpx.Client(timeout=60, headers={"User-Agent": "hifz-bot-import"}, follow_redirects=True) as c:
            tajweed = fetch_tajweed(c)
        asyncio.run(save_tajweed(tajweed))
        log.info("done: tajweed text for %d ayahs", len(tajweed))
        return

    with httpx.Client(timeout=60, headers={"User-Agent": "hifz-bot-import"}, follow_redirects=True) as c:
        log.info("Tanzil...")
        uthmani = qt.parse_tanzil(get(c, TANZIL, **TANZIL_UTHMANI).text.splitlines())
        simple = qt.parse_tanzil(get(c, TANZIL, **TANZIL_SIMPLE).text.splitlines())
        meta = qt.parse_meta(get(c, TANZIL_META).text)
        log.info("quran.com translations...")
        resources = quran_com(c, "/resources/translations")["translations"]
        latn, cyrl = pick_translation(resources, latin=True), pick_translation(resources, latin=False)
        log.info(
            "translations: latin id=%s (%s), cyrillic id=%s (%s)", latn["id"], latn["name"], cyrl["id"], cyrl["name"]
        )
        tr_latn = fetch_translation(c, latn["id"], latin=True)
        tr_cyrl = fetch_translation(c, cyrl["id"], latin=False)
        log.info("quran.com tajweed text...")
        tajweed = fetch_tajweed(c)

    phonetic = None if a.no_translit else phonetic_factory()
    log.info("building rows (transliteration: %s)...", "yes" if phonetic else "no")
    t0 = time.time()
    surahs, ayahs = build_rows(uthmani, simple, meta, tr_latn, tr_cyrl, phonetic, tajweed)
    log.info(
        "built %d ayahs in %.0fs, %d with parts", len(ayahs), time.time() - t0, sum(1 for x in ayahs if x["parts"])
    )
    asyncio.run(save(surahs, ayahs))
    log.info("done: %d surahs, %d ayahs", len(surahs), len(ayahs))


if __name__ == "__main__":
    main()
