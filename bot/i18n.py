"""Matnlar: bot/locales/<lang>.json. Kalit topilmasa — kalitning o'zi qaytadi (testlar buni ushlaydi)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_LANG = "uz"


@lru_cache
def load(lang: str = DEFAULT_LANG) -> dict[str, str]:
    path = LOCALES_DIR / f"{lang}.json"
    if not path.exists():
        path = LOCALES_DIR / f"{DEFAULT_LANG}.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {k: "\n".join(v) if isinstance(v, list) else v for k, v in data.items()}


def t(key: str, lang: str = DEFAULT_LANG, /, **kwargs: Any) -> str:
    text = load(lang).get(key) or load(DEFAULT_LANG).get(key) or key
    return text.format(**kwargs) if kwargs else text
