"""2-bosqich qabul tekshiruvi: bot → tajweed-service (haqiqiy model) → bot formatidagi natija.

Bot konteynerida ishga tushiriladi (DB'da Qur'on import qilingan bo'lishi kerak):
    docker compose run --rm bot python -m scripts.stage2_check

1) Husariy, Fotiha 7 — Telegram ovozli xabari kabi OGG/Opus → natija TZ 6.4 formatida.
2) Bog'lab o'qish: 1:2 + 1:4 audiosi, 1:2–1:4 oyatlari kutiladi → 1:3 so'zlari ❌.
3) Bo'lak: Oyatul-kursi (2:255) ning 1-bo'lagi so'zlari so'raladi (word_start/word_end ishlaydi).
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.config import get_settings
from bot.db import repo
from bot.db.session import make_engine, make_sessionmaker
from bot.services import audio, tajweed_client
from bot.services import recite as rc


def to_voice(mp3s: list[bytes]) -> bytes:
    """mp3 bo'laklari → bitta OGG/Opus (Telegram voice formati), xotirada."""
    pcm = b"".join(
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "pipe:1"],
            input=m,
            capture_output=True,
            check=True,
        ).stdout
        for m in mp3s
    )
    return subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-f",
            "ogg",
            "pipe:1",
        ],
        input=pcm,
        capture_output=True,
        check=True,
    ).stdout


async def run_case(session, quran, title: str, voice: bytes, seg: rc.Segment) -> dict:
    t0 = time.perf_counter()
    res = await tajweed_client.analyze(voice, seg)
    took = time.perf_counter() - t0
    words = rc.merge_results([res])
    ids = sorted({w["ayah_id"] for w in words})
    ayahs = await repo.get_ayahs(session, ids)
    headers = {a.id: f"{quran.surah_names[a.surah_id]}, {a.ayah_number}" for a in ayahs.values()}
    summary = rc.summarize(words)
    print(f"\n===== {title} ({took:.2f} s) =====")
    print(rc.format_result(words, headers, {a.id: a.words for a in ayahs.values()}, summary))
    return {"took": took, "summary": summary, "words": words}


async def main() -> int:
    reciter = "Husary_128kbps"
    engine = make_engine(get_settings().database_url)
    sm = make_sessionmaker(engine)
    fails: list[str] = []
    async with sm() as session:
        quran = await repo.load_quran(session)
        v = to_voice([await audio.fetch_mp3(reciter, 1, 7)])
        r1 = await run_case(session, quran, "Fotiha 7 (Husariy, OGG/Opus)", v, rc.Segment(7))
        if r1["summary"].errors or r1["summary"].missing:
            fails.append("Fotiha 7: aniq xato chiqdi")

        v = to_voice([await audio.fetch_mp3(reciter, 1, 2), await audio.fetch_mp3(reciter, 1, 4)])
        r2 = await run_case(session, quran, "Bog'lab: audio 1:2 + 1:4, kutilgan 1:2–1:4", v, rc.Segment(2, ayah_to=4))
        bad = {w["index"] for w in r2["words"] if w["ayah_id"] == 3 and w["status"] in ("missing", "error")}
        if bad != {0, 1}:
            fails.append(f"1:3 so'zlari ❌ bo'lmadi: {bad}")
        if any(w["status"] in ("missing", "error") for w in r2["words"] if w["ayah_id"] != 3):
            fails.append("o'qilgan oyatlarda ❌")

        a = (await repo.get_ayahs(session, [262]))[262]
        ws, we = a.parts[0]
        v = to_voice([await audio.fetch_mp3(reciter, 1, 1)])  # boshqa oyat — so'zlar ❌ bo'lishi kerak
        r3 = await run_case(
            session,
            quran,
            f"Bo'lak: 2:255 so'zlar {ws}–{we} (noto'g'ri audio)",
            v,
            rc.Segment(262, word_start=ws, word_end=we, part_index=0),
        )
        if {w["index"] for w in r3["words"]} != set(range(ws, we)):
            fails.append("bo'lak indekslari mos emas")
        if r3["summary"].score > 50:
            fails.append("noto'g'ri audio yuqori ball oldi")

        slowest = max(r["took"] for r in (r1, r2, r3))
        print(f"\nEng sekin javob: {slowest:.2f} s")
        if slowest >= 5:
            fails.append("javob ≥ 5 s")
    await audio.close()
    await tajweed_client.close()
    await engine.dispose()
    print("\nNATIJA:", "O'TDI ✅" if not fails else "O'TMADI ❌")
    for f in fails:
        print("  -", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
