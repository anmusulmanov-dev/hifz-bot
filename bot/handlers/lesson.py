"""/bugun, /takror va dars/takror kartochkalari tugmalari (TZ 6.2, 6.3)."""

from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db import repo
from bot.db.models import User
from bot.handlers import flow
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Lesson, Review

router = Router(name="lesson")

GRADE_ICON = {"good": "✅", "hard": "🤏", "fail": "❌"}


async def _need_user(message: Message, user: User | None) -> bool:
    if user is None or not user.onboarded:
        await message.answer(t("need_start"))
        return False
    return True


@router.message(Command("bugun"))
async def cmd_today(message: Message, session: AsyncSession, user: User | None) -> None:
    if not await _need_user(message, user):
        return
    assert user is not None
    text, empty = await flow.plan_text(session, user)
    if empty:
        await message.answer(t("today.nothing"), reply_markup=ikb.more_new())
        return
    await message.answer(text, reply_markup=ikb.today_start())


@router.message(Command("takror"))
async def cmd_review(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if not await _need_user(message, user):
        return
    assert user is not None
    await state.update_data(mode="review")
    await flow.advance(bot, session, quran, state, message.chat.id, user, reviews_only=True)


@router.callback_query(Lesson.filter(F.action == "start"))
async def on_start(
    cb: CallbackQuery, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None or cb.message is None:
        await cb.answer(t("need_start"), show_alert=True)
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await state.update_data(mode="today")
    await flow.advance(bot, session, quran, state, cb.message.chat.id, user)


@router.callback_query(Lesson.filter(F.action == "more"))
async def on_more(
    cb: CallbackQuery, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await flow.add_extra(state, user)
    await state.update_data(mode="today")
    await flow.advance(bot, session, quran, state, cb.message.chat.id, user)


@router.callback_query(Lesson.filter(F.action == "learned"))
async def on_learned(
    cb: CallbackQuery,
    callback_data: Lesson,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if user is None or cb.message is None:
        return
    today = repo.local_today(user)
    added = await repo.mark_learned(session, quran, user, callback_data.ayah, today)
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    if added:
        (key,) = await repo.ayah_keys(session, [callback_data.ayah])
        await flow.remember_learned(state, user, callback_data.ayah)
        await bot.send_message(
            cb.message.chat.id, t("card.learned", surah=escape(quran.surah_names[key[0]]), ayah=key[1])
        )
    await session.flush()
    await flow.celebrate(bot, session, quran, cb.message.chat.id, user)
    await flow.advance(bot, session, quran, state, cb.message.chat.id, user)


@router.callback_query(Lesson.filter(F.action == "next"))
async def on_next(
    cb: CallbackQuery,
    callback_data: Lesson,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer(t("card.skipped"))
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await flow.remember_skip(state, user, callback_data.ayah)
    await flow.advance(bot, session, quran, state, cb.message.chat.id, user)


@router.callback_query(Lesson.filter(F.action == "repeat"))
async def on_repeat(
    cb: CallbackQuery, callback_data: Lesson, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer(t("audio.preparing"))
    (key,) = await repo.ayah_keys(session, [callback_data.ayah])
    caption = t("card.repeat_caption", surah=quran.surah_names[key[0]], ayah=key[1], n=user.repeat_count)
    await flow.send_audio(
        bot, session, cb.message.chat.id, user, callback_data.ayah, repeat=user.repeat_count, caption=caption
    )


@router.callback_query(Review.filter(F.action == "show"))
async def on_show(
    cb: CallbackQuery,
    callback_data: Review,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await flow.send_ayah(
        bot,
        session,
        quran,
        cb.message.chat.id,
        user,
        callback_data.ayah,
        reply_markup=ikb.review_grade(callback_data.ayah),
    )


@router.callback_query(Review.filter(F.action == "audio"))
async def on_review_audio(
    cb: CallbackQuery, callback_data: Review, bot: Bot, session: AsyncSession, user: User | None
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await flow.send_audio(bot, session, cb.message.chat.id, user, callback_data.ayah)


@router.callback_query(Review.filter(F.action.in_({"good", "hard", "fail"})))
async def on_grade(
    cb: CallbackQuery,
    callback_data: Review,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if user is None or cb.message is None:
        return
    today = repo.local_today(user)
    row = await repo.grade(session, user, callback_data.ayah, callback_data.action, today)  # type: ignore[arg-type]
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    if row is not None:
        await bot.send_message(
            cb.message.chat.id,
            t(
                "review.graded",
                icon=GRADE_ICON[callback_data.action],
                days=row.interval_days,
                date=row.due_date.strftime("%d.%m"),
            ),
        )
    await session.flush()
    reviews_only = (await state.get_data()).get("mode") == "review"
    await flow.advance(bot, session, quran, state, cb.message.chat.id, user, reviews_only=reviews_only)
