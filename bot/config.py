from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# everyayah.com papkalari (2026-12-02 da haqiqiy URL bilan tekshirilgan: .../<papka>/001001.mp3 → 200)
RECITERS: dict[str, str] = {
    "Alafasy_128kbps": "Mishari Alafasy",
    "Husary_128kbps": "Mahmud Xalil Husariy",
    "Minshawy_Murattal_128kbps": "Muhammad Siddiq Minshoviy (murattal)",
    "Abdul_Basit_Murattal_192kbps": "Abdulbosit Abdussamad (murattal)",
}
EVERYAYAH_URL = "https://everyayah.com/data/{reciter}/{surah:03d}{ayah:03d}.mp3"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: str = ""
    admin_tg_id: int | None = None
    database_url: str = "postgresql+asyncpg://hifz:hifz@postgres:5432/hifz"
    redis_url: str = "redis://redis:6379/0"
    tajweed_service_url: str = "http://tajweed:8000"
    tajweed_max_concurrency: int = 2
    default_timezone: str = "Asia/Tashkent"
    default_reciter: str = "Alafasy_128kbps"
    log_level: str = "INFO"
    evening_reminder_hour: int = Field(default=21, ge=0, le=23)
    webapp_url: str = ""  # Mini App manzili (https://hifz.laern.net.uz); bo'sh bo'lsa menyu tugmasi qo'yilmaydi
    broadcast_rate: float = 25.0  # xabar/soniya (Telegram cheklovi ~30)

    @field_validator("admin_tg_id", mode="before")
    @classmethod
    def _empty_is_none(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v


@lru_cache
def get_settings() -> Settings:
    return Settings()
