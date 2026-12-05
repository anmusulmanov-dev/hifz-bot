"""Tajvid tekshiruv servisi (faqat ichki tarmoq).

POST /analyze  multipart: audio, ayah_id, part_index?, riwaya=0, word_start?, word_end?, ayah_to?
GET  /health
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from tajweed_service import audio as audio_mod
from tajweed_service.engine import MAX_SEC, MODEL_NAME, Engine, ayah_words
from tajweed_service.parse import attach_refs, build_result, select_words
from tajweed_service.quran_meta import ayah_key

log = logging.getLogger("tajweed")
MAX_UPLOAD = 10 * 1024 * 1024
CONCURRENCY = int(os.environ.get("TAJWEED_MAX_CONCURRENCY", "2"))
state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    state["engine"] = await run_in_threadpool(Engine, threads=int(os.environ.get("TAJWEED_THREADS", "2")))
    state["sem"] = asyncio.Semaphore(CONCURRENCY)
    try:
        from tajweed_service.search import Searcher

        state["searcher"] = await run_in_threadpool(Searcher.load)
    except FileNotFoundError:
        log.warning("phonetic index missing: /search disabled")
    log.info("model loaded: %s, concurrency=%d", MODEL_NAME, CONCURRENCY)
    yield
    state.clear()


app = FastAPI(title="Hifz tajweed service", lifespan=lifespan)


def bad(code: str) -> HTTPException:
    return HTTPException(status_code=400, detail=code)


def _analyze(engine: Engine, data: bytes, words: list[str], riwaya: int) -> tuple[float, str, list[dict]]:
    try:
        pcm = audio_mod.decode(data)
    except audio_mod.AudioError as e:
        raise bad("audio_invalid") from e
    duration = len(pcm) / audio_mod.SAMPLE_RATE
    if duration > MAX_SEC:
        raise bad("audio_too_long")
    if audio_mod.is_silent(pcm):
        raise bad("audio_empty")
    heard = engine.hear(pcm, riwaya)
    if not heard.script:
        raise bad("audio_empty")
    return duration, heard.script, engine.judge(words, heard, riwaya)


MAX_RANGE = 10  # bog'lab yodlash: bir so'rovda ko'pi bilan 10 oyat


def _load_words(ayah_id: int, ayah_to: int | None) -> list[tuple[int, list[str]]]:
    out = []
    for aid in range(ayah_id, (ayah_to or ayah_id) + 1):
        out.append((aid, ayah_words(*ayah_key(aid))))
    return out


@app.post("/analyze")
async def analyze(
    audio: Annotated[UploadFile, File()],
    ayah_id: Annotated[int, Form()],
    part_index: Annotated[int | None, Form()] = None,
    riwaya: Annotated[int, Form()] = 0,
    word_start: Annotated[int | None, Form()] = None,
    word_end: Annotated[int | None, Form()] = None,
    ayah_to: Annotated[int | None, Form()] = None,
) -> dict[str, Any]:
    """word_start/word_end — oyat bo'lagi ([start, end) so'z indekslari, bitta oyat uchun);
    ayah_to — ayah_id..ayah_to oyatlarini birga tekshirish (har so'zda ayah_id qaytadi)."""
    if riwaya != 0:
        raise bad("riwaya_unsupported")
    try:
        ayah_key(ayah_id)
        if ayah_to is not None and not (ayah_id <= ayah_to < ayah_id + MAX_RANGE):
            raise ValueError(ayah_to)
        if ayah_to is not None and ayah_to != ayah_id and (word_start is not None or word_end is not None):
            raise ValueError("word range with ayah range")
        groups = await run_in_threadpool(_load_words, ayah_id, ayah_to)
        words, refs = select_words(groups, word_start, word_end)
    except ValueError as e:
        raise bad("unknown_ayah") from e
    data = await audio.read(MAX_UPLOAD + 1)
    await audio.close()
    if len(data) > MAX_UPLOAD:
        raise bad("audio_too_long")
    t0 = time.perf_counter()
    async with state["sem"]:
        duration, phonetic, engine_words = await run_in_threadpool(_analyze, state["engine"], data, words, riwaya)
    del data  # ovoz faqat xotirada edi; saqlanmaydi
    result = attach_refs(
        build_result(engine_words, ayah_id=ayah_id, part_index=part_index, duration_sec=duration, phonetic=phonetic),
        refs,
    )
    log.info(
        "analyze ayah=%s part=%s dur=%.1fs score=%s took=%.2fs",
        ayah_id,
        part_index,
        duration,
        result["score"],
        time.perf_counter() - t0,
    )
    return result


MAX_LONG_SEC = 15 * 60
MAX_LONG_UPLOAD = 24 * 1024 * 1024
MAX_LONG_AYAHS = 300


def _analyze_long(engine: Engine, data: bytes, groups: list[tuple[int, list[str]]], riwaya: int) -> dict[str, Any]:
    from tajweed_service.long import analyze_long

    try:
        pcm = audio_mod.decode(data, timeout=120)
    except audio_mod.AudioError as e:
        raise bad("audio_invalid") from e
    duration = len(pcm) / audio_mod.SAMPLE_RATE
    if duration > MAX_LONG_SEC:
        raise bad("audio_too_long")
    if audio_mod.is_silent(pcm):
        raise bad("audio_empty")

    def chunk(heard, words):  # type: ignore[no-untyped-def]
        return build_result(engine.judge(words, heard, riwaya), ayah_id=0, part_index=None,
                            duration_sec=0, phonetic="")["words"]  # fmt: skip

    searcher = state.get("searcher")
    if searcher is None:
        raise HTTPException(503, "index_missing")
    from tajweed_service.search import locate

    def hear(part):  # type: ignore[no-untyped-def]
        if audio_mod.is_silent(part, min_sec=1.0):
            raise ValueError("silent")
        heard = engine.hear(part, riwaya)
        if not heard.script:
            raise ValueError("empty")
        return heard

    res = analyze_long(pcm, groups, chunk, hear, lambda h, c: locate(searcher, h, c))
    res["duration_sec"] = round(duration, 2)
    return res


@app.post("/analyze_long")
async def analyze_long_ep(
    audio: Annotated[UploadFile, File()],
    ayah_id: Annotated[int, Form()],
    ayah_to: Annotated[int, Form()],
    riwaya: Annotated[int, Form()] = 0,
) -> dict[str, Any]:
    """Bir necha oyat yoki butun sura (15 daqiqagacha) — bitta yozuv."""
    if riwaya != 0:
        raise bad("riwaya_unsupported")
    try:
        ayah_key(ayah_id)
        ayah_key(ayah_to)
        if not ayah_id <= ayah_to < ayah_id + MAX_LONG_AYAHS:
            raise ValueError(ayah_to)
        groups = await run_in_threadpool(_load_words, ayah_id, ayah_to)
    except ValueError as e:
        raise bad("unknown_ayah") from e
    data = await audio.read(MAX_LONG_UPLOAD + 1)
    await audio.close()
    if len(data) > MAX_LONG_UPLOAD:
        raise bad("audio_too_long")
    t0 = time.perf_counter()
    async with state["sem"]:
        res = await run_in_threadpool(_analyze_long, state["engine"], data, groups, 0)
    del data
    statuses = [w["status"] for w in res["words"]]
    from tajweed_service.parse import score as score_fn

    res.update({"ayah_id": ayah_id, "ayah_to": ayah_to, "part_index": None, "score": score_fn(statuses)})
    log.info("analyze_long %s-%s dur=%.0fs chunks=%s score=%s took=%.1fs", ayah_id, ayah_to, res["duration_sec"],
             res["chunks"], res["score"], time.perf_counter() - t0)  # fmt: skip
    return res


def _hear_only(engine: Engine, data: bytes) -> tuple[float, str]:
    try:
        pcm = audio_mod.decode(data)
    except audio_mod.AudioError as e:
        raise bad("audio_invalid") from e
    duration = len(pcm) / audio_mod.SAMPLE_RATE
    if duration > MAX_SEC:
        raise bad("audio_too_long")
    if audio_mod.is_silent(pcm):
        raise bad("audio_empty")
    return duration, engine.hear(pcm, 0).script


@app.post("/search")
async def search(audio: Annotated[UploadFile, File()], limit: Annotated[int, Form()] = 5) -> dict[str, Any]:
    """Ovoz → qaysi oyat o'qilayotgani (matn berilmaydi)."""
    data = await audio.read(MAX_UPLOAD + 1)
    await audio.close()
    if len(data) > MAX_UPLOAD:
        raise bad("audio_too_long")
    searcher = state.get("searcher")
    if searcher is None:
        raise HTTPException(503, "index_missing")
    async with state["sem"]:
        duration, phonetic = await run_in_threadpool(_hear_only, state["engine"], data)
    matches = await run_in_threadpool(searcher.search, phonetic, max(1, min(limit, 10)))
    return {"duration_sec": round(duration, 2), "phonetic": phonetic,
            "matches": [{"ayah_id": m.ayah_id, "score": m.score} for m in matches]}  # fmt: skip


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok" if "engine" in state else "loading", "model": MODEL_NAME}
