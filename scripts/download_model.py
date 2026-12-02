"""HisnLabs Tajweed v2 model fayllarini Hugging Face'dan yuklab olish.

Yuklanadi: int8 ONNX modeli, config.json (fonema ro'yxati) va imam.py (rule engine).
Revision qattiq belgilangan: model yoki engine yangilansa, natija formati buzilmasin.

    python scripts/download_model.py [--dest tajweed_service/models] [--revision <sha>]
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

REPO_ID = "Hisnlabs/tajweed-v2"
# 2026-11-06 holati. Yangilashdan oldin NOTES.md dagi interfeysni qayta tekshiring.
REVISION = "b3b0503d32b4d9a8a0447880b4564fd3e9d69c15"
FILES = ("onnx/model-int8.onnx", "config.json", "imam.py", "LICENSE")
OPTIONAL = {"LICENSE"}


def download(dest: Path, revision: str = REVISION) -> None:
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import EntryNotFoundError

    dest.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        target = dest / Path(name).name
        if target.exists():
            print(f"bor: {target}")
            continue
        try:
            path = hf_hub_download(REPO_ID, name, revision=revision)
        except EntryNotFoundError:
            if name in OPTIONAL:
                continue
            raise
        shutil.copyfile(path, target)
        print(f"yuklandi: {target} ({target.stat().st_size // 1024} KB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", default="tajweed_service/models", type=Path)
    ap.add_argument("--revision", default=REVISION)
    a = ap.parse_args()
    download(a.dest, a.revision)


if __name__ == "__main__":
    main()
