"""Eslatmalar (TZ 6.9).

Har daqiqada bitta ish: foydalanuvchining mahalliy vaqti `reminder_time` dan o'tgan va bugun hali eslatilmagan
bo'lsa — ertalabki xabar. Holat DB'da (`last_reminder_date`, `last_evening_date`), shuning uchun bot qayta
ishga tushsa ham hech narsa yo'qolmaydi va takrorlanmaydi; qisqa uzilishdan keyin kechikkan eslatma yuboriladi.
Yakshanba 20:00 dan keyin — haftalik hisobot (`last_weekly_date`).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from pathlib import Path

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
from bot.services.monitor import HEARTBEAT_KEY, HEARTBEAT_TTL, Monitors, alert_text
from bot.services.stats import active_in_last, activity_bar, top_errors, week_summary, weekly_due
from bot.texts.tajweed_uz import rule_name

log = logging.getLogger(__name__)
HEARTBEAT = Path("/tmp/hifz-heartbeat")
SUBMISSION_DAYS = 30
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
                tasks = await task_lines(session, user, today)
                if tasks:
                    summary += "\n\n" + tasks
                if (not empty or tasks) and await _send(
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
            if user.is_active and weekly_due(local, user.last_weekly_date):
                user.last_weekly_date = today
                if await _send(bot, user, await weekly_text(session, user, today, now)):
                    sent += 1
                    await asyncio.sleep(delay)
            await session.commit()
    return sent


async def task_lines(session: AsyncSession, user: User, today: dt.date) -> str:
    """Bugun/ertaga muddati tugaydigan, hali to'liq bajarilmagan vazifalar."""
    from html import escape

    from bot.services.formatting import ayah_range

    lines = []
    for tk, g in await repo.tasks_due_soon(session, user.id, today):
        done = await repo.task_done_ayahs(session, user.id, tk)
        total = tk.ayah_to - tk.ayah_from + 1
        if len(done) >= total:
            continue
        keys = await repo.ayah_keys(
            session, [tk.ayah_from, tk.ayah_to] if tk.ayah_to != tk.ayah_from else [tk.ayah_from]
        )
        names = {s: n for s, n in (await _surah_names(session)).items()}
        when = t("task.today") if tk.due_date <= today else t("task.tomorrow")
        lines.append(
            t(
                "task.remind",
                range=escape(ayah_range(names, keys)),
                when=when,
                done=len(done),
                total=total,
                group=escape(g.name),
            )
        )
    return "\n".join(lines)


async def _surah_names(session: AsyncSession) -> dict[int, str]:
    from sqlalchemy import select

    from bot.db.models import Surah

    return {i: n for i, n in (await session.execute(select(Surah.id, Surah.name_uz))).all()}


async def weekly_text(session: AsyncSession, user: User, today: dt.date, now: dt.datetime) -> str:
    """Haftalik hisobot (dushanba–yakshanba)."""
    start = today - dt.timedelta(days=6)
    logs = await repo.logs_between(session, user.id, start, today)
    since = now - dt.timedelta(days=7)
    week = week_summary(
        [(lg.new_count, lg.review_count, lg.recite_count) for lg in logs],
        await repo.scores_since(session, user.id, since),
        sum(1 for lg in logs if lg.new_count + lg.review_count + lg.recite_count > 0),
    )
    title = t("weekly.title", start=start.strftime("%d.%m"), end=today.strftime("%d.%m"))
    if week.active_days == 0:
        return f"{title}\n\n{t('weekly.empty')}"
    days = await repo.active_days(session, user.id)
    body = t(
        "weekly.body",
        new=week.new,
        reviews=week.reviews,
        recitations=week.recitations,
        avg=t("weekly.avg", avg=week.avg_score) if week.avg_score is not None else "",
        days=week.active_days,
        bar=activity_bar(active_in_last(days, today, 7)),
        streak=streaks(days, today)[0],
        learned=await repo.learned_count(session, user.id),
    )
    text = f"{title}\n\n{body}"
    top = top_errors(await repo.rule_errors_since(session, user.id, since), 1)
    if top:
        text += "\n\n" + t("weekly.top", name=rule_name(top[0][0]), n=top[0][1])
    return text


def setup(bot: Bot, sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIOScheduler:
    sched = AsyncIOScheduler(timezone="UTC")

    async def job() -> None:
        try:
            await tick(bot, sessionmaker)
        except Exception:
            log.exception("reminder tick failed")
        HEARTBEAT.write_text(str(dt.datetime.now(dt.UTC).timestamp()))  # docker healthcheck uchun

    sched.add_job(job, "cron", second=5, id="reminders", max_instances=1, coalesce=True, misfire_grace_time=50)
    monitors = Monitors()

    async def watch() -> None:
        try:
            await watch_services(bot, monitors)
        except Exception:
            log.exception("monitor failed")

    sched.add_job(watch, "cron", second=35, id="monitor", max_instances=1, coalesce=True, misfire_grace_time=50)
    sched.add_job(cleanup_submissions, "cron", hour=3, minute=10, args=[sessionmaker], id="cleanup")
    return sched


async def watch_services(bot: Bot, monitors: Monitors) -> None:
    """Yurak urishini Redis'ga yozish va tajvid servisi hamda Mini App'ni tekshirish."""
    import httpx
    from redis.asyncio import Redis

    from bot.services import tajweed_client

    s = get_settings()
    redis = Redis.from_url(s.redis_url)
    try:
        await redis.set(HEARTBEAT_KEY, dt.datetime.now(dt.UTC).isoformat(), ex=HEARTBEAT_TTL)
    finally:
        await redis.aclose()
    checks = {"tajweed": await tajweed_client.health()}
    if s.webapp_url:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get("http://webapp:8000/healthz")
                checks["webapp"] = r.status_code == 200
        except httpx.HTTPError:
            checks["webapp"] = False
    for name, ok in checks.items():
        ev = monitors.check(name, ok)
        if ev and s.admin_tg_id:
            try:
                await bot.send_message(s.admin_tg_id, alert_text(name, ev))
            except Exception:
                log.warning("cannot alert admin")


async def cleanup_submissions(sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    """Ustozga yuborilgan ovozlarni SUBMISSION_DAYS kundan keyin o'chirish (natija qoladi, ovoz o'chadi)."""
    from sqlalchemy import update

    from bot.db.models import Submission

    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=SUBMISSION_DAYS)
    async with sessionmaker() as session:
        await session.execute(
            update(Submission).where(Submission.created_at < cutoff).values(audio=None, tg_file_ids=None)
        )
        await session.commit()
