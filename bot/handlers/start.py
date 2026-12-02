"""/start — onboarding (TZ 6.1): boshlash joyi → kunlik hajm → qori → eslatma vaqti → vaqt zonasi → tarjima."""

from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import RECITERS, get_settings
from bot.db import repo
from bot.db.models import User
from bot.handlers import flow, groups
from bot.handlers.common import parse_int, parse_time, parse_tz, summary_kwargs
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Onb, Sample, SurahPick

router = Router(name="start")

JUZ30_START = 78  # An-Naba
SAMPLE_AYAH_ID = 6222  # Al-Ixlos 112:1 (global ID)


class OnbState(StatesGroup):
    daily_custom = State()
    time_custom = State()
    tz_custom = State()


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    state: FSMContext,
) -> None:
    s = get_settings()
    tg = message.from_user
    assert tg is not None
    user = await repo.get_or_create_user(
        session, tg.id, tg.first_name, tg.username, {"timezone": s.default_timezone, "reciter": s.default_reciter}
    )
    await state.set_state(None)
    name = escape(tg.first_name or "")
    args = command.args or ""
    if args.startswith(groups.INVITE_PREFIX):  # t.me/<bot>?start=g_<kod> — guruhga taklif
        await groups.join_by_code(bot, session, message, user, args[len(groups.INVITE_PREFIX) :])
    if user.onboarded:
        await message.answer(t("start.welcome_back", name=name))
        return
    await message.answer(t("start.welcome", name=name, disclaimer=t("disclaimer")))
    await message.answer(t("onb.start_q"), reply_markup=ikb.start_choice())


async def _ask_daily(message: Message) -> None:
    await message.answer(t("onb.daily_q"), reply_markup=ikb.daily())


@router.callback_query(Onb.filter(F.step == "start"))
async def on_start_choice(cb: CallbackQuery, callback_data: Onb, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    if callback_data.value == "fatiha":
        user.start_surah, user.direction = 1, "forward"
    else:
        user.start_surah, user.direction = JUZ30_START, "backward"
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)
    await _ask_daily(cb.message)  # type: ignore[arg-type]


@router.callback_query(SurahPick.filter(F.ctx == "onb"))
async def on_surah_pick(cb: CallbackQuery, callback_data: SurahPick, user: User | None, quran: repo.QuranCache) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    if not callback_data.surah:
        await cb.message.edit_text(  # type: ignore[union-attr]
            t("onb.choose_surah", page=callback_data.page + 1, pages=ikb.surah_pages_total()),
            reply_markup=ikb.surah_page(quran.surah_names, "onb", callback_data.page),
        )
        return
    user.start_surah = callback_data.surah
    await cb.message.edit_text(t("onb.direction_q"), reply_markup=ikb.direction("onb"))  # type: ignore[union-attr]


