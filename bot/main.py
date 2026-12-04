from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
from html import escape

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand, ErrorEvent, MenuButtonWebApp, WebAppInfo

from bot.config import get_settings
from bot.db import repo
from bot.db.session import make_engine, make_sessionmaker
from bot.handlers import admin, groups, lesson, progress, recite, settings, start
from bot.handlers import help as help_h
from bot.i18n import t
from bot.middlewares import DbMiddleware
from bot.scheduler import reminders
from bot.services import audio, tajweed_client

log = logging.getLogger("bot")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            data["exc"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)


def setup_logging(level: str) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[h], force=True)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)  # har daqiqalik "job executed" shovqini


COMMANDS = [
    ("bugun", "Bugungi dars"),
    ("takror", "Takrorlar"),
    ("progress", "Progress va streak"),
    ("tekshir", "Oyatni o'qib tekshirish: /tekshir 2:255"),
    ("sura", "Sura va oyatni tanlash"),
    ("imtihon", "Yodlanganlardan tasodifiy imtihon"),
    ("vazifalar", "Ustoz bergan vazifalar"),
    ("guruhlarim", "Guruhlar (ustoz-shogird)"),
    ("sozlamalar", "Sozlamalar"),
    ("yordam", "Yordam va manbalar"),
]


async def main() -> None:
    s = get_settings()
    setup_logging(s.log_level)
    if not s.bot_token:
        raise SystemExit("BOT_TOKEN is not set (.env)")

    engine = make_engine(s.database_url)
    sessionmaker = make_sessionmaker(engine)
    async with sessionmaker() as session:
        quran = await repo.load_quran(session)
    log.info("quran loaded: %d ayahs", quran.index.total)

    bot = Bot(s.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=RedisStorage.from_url(s.redis_url))
    dp["quran"] = quran
    dp.update.outer_middleware(DbMiddleware(sessionmaker))
    routers = (
        start.router,
        lesson.router,
        progress.router,
        settings.router,
        help_h.router,
        groups.router,
        admin.router,
        recite.router,  # oxirida: holatsiz ovozli xabarlarni ushlaydi
    )
    for r in routers:
        dp.include_router(r)

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        log.exception("update failed", exc_info=event.exception)
        upd = event.update
        chat = (upd.message and upd.message.chat.id) or (
            upd.callback_query and upd.callback_query.message and upd.callback_query.message.chat.id
        )
        if chat:
            with contextlib.suppress(Exception):
                await bot.send_message(chat, t("error.generic"))
        if s.admin_tg_id:
            try:
                await bot.send_message(s.admin_tg_id, f"⚠️ <code>{escape(repr(event.exception))[:3500]}</code>")
            except Exception:
                log.warning("cannot notify admin")
        return True

    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in COMMANDS])
    if s.webapp_url:  # chat pastidagi menyu tugmasi Mini App'ni ochadi
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="📱 Ilova", web_app=WebAppInfo(url=s.webapp_url))
        )
    if s.admin_tg_id:  # bot qayta ishga tushganini admin bilsin (kutilmagan qulashlarni ko'rish uchun)
        with contextlib.suppress(Exception):
            await bot.send_message(s.admin_tg_id, "🟢 Bot ishga tushdi")
    sched = reminders.setup(bot, sessionmaker)
    sched.start()
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        sched.shutdown(wait=False)
        await audio.close()
        await tajweed_client.close()
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
