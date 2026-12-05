"""Ovoz bo'yicha qidiruv aniqligini o'lchash (tajweed konteynerida):

    docker compose exec tajweed python scripts/search_check.py --reciter Husary_128kbps --n 40

Tasodifiy oyatlar uchun qori audiosining boshidagi 3/6 soniya olinadi va /search natijasi tekshiriladi.
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import time
import urllib.request
import uuid

from tajweed_service.quran_meta import AYAH_COUNTS, ayah_id


def fetch(reciter: str, s: int, a: int) -> bytes:
    url = f"https://everyayah.com/data/{reciter}/{s:03d}{a:03d}.mp3"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "x"}), timeout=30) as r:
        return r.read()


def clip(mp3: bytes, start: float, sec: float) -> bytes:
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(start), "-t", str(sec), "-i", "pipe:0",
                           "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1"], input=mp3, capture_output=True,
                          check=True).stdout  # fmt: skip


def search(audio: bytes) -> tuple[dict, float]:
    b = uuid.uuid4().hex
    body = (f'--{b}\r\nContent-Disposition: form-data; name="audio"; filename="a.wav"\r\n\r\n').encode() + audio
    body += f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request("http://localhost:8000/search", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})  # fmt: skip
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read()), time.perf_counter() - t0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reciter", default="Husary_128kbps")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--sec", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    top1 = top3 = 0
    times = []
    for _ in range(a.n):
        s = rng.randint(1, 114)
        n = rng.randint(1, AYAH_COUNTS[s - 1])
        want = ayah_id(s, n)
        mp3 = fetch(a.reciter, s, n)
        try:
            res, took = search(clip(mp3, 0.3, a.sec))
        except Exception as e:  # juda qisqa oyat — jim
            print(f"{s}:{n} xato: {e}")
            continue
        times.append(took)
        ids = [m["ayah_id"] for m in res["matches"]]
        ok1, ok3 = ids[:1] == [want], want in ids[:3]
        top1 += ok1
        top3 += ok3
        mark = "✅" if ok1 else ("🟡" if ok3 else "❌")
        print(f"{mark} {s}:{n} → {ids[:3]} {[m['score'] for m in res['matches'][:3]]}")
    k = len(times)
    print(f"\n{a.reciter}, {a.sec}s: top1 {top1}/{k} ({top1 / max(k, 1):.0%}), top3 {top3}/{k}, "
          f"o'rtacha javob {sum(times) / max(k, 1):.2f}s")  # fmt: skip


if __name__ == "__main__":
    main()
