"""HisnLabs Tajweed v2 o'rami: audio → fonetik skript (ONNX) → imam.py → so'zma-so'z natija.

`hear` — repodagi inference.hear bilan bir xil mantiq, lekin ONNX sessiyasi bir marta yuklanadi
(asl funksiya har chaqiruvda modelni qayta o'qiydi). Batafsil: NOTES.md.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tajweed_service.audio import SAMPLE_RATE
from tajweed_service.parse import refine

MODELS_DIR = Path(os.environ.get("TAJWEED_MODELS_DIR", Path(__file__).parent / "models"))
MODEL_NAME = "tajweed-v2-int8"
LEAD = int(SAMPLE_RATE * 0.4)  # o'qitish kliplari jimlik bilan boshlanib-tugaydi
MAX_SEC = 30.0
MIN_PROB, MIN_PROB_JALI = 0.3, 0.7  # repodagi inference.py qiymatlari


@dataclass
class Heard:
    script: str
    probs: list[float]
    times: list[float]


class Engine:
    def __init__(self, models_dir: Path = MODELS_DIR, threads: int = 2) -> None:
        import onnxruntime as ort
        from faster_whisper.feature_extractor import FeatureExtractor

        meta = json.loads((models_dir / "config.json").read_text(encoding="utf-8"))
        self.phonemes: list[str] = meta["phonemes"]
        self.riwayat: list[str] = meta["riwayat"]
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(str(models_dir / "model-int8.onnx"), opts, providers=["CPUExecutionProvider"])
        self.fe = FeatureExtractor(feature_size=80)
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import imam  # HF'dan yuklangan rule engine (models/imam.py)

        self.imam = imam
        _patch_imam(imam)
        self._lock = threading.Lock()  # FeatureExtractor thread-safe emas

    def hear(self, audio: np.ndarray, riwaya: int = 0) -> Heard:
        pad = np.zeros(LEAD, np.float32)
        x = np.concatenate([pad, audio.astype(np.float32), pad])
        with self._lock:
            mel = self.fe(x, padding=0)
        mel = mel[:, : min(3000, mel.shape[1] // 2 * 2)]
        lp = self.sess.run(None, {"mel": mel[None].astype(np.float32), "riwaya": np.array([riwaya], np.int64)})[0][0]
        ids = lp.argmax(-1)
        step = len(x) / SAMPLE_RATE / lp.shape[0]
        out: list[str] = []
        probs: list[float] = []
        times: list[float] = []
        prev = 0
        for t, i in enumerate(ids):  # CTC best path: blank = 0, takrorlar yig'iladi
            if i != prev and i != 0:
                out.append(self.phonemes[i - 1])
                probs.append(float(np.exp(lp[t, i])))
                times.append((t + 0.5) * step - LEAD / SAMPLE_RATE)
            prev = i
        last = [t for t, i in enumerate(ids) if i != 0]
        times.append(((last[-1] + 1) * step - LEAD / SAMPLE_RATE) if last else 0.0)
        return Heard("".join(out), probs, times)

    def judge(self, words: list[str], heard: Heard, riwaya: int = 0) -> list[dict]:
        name = self.riwayat[riwaya]
        ref = self.imam.recited(words, heard.script, riwaya=name)
        out = self.imam.listen(
            ref,
            heard.script,
            heard_probs=heard.probs,
            heard_times=heard.times,
            min_prob=MIN_PROB,
            min_prob_jali=MIN_PROB_JALI,
            langs=("en",),
        )
        script = heard.script.replace(" ", "")
        bounds = self.imam._boundaries(ref.phonemes, script)  # listen() ichida ham aynan shu hisoblanadi
        return refine(out, list(ref.spans), ref.phonemes, script, bounds)


def ayah_words(surah: int, ayah: int) -> list[str]:
    from quran_transcript import Aya

    return Aya(surah, ayah).get().uthmani.split(" ")


def _patch_imam(imam) -> None:  # type: ignore[no-untyped-def]
    """imam._run'ni chegarali qilish: ixfo tekshiruvida (imam.py, `_run(heard, hs, max(he, hs + 1), 'ں')`)
    yuqori chegara eshitilgan matn uzunligidan oshib ketishi mumkin — qori oyatni oxirigacha o'qimasa
    IndexError chiqadi. Boshqa chaqiruvlar allaqachon `min(len(heard), …)` bilan cheklangan."""
    if getattr(imam._run, "_bounded", False):
        return
    orig = imam._run

    def bounded(heard, a, b, c):  # type: ignore[no-untyped-def]
        return orig(heard, min(a, len(heard)), min(b, len(heard)), c)

    bounded._bounded = True  # type: ignore[attr-defined]
    imam._run = bounded
