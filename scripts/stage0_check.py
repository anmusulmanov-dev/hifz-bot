"""0-bosqich qabul testi: tajweed servisini professional qori audiosi bilan tekshirish.

Servis konteyneri ichida ishga tushiriladi (port tashqariga ochilmagan):
    docker compose exec tajweed python scripts/stage0_check.py [--reciter Husary_128kbps]

1) Fotiha 1–7: deyarli barcha so'zlar ✅ (≥ 90%) bo'lishi kerak.
2) So'z tashlab o'qish: 1:2 + 1:4 audiosi, matn esa 1:2 + 1:3 + 1:4 → 1:3 so'zlari ❌ (missing yoki aniq xato).
3) Har javob < 5 s.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
import uuid

SERVICE = "http://localhost:8000"
ICON = {"ok": "✅", "warning": "⚠️", "error": "❌", "missing": "❌"}


def fetch(reciter: str, surah: int, ayah: int) -> bytes:
    url = f"https://everyayah.com/data/{reciter}/{surah:03d}{ayah:03d}.mp3"
    req = urllib.request.Request(url, headers={"User-Agent": "hifz-bot-check"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def concat_mp3(parts: list[bytes]) -> bytes:
    """MP3 bo'laklarini ffmpeg orqali WAV'ga birlashtirish (xotirada)."""
    pcm = b""
    for p in parts:
        pcm += subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
            input=p,
            capture_output=True,
            check=True,
        ).stdout
    return subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-f",
            "wav",
            "pipe:1",
        ],
        input=pcm,
        capture_output=True,
        check=True,
    ).stdout


def analyze(audio: bytes, ayah_id: int, text: str | None = None, filename: str = "a.mp3") -> tuple[dict, float]:
    boundary = uuid.uuid4().hex
    fields = {"ayah_id": str(ayah_id)}
    if text:
        fields["text"] = text
    body = b""
    for k, v in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="audio"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + audio
        + f"\r\n--{boundary}--\r\n".encode()
    )
    req = urllib.request.Request(
        f"{SERVICE}/analyze",
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        res = {"error": e.code, "detail": e.read().decode()}
    return res, time.perf_counter() - t0


def show(title: str, res: dict, took: float) -> None:
    print(f"\n── {title} · score {res.get('score')} · {res.get('duration_sec')}s audio · {took:.2f}s javob")
    if "error" in res:
        print("  XATO:", res)
        return
    print("  " + "  ".join(f"{ICON[w['status']]} {w['text']}" for w in res["words"]))
    for w in res["words"]:
        for r in w["remarks"]:
            print(f"     └ {w['text']}: {r['rule']}/{r['kind']} — {r['raw']}")


def words_of(surah: int, ayah: int) -> str:
    from quran_transcript import Aya

    return Aya(surah, ayah).get().uthmani


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reciter", default="Husary_128kbps")
    a = ap.parse_args()
    failures: list[str] = []
    times: list[float] = []

    total = ok = 0
    for ayah in range(1, 8):
        res, took = analyze(fetch(a.reciter, 1, ayah), ayah)
        show(f"1:{ayah}", res, took)
        times.append(took)
        if "error" in res:
            failures.append(f"1:{ayah} error")
            continue
        total += len(res["words"])
        ok += sum(w["status"] == "ok" for w in res["words"])
        if any(w["status"] in ("error", "missing") for w in res["words"]):
            print(f"  (eslatma: 1:{ayah} da professional qoriga ❌ chiqdi — modelning soxta izohi)")
    share = ok / total if total else 0
    print(f"\nFotiha: {ok}/{total} so'z ✅ ({share:.0%})")
    if share < 0.9:
        failures.append(f"Fotiha: ✅ ulushi past ({share:.0%})")

    audio = concat_mp3([fetch(a.reciter, 1, 2), fetch(a.reciter, 1, 4)])
    text = " ".join([words_of(1, 2), words_of(1, 3), words_of(1, 4)])
    res, took = analyze(audio, 2, text=text, filename="skip.wav")
    show("So'z tashlab: audio 1:2+1:4, matn 1:2+1:3+1:4", res, took)
    times.append(took)
    skipped = set(words_of(1, 3).split())
    # TZ mezoni: tashlangan so'zlarda ❌ (missing yoki aniq xato) chiqishi kerak
    bad = {w["text"] for w in res.get("words", []) if w["status"] in ("missing", "error")}
    if not skipped <= bad:
        failures.append(f"tashlab ketilgan so'zlar ❌ bo'lmadi: {skipped - bad}")
    if not any(w["status"] == "missing" for w in res.get("words", [])):
        failures.append("hech bir so'z 'missing' deb belgilanmadi")
    extra = {w["text"] for w in res.get("words", []) if w["status"] in ("missing", "error")} - skipped
    if extra:
        failures.append(f"o'qilgan so'zlar ham ❌: {extra}")

    print(f"\nEng sekin javob: {max(times):.2f}s")
    if max(times) >= 5:
        failures.append("javob ≥ 5 s")
    print("\nNATIJA:", "O'TDI ✅" if not failures else "O'TMADI ❌")
    for f in failures:
        print("  -", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
