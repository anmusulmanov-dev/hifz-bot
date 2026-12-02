"""Tajvid tekshiruv servisi (faqat ichki tarmoq).

POST /analyze  multipart: audio, ayah_id, part_index?, riwaya=0, text?, word_offset=0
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
from tajweed_service.parse import build_result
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


@app.post("/analyze")
async def analyze(
    audio: Annotated[UploadFile, File()],
    ayah_id: Annotated[int, Form()],
    part_index: Annotated[int | None, Form()] = None,
    riwaya: Annotated[int, Form()] = 0,
    text: Annotated[str | None, Form()] = None,
    word_offset: Annotated[int, Form()] = 0,
) -> dict[str, Any]:
    if riwaya != 0:
        raise bad("riwaya_unsupported")
    try:
        surah, ayah = ayah_key(ayah_id)
    except ValueError as e:
        raise bad("unknown_ayah") from e
    words = text.split() if text and text.strip() else await run_in_threadpool(ayah_words, surah, ayah)
    data = await audio.read(MAX_UPLOAD + 1)
    await audio.close()
    if len(data) > MAX_UPLOAD:
        raise bad("audio_too_long")
    t0 = time.perf_counter()
    async with state["sem"]:
        duration, phonetic, engine_words = await run_in_threadpool(_analyze, state["engine"], data, words, riwaya)
    del data  # ovoz faqat xotirada edi; saqlanmaydi
    result = build_result(
        engine_words,
        ayah_id=ayah_id,
        part_index=part_index,
        duration_sec=duration,
        phonetic=phonetic,
        index_offset=word_offset,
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


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok" if "engine" in state else "loading", "model": MODEL_NAME}
