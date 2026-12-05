"""Kunlik dars oqimi: avval takror (due), keyin yangi oyatlar, oxirida bog'lab yodlash.

Holat asosan DB'da (user_ayah, daily_log) — oqim "holatsiz": har qadamda keyingi kartochka qayta hisoblanadi.
FSM (Redis) da faqat bugungi kun uchun: o'tkazib yuborilgan oyatlar va bugun yodlanganlar (bog'lash uchun).
"""

from __future__ import annotations

import asyncio
import logging
from html import escape
from typing import Any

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
from bot.services import audio, formatting, render
from bot.services.lesson import day_plan, hint_words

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
    text = t("today.summary", new=plan.new, reviews=plan.reviews)
    if user.sabqi_days or user.manzil_pages:
        from bot.services import hifz

        sabqi = hifz.sabqi_ids(await repo.learned_dates(session, user), today, user.sabqi_days)
        pages = hifz.manzil_pages(await repo.learned_per_page(session, user.id), await repo.page_totals(session))
        manzil, _, _ = hifz.manzil_today(pages, user.manzil_page, user.manzil_pages)
        if (sabqi and not (lg and lg.sabqi_done)) or (manzil and not (lg and lg.manzil_done)):
            text += "\n" + t("today.revision", sabqi=len(sabqi), manzil=len(manzil))
    return text, plan.empty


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


CAPTION_LIMIT = 1024


async def _images(bot: Bot, session: AsyncSession, chat_id: int, key: str, make: Any) -> list[str | bytes]:
    """Keshdagi file_id lar yoki yangi chizilgan PNG lar (make() → list[bytes], alohida oqimda)."""
    cached = await repo.cached_images(session, key)
    if cached:
        return list(cached)
    await bot.send_chat_action(chat_id, ChatAction.UPLOAD_PHOTO)
    return list(await asyncio.to_thread(make))


async def _send_photos(
    bot: Bot,
    session: AsyncSession,
    chat_id: int,
    key: str,
    photos: list[str | bytes],
    caption: str | None,
    reply_markup: InlineKeyboardMarkup | None,
) -> None:
    for i, ph in enumerate(photos):
        last = i == len(photos) - 1
        media = ph if isinstance(ph, str) else BufferedInputFile(ph, f"{key.replace(':', '_')}_{i}.png")
        msg = await bot.send_photo(
            chat_id, media, caption=caption if i == 0 else None, reply_markup=reply_markup if last else None
        )
        if isinstance(ph, bytes) and msg.photo:
            await repo.save_image(session, f"{key}:{i}", msg.photo[-1].file_id)


async def send_ayah(
    bot: Bot,
    session: AsyncSession,
    quran: repo.QuranCache,
    chat_id: int,
    user: User,
    ayah_id: int,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Oyat kartasi. Rasm rejimida arabcha matn katta, tajvid ranglari bilan chiziladi; sarlavha, transliteratsiya
    va tarjima rasm izohida (sig'masa — alohida xabarda). Matn rejimida — oddiy matn."""
    view = await repo.ayah_view(session, quran, user, ayah_id)
    if not view.as_image:
        texts = formatting.ayah_card(view)
        for k, text in enumerate(texts):
            await bot.send_message(chat_id, text, reply_markup=reply_markup if k == len(texts) - 1 else None)
        return
    markup = view.text_tajweed or view.text_uthmani
    photos = await _images(bot, session, chat_id, f"ayah:{ayah_id}:c2", lambda: render.render(markup, view.ayah_number))
    head = formatting.header(view)
    caption = "\n\n".join([head, *formatting.extras(view)])
    if len(caption) <= CAPTION_LIMIT:
        await _send_photos(bot, session, chat_id, f"ayah:{ayah_id}:c2", photos, caption, reply_markup)
        return
    await _send_photos(bot, session, chat_id, f"ayah:{ayah_id}:c2", photos, head, None)
    texts = formatting.pack(formatting.extras(view))
    for k, text in enumerate(texts):
        await bot.send_message(chat_id, text, reply_markup=reply_markup if k == len(texts) - 1 else None)


async def celebrate(bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User) -> None:
    """Yangi yutuqlar bo'lsa — tabrik xabari."""
    from bot.services.hifz import describe

    for code in await repo.check_achievements(session, quran, user):
        a = describe(code, quran.surah_names)
        await bot.send_message(chat_id, t("ach.new", icon=a.icon, title=escape(a.title)))


async def send_new_card(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, ayah_id: int
) -> None:
    await send_ayah(bot, session, quran, chat_id, user, ayah_id)
    await send_audio(bot, session, chat_id, user, ayah_id, reply_markup=ikb.new_card(ayah_id, user.repeat_count))


async def send_review_card(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, ayah_id: int, i: int, n: int
) -> None:
    view = await repo.ayah_view(session, quran, user, ayah_id)
    if not view.as_image or len(view.words) <= 1:
        await bot.send_message(chat_id, formatting.review_card(view, i, n), reply_markup=ikb.review_hidden(ayah_id))
        return
    hint = hint_words(view.words) + " …"
    photos = await _images(bot, session, chat_id, f"hint:{ayah_id}", lambda: render.render(hint, colored=False))
    caption = t("review.card_img", i=i, n=n, surah=escape(view.surah_name), ayah=view.ayah_number)
    await _send_photos(bot, session, chat_id, f"hint:{ayah_id}", photos, caption, ikb.review_hidden(ayah_id))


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

    # 2) yangi dars (kunlik hajm + bugun "➕ Yana bir oyat" bilan qo'shilganlar)
    if done_new < user.daily_new_ayahs + int(day.get("extra", 0)):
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
    await bot.send_message(chat_id, t("today.nothing"), reply_markup=ikb.more_new())


async def add_extra(state: FSMContext, user: User) -> None:
    """➕ Yana bir oyat: bugungi yangi oyatlar chegarasini 1 taga oshirish."""
    day = await _day_state(state, repo.local_today(user).isoformat())
    day["extra"] = int(day.get("extra", 0)) + 1
    await _save_day(state, day)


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
