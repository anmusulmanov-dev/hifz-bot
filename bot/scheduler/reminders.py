"""Eslatmalar (TZ 6.9).

Har daqiqada bitta ish: foydalanuvchining mahalliy vaqti `reminder_time` dan o'tgan va bugun hali eslatilmagan
bo'lsa — ertalabki xabar. Holat DB'da (`last_reminder_date`, `last_evening_date`), shuning uchun bot qayta
ishga tushsa ham hech narsa yo'qolmaydi va takrorlanmaydi; qisqa uzilishdan keyin kechikkan eslatma yuboriladi.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramNotFound, TelegramRetryAfter
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.config import get_settings
from bot.db import repo
from bot.db.models import User
from bot.handlers import flow
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.services.formatting import streaks

log = logging.getLogger(__name__)
CATCH_UP = dt.timedelta(hours=3)  # bundan ko'p kechiksa (masalan server uzoq o'chgan) eslatma yuborilmaydi


def morning_due(local_now: dt.datetime, reminder_time: dt.time, last_date: dt.date | None) -> bool:
    today = local_now.date()
    if last_date is not None and last_date >= today:
        return False
    at = dt.datetime.combine(today, reminder_time, tzinfo=local_now.tzinfo)
    return at <= local_now < at + CATCH_UP


def evening_due(local_now: dt.datetime, hour: int, last_date: dt.date | None, active_today: bool) -> bool:
    today = local_now.date()
    if active_today or (last_date is not None and last_date >= today):
        return False
    at = dt.datetime.combine(today, dt.time(hour, 0), tzinfo=local_now.tzinfo)
    return at <= local_now < at + CATCH_UP


async def _send(bot: Bot, user: User, text: str, **kw: object) -> bool:
    try:
        await bot.send_message(user.tg_id, text, **kw)  # type: ignore[arg-type]
        return True
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after)
        return await _send(bot, user, text, **kw)
    except (TelegramForbiddenError, TelegramNotFound):
        user.is_active = False  # botni bloklagan
        log.info("user %s blocked the bot: deactivated", user.id)
        return False


async def tick(bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], now: dt.datetime | None = None) -> int:
    s = get_settings()
    now = now or dt.datetime.now(dt.UTC)
    delay = 1 / max(1.0, s.broadcast_rate)
    sent = 0
    async with sessionmaker() as session:
        for user in await repo.reminder_candidates(session):
            local = repo.local_now(user, now)
            today = local.date()
            if morning_due(local, user.reminder_time, user.last_reminder_date):
                summary, empty = await flow.plan_text(session, user)
                user.last_reminder_date = today
                if not empty and await _send(
                    bot, user, t("remind.morning", summary=summary), reply_markup=ikb.today_start()
                ):
                    sent += 1
                    await asyncio.sleep(delay)
            elif local.hour >= s.evening_reminder_hour:
                lg = await repo.day_log(session, user.id, today)
                active = bool(lg and (lg.new_count + lg.review_count + lg.recite_count) > 0)
                if evening_due(local, s.evening_reminder_hour, user.last_evening_date, active):
                    user.last_evening_date = today
                    streak, _ = streaks(await repo.active_days(session, user.id), today)
                    text = t("remind.evening_streak", streak=streak) if streak else t("remind.evening")
                    if await _send(bot, user, text):
                        sent += 1
                        await asyncio.sleep(delay)
            await session.commit()
    return sent


def setup(bot: Bot, sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIOScheduler:
    sched = AsyncIOScheduler(timezone="UTC")

    async def job() -> None:
        try:
            await tick(bot, sessionmaker)
        except Exception:
            log.exception("reminder tick failed")

    sched.add_job(job, "cron", second=5, id="reminders", max_instances=1, coalesce=True, misfire_grace_time=50)
    return sched
