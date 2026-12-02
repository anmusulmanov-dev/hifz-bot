"""Kunlik dars oqimi: avval takror (due), keyin yangi oyatlar, oxirida bog'lab yodlash.

Holat asosan DB'da (user_ayah, daily_log) — oqim "holatsiz": har qadamda keyingi kartochka qayta hisoblanadi.
FSM (Redis) da faqat bugungi kun uchun: o'tkazib yuborilgan oyatlar va bugun yodlanganlar (bog'lash uchun).
"""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db import repo
from bot.db.models import User
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.services import audio, formatting
from bot.services.lesson import day_plan

log = logging.getLogger(__name__)


async def _day_state(state: FSMContext, today: str) -> dict:
    data = await state.get_data()
    day = data.get("day") or {}
    if day.get("date") != today:
        day = {"date": today, "skip": [], "learned": [], "linked": False}
        await state.update_data(day=day)
    return day


async def _save_day(state: FSMContext, day: dict) -> None:
    await state.update_data(day=day)


async def plan_text(session: AsyncSession, user: User) -> tuple[str, bool]:
    today = repo.local_today(user)
    lg = await repo.day_log(session, user.id, today)
    plan = day_plan(
        user.daily_new_ayahs,
        lg.new_count if lg else 0,
        await repo.count_due(session, user.id, today),
        user.review_limit,
        lg.review_count if lg else 0,
    )
    return t("today.summary", new=plan.new, reviews=plan.reviews), plan.empty


async def send_audio(
    bot: Bot,
    session: AsyncSession,
    chat_id: int,
    user: User,
    ayah_id: int,
    repeat: int = 1,
    caption: str | None = None,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """Oyat audiosi (×repeat). Avval file_id keshidan; bo'lmasa yasab yuboriladi va file_id saqlanadi."""
    file_id = await repo.cached_file_id(session, user.reciter, ayah_id, repeat)
    if file_id:
        try:
            await bot.send_audio(chat_id, file_id, caption=caption, reply_markup=reply_markup)
            return True
        except TelegramBadRequest:
            log.warning("stale file_id for %s/%s/%s", user.reciter, ayah_id, repeat)
    (key,) = await repo.ayah_keys(session, [ayah_id])
    await bot.send_chat_action(chat_id, ChatAction.UPLOAD_VOICE)
    try:
        if repeat == 1:
            data = await audio.fetch_mp3(user.reciter, *key)
        else:
            data = await audio.repeated(user.reciter, *key, repeat)
    except audio.AudioUnavailable as e:
        log.warning("audio unavailable %s %s: %s", user.reciter, key, e)
        await bot.send_message(chat_id, t("audio.unavailable"), reply_markup=reply_markup)
        return False
    name = f"{key[0]:03d}{key[1]:03d}" + (f"x{repeat}" if repeat > 1 else "")
    msg = await bot.send_audio(
        chat_id,
        BufferedInputFile(data, f"{name}.mp3"),
        caption=caption,
        title=f"{key[0]}:{key[1]}" + (f" ×{repeat}" if repeat > 1 else ""),
        performer=user.reciter.split("_")[0],
        reply_markup=reply_markup,
    )
    if msg.audio:
        await repo.save_file_id(session, user.reciter, ayah_id, repeat, msg.audio.file_id)
    return True


async def send_new_card(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, ayah_id: int
) -> None:
    view = await repo.ayah_view(session, quran, user, ayah_id)
    for text in formatting.ayah_card(view):
        await bot.send_message(chat_id, text)
    await send_audio(bot, session, chat_id, user, ayah_id, reply_markup=ikb.new_card(ayah_id, user.repeat_count))


async def send_review_card(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, ayah_id: int, i: int, n: int
) -> None:
    view = await repo.ayah_view(session, quran, user, ayah_id)
    await bot.send_message(chat_id, formatting.review_card(view, i, n), reply_markup=ikb.review_hidden(ayah_id))


async def advance(
    bot: Bot,
    session: AsyncSession,
    quran: repo.QuranCache,
    state: FSMContext,
    chat_id: int,
    user: User,
    reviews_only: bool = False,
) -> None:
    """Keyingi kartochkani yuborish."""
    today = repo.local_today(user)
    day = await _day_state(state, today.isoformat())
    lg = await repo.day_log(session, user.id, today)
    done_new, done_rev = (lg.new_count, lg.review_count) if lg else (0, 0)

    # 1) takror
    rev_left = user.review_limit - done_rev
    due = await repo.due_ayah_ids(session, user.id, today, min(1, rev_left))
    if due:
        remaining = min(await repo.count_due(session, user.id, today), rev_left)
        await send_review_card(bot, session, quran, chat_id, user, due[0], done_rev + 1, done_rev + remaining)
        return
    if rev_left <= 0 and await repo.count_due(session, user.id, today):
        await bot.send_message(chat_id, t("review.limit", limit=user.review_limit))
    if reviews_only:
        await bot.send_message(chat_id, t("review.done") if done_rev else t("review.none"))
        return

    # 2) yangi dars
    if done_new < user.daily_new_ayahs:
        nxt = await repo.next_new_ayah_ids(session, quran, user, 1, set(day["skip"]))
        if nxt:
            await send_new_card(bot, session, quran, chat_id, user, nxt[0])
            return
        if not day["skip"]:
            await bot.send_message(chat_id, t("today.quran_done"))
            return

    # 3) bog'lab yodlash (bugun ≥ 2 oyat yodlangan bo'lsa)
    learned = day["learned"]
    if len(learned) >= 2 and not day["linked"]:
        day["linked"] = True
        await _save_day(state, day)
        await send_link(bot, session, quran, chat_id, user, learned)
    await bot.send_message(chat_id, t("today.nothing"))


async def send_link(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, ayah_ids: list[int]
) -> None:
    """Bog'lab yodlash: bugungi oyatlar 3 tadan guruhlab, birga eshittiriladi."""
    await bot.send_message(chat_id, t("link.intro"))
    for i in range(0, len(ayah_ids), 3):
        group = ayah_ids[i : i + 3]
        keys = await repo.ayah_keys(session, group)
        caption = t("link.caption", range=formatting.ayah_range(quran.surah_names, keys))
        await bot.send_chat_action(chat_id, ChatAction.UPLOAD_VOICE)
        try:
            data = await audio.joined(user.reciter, keys)
        except audio.AudioUnavailable:
            await bot.send_message(chat_id, t("audio.unavailable"))
            return
        contiguous = group == list(range(group[0], group[0] + len(group)))
        markup = ikb.link_recite(group[0], group[-1]) if contiguous else None
        await bot.send_audio(
            chat_id, BufferedInputFile(data, "link.mp3"), caption=caption, title=caption, reply_markup=markup
        )


async def remember_learned(state: FSMContext, user: User, ayah_id: int) -> None:
    day = await _day_state(state, repo.local_today(user).isoformat())
    if ayah_id not in day["learned"]:
        day["learned"].append(ayah_id)
    await _save_day(state, day)


async def remember_skip(state: FSMContext, user: User, ayah_id: int) -> None:
    day = await _day_state(state, repo.local_today(user).isoformat())
    if ayah_id not in day["skip"]:
        day["skip"].append(ayah_id)
    await _save_day(state, day)
