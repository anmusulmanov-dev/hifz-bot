"""Uzun o'qishni tekshirish sinovi (tajweed konteynerida):

    docker compose exec -e PYTHONPATH=/app tajweed python scripts/long_check.py --surah 78 --to 15 --skip 7

Qori audiosi oyatma-oyat yuklanib, bitta yozuvga birlashtiriladi (--skip oyati tashlab ketiladi);
/analyze_long natijasida tashlangan oyat so'zlari "missing", qolganlari asosan ✅ bo'lishi kerak.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.request
import uuid

from tajweed_service.quran_meta import ayah_id


def fetch(reciter: str, s: int, a: int) -> bytes:
    u = f"https://everyayah.com/data/{reciter}/{s:03d}{a:03d}.mp3"
    return urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "x"}), timeout=30).read()


def pcm(mp3: bytes) -> bytes:
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000", "-f", "s16le",
                           "pipe:1"], input=mp3, capture_output=True, check=True).stdout  # fmt: skip


def ogg(raw: bytes) -> bytes:
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", "pipe:0",
                           "-c:a", "libopus", "-b:a", "24k", "-f", "ogg", "pipe:1"], input=raw, capture_output=True,
                          check=True).stdout  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reciter", default="Husary_128kbps")
    ap.add_argument("--surah", type=int, default=78)
    ap.add_argument("--to", type=int, default=15)
    ap.add_argument("--skip", type=int, default=0)
    a = ap.parse_args()
    raw = b"".join(pcm(fetch(a.reciter, a.surah, n)) for n in range(1, a.to + 1) if n != a.skip)
    audio = ogg(raw)
    b = uuid.uuid4().hex
    fields = {"ayah_id": ayah_id(a.surah, 1), "ayah_to": ayah_id(a.surah, a.to)}
    body = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in fields.items())  # fmt: skip
    body += f'--{b}\r\nContent-Disposition: form-data; name="audio"; filename="a.ogg"\r\n\r\n'.encode() + audio
    body += f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request("http://localhost:8000/analyze_long", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})  # fmt: skip
    t0 = time.perf_counter()
    res = json.loads(urllib.request.urlopen(req, timeout=300).read())
    took = time.perf_counter() - t0
    by: dict[int, list[str]] = {}
    for w in res["words"]:
        by.setdefault(w["ayah_id"], []).append(w["status"])
    icon = {"ok": "✅", "warning": "⚠️", "error": "❌", "missing": "▫️"}
    for aid, st in by.items():
        n = aid - fields["ayah_id"] + 1
        mark = " ← tashlangan" if n == a.skip else ""
        print(f"{a.surah}:{n:<3} {''.join(icon[s] for s in st)}{mark}")
    print(f"\n{res['duration_sec']:.0f} s audio, {res['chunks']} bo'lak, ball {res['score']}, javob {took:.1f} s")


if __name__ == "__main__":
    main()