@router.callback_query(Onb.filter(F.step == "dir"))
async def on_direction(cb: CallbackQuery, callback_data: Onb, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    user.direction = "forward" if callback_data.value == "forward" else "backward"
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await _ask_daily(cb.message)  # type: ignore[arg-type]


@router.callback_query(Onb.filter(F.step == "daily"))
async def on_daily(cb: CallbackQuery, callback_data: Onb, user: User | None, state: FSMContext) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    if callback_data.value == "custom":
        await state.set_state(OnbState.daily_custom)
        await cb.message.answer(t("onb.daily_ask"))
        return
    user.daily_new_ayahs = int(callback_data.value)
    await cb.message.answer(t("onb.reciter_q"), reply_markup=ikb.reciters("onb"))


@router.message(OnbState.daily_custom)
async def on_daily_custom(message: Message, user: User | None, state: FSMContext) -> None:
    n = parse_int(message.text or "", 1, 50)
    if user is None:
        return
    if n is None:
        await message.answer(t("onb.daily_invalid"))
        return
    user.daily_new_ayahs = n
    await state.set_state(None)
    await message.answer(t("onb.reciter_q"), reply_markup=ikb.reciters("onb"))


@router.callback_query(Sample.filter())
async def on_sample(
    cb: CallbackQuery, callback_data: Sample, bot: Bot, session: AsyncSession, user: User | None
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    key = ikb.RECITER_KEYS[callback_data.idx % len(ikb.RECITER_KEYS)]
    sample_id = SAMPLE_AYAH_ID
    original = user.reciter
    user.reciter = key  # namunani shu qori bilan yuborish (kesh kaliti ham shu qori)
    try:
        await flow.send_audio(
            bot, session, cb.message.chat.id, user, sample_id, caption=t("onb.sample_caption", reciter=RECITERS[key])
        )
    finally:
        user.reciter = original


@router.callback_query(Onb.filter(F.step == "reciter"))
async def on_reciter(cb: CallbackQuery, callback_data: Onb, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    user.reciter = ikb.RECITER_KEYS[int(callback_data.value) % len(ikb.RECITER_KEYS)]
    await cb.answer(RECITERS[user.reciter])
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await cb.message.answer(t("onb.time_q"), reply_markup=ikb.times("onb"))


@router.callback_query(Onb.filter(F.step == "time"))
async def on_time(cb: CallbackQuery, callback_data: Onb, user: User | None, state: FSMContext) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    if callback_data.value == "custom":
        await state.set_state(OnbState.time_custom)
        await cb.message.answer(t("onb.time_ask"))
        return
    tm = parse_time(callback_data.value)
    if tm:
        user.reminder_time = tm
    await cb.message.answer(t("onb.tz_q", tz=user.timezone), reply_markup=ikb.timezones("onb"))


@router.message(OnbState.time_custom)
async def on_time_custom(message: Message, user: User | None, state: FSMContext) -> None:
    if user is None:
        return
    tm = parse_time(message.text or "")
    if tm is None:
        await message.answer(t("onb.time_invalid"))
        return
    user.reminder_time = tm
    await state.set_state(None)
    await message.answer(t("onb.tz_q", tz=user.timezone), reply_markup=ikb.timezones("onb"))


@router.callback_query(Onb.filter(F.step == "tz"))
async def on_tz(cb: CallbackQuery, callback_data: Onb, user: User | None, state: FSMContext) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    if callback_data.value == "custom":
        await state.set_state(OnbState.tz_custom)
        await cb.message.answer(t("onb.tz_ask"))
        return
    user.timezone = parse_tz(callback_data.value) or user.timezone
    await cb.message.answer(t("onb.tr_q"), reply_markup=ikb.translations("onb"))


@router.message(OnbState.tz_custom)
async def on_tz_custom(message: Message, user: User | None, state: FSMContext) -> None:
    if user is None:
        return
    tz = parse_tz(message.text or "")
    if tz is None:
        await message.answer(t("onb.tz_invalid"))
        return
    user.timezone = tz
    await state.set_state(None)
    await message.answer(t("onb.tr_q"), reply_markup=ikb.translations("onb"))


@router.callback_query(Onb.filter(F.step == "tr"))
async def on_translation(cb: CallbackQuery, callback_data: Onb, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    user.translation = callback_data.value if callback_data.value in ("latn", "cyrl", "none") else "latn"
    user.show_translation = user.translation != "none"
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await cb.message.answer(t("onb.translit_q"), reply_markup=ikb.yes_no("onb", "translit"))


@router.callback_query(Onb.filter(F.step == "translit"))
async def on_translit(cb: CallbackQuery, callback_data: Onb, user: User | None, quran: repo.QuranCache) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    user.show_transliteration = callback_data.value == "1"
    user.onboarded = True
    seq = quran.sequence(user.direction, user.start_surah)
    user.current_ayah_id = user.current_ayah_id or seq[0]
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await cb.message.answer(t("onb.done", **summary_kwargs(user, quran.surah_names)), reply_markup=ikb.onb_finish())


@router.callback_query(Onb.filter(F.step == "later"))
async def on_later(cb: CallbackQuery, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    await cb.message.answer(t("onb.later_ok", time=user.reminder_time.strftime("%H:%M")))
