"""Handlerlar uchun umumiy yordamchilar (kiritilgan qiymatlarni tekshirish — sof funksiyalar)."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bot.config import RECITERS
from bot.db.models import User
from bot.i18n import t

_TIME = re.compile(r"^\s*([01]?\d|2[0-3])[:.\s]?([0-5]\d)\s*$")


def parse_time(text: str) -> dt.time | None:
    """'5:30', '05:30', '0530', '5.30' → time; noto'g'ri bo'lsa None."""
    m = _TIME.match(text or "")
    return dt.time(int(m.group(1)), int(m.group(2))) if m else None


def parse_tz(text: str) -> str | None:
    name = (text or "").strip()
    if not name or ("/" not in name and name.upper() != "UTC"):
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return name


def parse_int(text: str, lo: int, hi: int) -> int | None:
    try:
        n = int((text or "").strip())
    except ValueError:
        return None
    return n if lo <= n <= hi else None


def translation_label(user: User) -> str:
    if not user.show_translation or user.translation == "none":
        return t("tr.none")
    return t(f"tr.{user.translation}")


def start_label(user: User, surah_names: dict[int, str]) -> str:
    return f"{surah_names.get(user.start_surah, user.start_surah)} · {t('dir.' + user.direction)}"


def summary_kwargs(user: User, surah_names: dict[int, str]) -> dict[str, object]:
    return {
        "daily": user.daily_new_ayahs,
        "reciter": RECITERS.get(user.reciter, user.reciter),
        "time": user.reminder_time.strftime("%H:%M"),
        "tz": user.timezone,
        "translation": translation_label(user),
        "translit": t("on") if user.show_transliteration else t("off"),
        "arabic": t("arabic.text_short") if user.arabic_mode == "text" else t("arabic.image_short"),
        "repeat": user.repeat_count,
        "limit": user.review_limit,
        "direction": t("dir." + user.direction),
        "start": start_label(user, surah_names),
    }
