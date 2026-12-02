"""/sozlamalar (TZ 6.6)."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import RECITERS
from bot.db import repo
from bot.db.models import User
from bot.handlers.common import parse_int, parse_time, parse_tz, summary_kwargs
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Confirm, Setting, SurahPick

router = Router(name="settings")

# raqamli sozlamalar: maydon → (min, max, tezkor variantlar)
NUMERIC: dict[str, tuple[int, int, list[int]]] = {
    "daily": (1, 50, [1, 3, 5, 10]),
    "repeat": (1, 20, [3, 5, 7, 10]),
    "limit": (5, 300, [20, 50, 100, 200]),
}
ATTR = {"daily": "daily_new_ayahs", "repeat": "repeat_count", "limit": "review_limit"}


class SetState(StatesGroup):
    number = State()
    time = State()
    tz = State()


def menu_text(user: User, quran: repo.QuranCache) -> str:
    return t("settings.title") + "\n\n" + t("settings.summary", **summary_kwargs(user, quran.surah_names))


async def _show_menu(message: Message, user: User, quran: repo.QuranCache, edit: bool = False) -> None:
    if edit:
        await message.edit_text(menu_text(user, quran), reply_markup=ikb.settings_menu())
    else:
        await message.answer(menu_text(user, quran), reply_markup=ikb.settings_menu())


@router.message(Command("sozlamalar"))
async def cmd_settings(message: Message, user: User | None, quran: repo.QuranCache, state: FSMContext) -> None:
    if user is None or not user.onboarded:
        await message.answer(t("need_start"))
        return
    await state.set_state(None)
    await _show_menu(message, user, quran)


@router.callback_query(Setting.filter(F.field == "open"))
async def on_open(cb: CallbackQuery, callback_data: Setting, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    f = callback_data.value
    send = cb.message.answer
    if f in NUMERIC:
        lo, hi, opts = NUMERIC[f]
        q = {"daily": "onb.daily_q", "repeat": "settings.repeat_q", "limit": "settings.limit_q"}[f]
        await send(t(q), reply_markup=ikb.numbers(f, opts))
    elif f == "reciter":
        await send(t("onb.reciter_q"), reply_markup=ikb.reciters("set", user.reciter))
    elif f == "time":
        await send(t("onb.time_q"), reply_markup=ikb.times("set"))
    elif f == "tz":
        await send(t("onb.tz_q", tz=user.timezone), reply_markup=ikb.timezones("set"))
    elif f == "translation":
        await send(t("onb.tr_q"), reply_markup=ikb.translations("set"))
    elif f == "arabic":
        await send(
            t("settings.arabic_q"),
            reply_markup=ikb.kb(
                [
                    [(t("arabic.image"), Setting(field="arabic", value="image").pack())],
                    [(t("arabic.text"), Setting(field="arabic", value="text").pack())],
                ]
            ),
        )
    elif f == "translit":
        await send(t("onb.translit_q"), reply_markup=ikb.yes_no("set", "translit"))
    elif f == "direction":
        await send(
            t("onb.start_q"),
            reply_markup=ikb.kb(
                [
                    [(t("onb.start_juz30"), Setting(field="start", value="juz30").pack())],
                    [(t("onb.start_fatiha"), Setting(field="start", value="fatiha").pack())],
                    [(t("onb.start_choose"), SurahPick(ctx="set", page=0).pack())],
                ]
            ),
        )
    elif f == "reset":
        await send(t("settings.reset_confirm"), reply_markup=ikb.confirm("reset", t("settings.reset_yes")))


async def _saved(cb: CallbackQuery, user: User, quran: repo.QuranCache) -> None:
    await cb.answer(t("settings.saved"))
    if cb.message is not None:
        await cb.message.edit_text(menu_text(user, quran), reply_markup=ikb.settings_menu())  # type: ignore[union-attr]


@router.callback_query(Setting.filter(F.field.in_(set(NUMERIC))))
async def on_number(
    cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None or cb.message is None:
        return
    f = callback_data.field
    lo, hi, _ = NUMERIC[f]
    if callback_data.value == "custom":
        await cb.answer()
        await state.set_state(SetState.number)
        await state.update_data(set_field=f)
        await cb.message.answer(t("settings.number_ask", min=lo, max=hi))
        return
    n = parse_int(callback_data.value, lo, hi)
    if n is not None:
        setattr(user, ATTR[f], n)
    await _saved(cb, user, quran)


@router.message(SetState.number)
async def on_number_text(message: Message, user: User | None, quran: repo.QuranCache, state: FSMContext) -> None:
    if user is None:
        return
    f = (await state.get_data()).get("set_field", "daily")
    lo, hi, _ = NUMERIC[f]
    n = parse_int(message.text or "", lo, hi)
    if n is None:
        await message.answer(t("settings.number_invalid", min=lo, max=hi))
        return
    setattr(user, ATTR[f], n)
    await state.set_state(None)
    await message.answer(t("settings.saved"))
    await _show_menu(message, user, quran)


@router.callback_query(Setting.filter(F.field == "reciter"))
async def on_reciter(cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        return
    user.reciter = ikb.RECITER_KEYS[int(callback_data.value) % len(RECITERS)]
    await _saved(cb, user, quran)


@router.callback_query(Setting.filter(F.field == "time"))
async def on_time(
    cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None or cb.message is None:
        return
    if callback_data.value == "custom":
        await cb.answer()
        await state.set_state(SetState.time)
        await cb.message.answer(t("onb.time_ask"))
        return
    tm = parse_time(callback_data.value)
    if tm:
        user.reminder_time = tm
        user.last_reminder_date = None
    await _saved(cb, user, quran)


@router.message(SetState.time)
async def on_time_text(message: Message, user: User | None, quran: repo.QuranCache, state: FSMContext) -> None:
    if user is None:
        return
    tm = parse_time(message.text or "")
    if tm is None:
        await message.answer(t("onb.time_invalid"))
        return
    user.reminder_time, user.last_reminder_date = tm, None
    await state.set_state(None)
    await message.answer(t("settings.saved"))
    await _show_menu(message, user, quran)


@router.callback_query(Setting.filter(F.field == "tz"))
async def on_tz(
    cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None or cb.message is None:
        return
    if callback_data.value == "custom":
        await cb.answer()
        await state.set_state(SetState.tz)
        await cb.message.answer(t("onb.tz_ask"))
        return
    user.timezone = parse_tz(callback_data.value) or user.timezone
    await _saved(cb, user, quran)


@router.message(SetState.tz)
async def on_tz_text(message: Message, user: User | None, quran: repo.QuranCache, state: FSMContext) -> None:
    if user is None:
        return
    tz = parse_tz(message.text or "")
    if tz is None:
        await message.answer(t("onb.tz_invalid"))
        return
    user.timezone = tz
    await state.set_state(None)
    await message.answer(t("settings.saved"))
    await _show_menu(message, user, quran)


@router.callback_query(Setting.filter(F.field == "tr"))
async def on_translation(cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        return
    user.translation = callback_data.value if callback_data.value in ("latn", "cyrl", "none") else "latn"
    user.show_translation = user.translation != "none"
    await _saved(cb, user, quran)


@router.callback_query(Setting.filter(F.field == "translit"))
async def on_translit(cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        return
    user.show_transliteration = callback_data.value == "1"
    await _saved(cb, user, quran)


@router.callback_query(Setting.filter(F.field == "arabic"))
async def on_arabic(cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        return
    user.arabic_mode = "text" if callback_data.value == "text" else "image"
    await _saved(cb, user, quran)


@router.callback_query(Setting.filter(F.field == "start"))
async def on_start_point(cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        return
    user.start_surah, user.direction = (1, "forward") if callback_data.value == "fatiha" else (78, "backward")
    user.current_ayah_id = quran.sequence(user.direction, user.start_surah)[0]
    await _saved(cb, user, quran)


@router.callback_query(SurahPick.filter(F.ctx == "set"))
async def on_surah(cb: CallbackQuery, callback_data: SurahPick, user: User | None, quran: repo.QuranCache) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    if not callback_data.surah:
        await cb.message.edit_text(  # type: ignore[union-attr]
            t("onb.choose_surah", page=callback_data.page + 1, pages=ikb.surah_pages_total()),
            reply_markup=ikb.surah_page(quran.surah_names, "set", callback_data.page),
        )
        return
    user.start_surah = callback_data.surah
    await cb.message.edit_text(t("onb.direction_q"), reply_markup=ikb.direction("set"))  # type: ignore[union-attr]


@router.callback_query(Setting.filter(F.field == "dir"))
async def on_dir(cb: CallbackQuery, callback_data: Setting, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        return
    user.direction = "forward" if callback_data.value == "forward" else "backward"
    user.current_ayah_id = quran.sequence(user.direction, user.start_surah)[0]
    await _saved(cb, user, quran)


@router.callback_query(Confirm.filter(F.what == "reset"))
async def on_reset(
    cb: CallbackQuery,
    callback_data: Confirm,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    if not callback_data.yes:
        await cb.message.edit_text(t("cancelled"))  # type: ignore[union-attr]
        return
    await repo.reset_progress(session, user)
    user.current_ayah_id = quran.sequence(user.direction, user.start_surah)[0]
    await state.update_data(day=None)
    await cb.message.edit_text(t("settings.reset_done"))  # type: ignore[union-attr]
