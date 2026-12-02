"""Ovozli tekshiruv (TZ 6.4): 🎙 tugmasi (yangi dars, takror, bog'lash), /tekshir, /sura.

Oqim: segment(lar) FSM'da → ovozli xabar → (30 s dan uzun bo'lsa bo'laklarga bo'linadi) → tajweed-service →
natija formatlanadi → recitation_attempts ga yoziladi (ovoz saqlanmaydi) → takror rejimida SRS bahosi.
"""

from __future__ import annotations

import io
import logging
from html import escape
from typing import Any

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db import repo
from bot.db.models import User
from bot.handlers import flow
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Free, Info, Recite, SurahPick
from bot.services import formatting
from bot.services import recite as rc
from bot.services import tajweed_client as tc
from bot.services.formatting import pack
from bot.texts.tajweed_uz import RULE_NAMES, explain

log = logging.getLogger(__name__)
router = Router(name="recite")

GRADE_ICON = {"good": "✅", "hard": "🤏", "fail": "❌"}
_busy: set[int] = set()  # bir foydalanuvchidan bir vaqtda faqat 1 ta tahlil (bitta bot jarayoni)


class ReciteState(StatesGroup):
    waiting = State()


class FreeState(StatesGroup):
    ayah = State()


def _title(quran: repo.QuranCache, surah: int, ayah: int) -> str:
    return f"{quran.surah_names.get(surah, surah)}, {ayah}"


async def _need_user(message: Message, user: User | None) -> bool:
    if user is None or not user.onboarded:
        await message.answer(t("need_start"))
        return False
    return True


# ── Boshlash ──


async def begin(
    bot: Bot,
    session: AsyncSession,
    quran: repo.QuranCache,
    state: FSMContext,
    chat_id: int,
    mode: str,
    ayah_id: int,
    ayah_to: int | None = None,
) -> None:
    seg = rc.Segment(ayah_id, ayah_to if ayah_to and ayah_to > ayah_id else None)
    await state.set_state(ReciteState.waiting)
    await state.update_data(
        recite={"mode": mode, "first": ayah_id, "to": ayah_to or 0, "segments": [seg.to_dict()], "i": 0, "results": []}
    )
    await _prompt(bot, session, quran, chat_id, seg, 0, 1)


async def _prompt(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, seg: rc.Segment, i: int, n: int
) -> None:
    ayahs = await repo.get_ayahs(session, [seg.ayah_id])
    a = ayahs[seg.ayah_id]
    title = _title(quran, a.surah_id, a.ayah_number)
    if seg.ayah_to:
        ((s2, a2),) = await repo.ayah_keys(session, [seg.ayah_to])
        title = f"{title}–{a2}" if s2 == a.surah_id else f"{title} – {_title(quran, s2, a2)}"
    if seg.word_start is not None or seg.word_end is not None:
        part = " ".join(a.words[seg.word_start or 0 : seg.word_end])
        await bot.send_message(chat_id, t("recite.prompt_part", title=escape(title), i=i + 1, n=n, text=escape(part)))
    elif n > 1:
        await bot.send_message(chat_id, t("recite.prompt_ayah", title=escape(title), i=i + 1, n=n))
    else:
        await bot.send_message(chat_id, t("recite.prompt", title=escape(title)))


@router.callback_query(Recite.filter(F.action.in_({"start", "again"})))
async def on_start(
    cb: CallbackQuery,
    callback_data: Recite,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await begin(
        bot, session, quran, state, cb.message.chat.id, callback_data.mode, callback_data.ayah, callback_data.to or None
    )


@router.message(Command("tekshir"))
async def cmd_check(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if not await _need_user(message, user):
        return
    ref = rc.parse_ref(command.args or "")
    if ref is None:
        await message.answer(t("free.tekshir_usage"))
        return
    aid = await repo.ayah_id_of(session, *ref)
    if aid is None:
        await message.answer(t("free.not_found"))
        return
    await begin(bot, session, quran, state, message.chat.id, "f", aid)


# ── Ovozli xabar ──


def _voice_info(message: Message) -> tuple[Any, int] | None:
    for media in (message.voice, message.audio, message.video_note):
        if media is not None:
            return media, int(media.duration or 0)
    return None


@router.message(ReciteState.waiting, F.voice | F.audio | F.video_note)
async def on_voice(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None:
        return
    info = _voice_info(message)
    assert info is not None
    media, duration = info
    data = (await state.get_data()).get("recite") or {}
    segments = [rc.Segment.from_dict(d) for d in data.get("segments", [])]
    i = int(data.get("i", 0))
    if not segments or i >= len(segments):
        await state.set_state(None)
        await message.answer(t("recite.no_state"))
        return
    seg = segments[i]

    if duration > rc.MAX_VOICE_SEC:
        ayahs = await repo.get_ayahs(session, [seg.ayah_id])
        split = rc.split_segment(seg, lambda aid: ayahs[aid].parts if aid in ayahs else None)
        if not split:
            await message.answer(t("recite.too_long"))
            return
        segments[i : i + 1] = split
        data["segments"] = [s.to_dict() for s in segments]
        await state.update_data(recite=data)
        await message.answer(t("recite.too_long_split"))
        await _prompt(bot, session, quran, message.chat.id, segments[i], i, len(segments))
        return

    if user.id in _busy:
        await message.answer(t("recite.busy"))
        return
    _busy.add(user.id)
    try:
        status = await message.answer(t("recite.checking"))
        await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        buf = io.BytesIO()  # ovoz faqat xotirada: diskka yozilmaydi
        await bot.download(media, destination=buf)
        try:
            result = await tc.analyze(buf.getvalue(), seg)
        except tc.TajweedRejected as e:
            await status.edit_text(
                t(f"recite.rejected.{e.code}") if e.code in REJECT_CODES else t("recite.rejected.audio_invalid")
            )
            return
        except tc.TajweedUnavailable:
            await status.delete()
            await _fallback(bot, session, quran, state, message.chat.id, user, data)
            return
        finally:
            buf.close()
        await status.delete()
    finally:
        _busy.discard(user.id)

    today = repo.local_today(user)
    await repo.save_attempt(session, user, result, seg.part_index, today)
    data.setdefault("results", []).append(result)
    i += 1
    if i < len(segments):
        data["i"] = i
        await state.update_data(recite=data)
        await message.answer(t("recite.part_done", i=i, n=len(segments), score=result.get("score", 0)))
        await _prompt(bot, session, quran, message.chat.id, segments[i], i, len(segments))
        return
    await state.set_state(None)
    await state.update_data(recite=None)
    await _finish(bot, session, quran, message.chat.id, user, data, today)


REJECT_CODES = {"audio_empty", "audio_too_long", "audio_invalid", "unknown_ayah"}


async def _finish(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, data: dict[str, Any], today: Any
) -> None:
    words = rc.merge_results(data["results"])
    summary = rc.summarize(words)
    ids = sorted({int(w["ayah_id"]) for w in words}) or [int(data["first"])]
    ayahs = await repo.get_ayahs(session, ids)
    headers = {aid: _title(quran, a.surah_id, a.ayah_number) for aid, a in ayahs.items()}
    text = rc.format_result(words, headers, {aid: a.words for aid, a in ayahs.items()}, summary)
    mode, first, to = data["mode"], int(data["first"]), int(data.get("to") or 0)
    # takror rejimi: ovozli baho SRS'ga (faqat oyat hali "due" bo'lsa — qayta o'qish bahoni o'zgartirmaydi)
    if mode == "r" and await repo.is_due(session, user.id, first, today):
        res = summary.srs_result
        row = await repo.grade(session, user, first, res, today)
        if row is not None:
            text += "\n\n" + t(
                "recite.graded",
                icon=GRADE_ICON[res],
                label=t(f"grade.{res}"),
                days=row.interval_days,
                date=row.due_date.strftime("%d.%m"),
            )
    markup = ikb.recite_result(first, mode, to, rc.top_rules(summary.rule_errors, 4), RULE_NAMES)
    chunks = pack(text.split("\n\n"))
    for k, chunk in enumerate(chunks):
        await bot.send_message(chat_id, chunk, reply_markup=markup if k == len(chunks) - 1 else None)


async def _fallback(
    bot: Bot,
    session: AsyncSession,
    quran: repo.QuranCache,
    state: FSMContext,
    chat_id: int,
    user: User,
    data: dict[str, Any],
) -> None:
    """Servis ishlamasa: bot qulamaydi, qo'lda baholashga o'tadi."""
    await state.set_state(None)
    mode, first = data.get("mode"), int(data.get("first", 0))
    if mode == "r":
        view = await repo.ayah_view(session, quran, user, first)
        cards = formatting.ayah_card(view)
        await bot.send_message(chat_id, t("recite.unavailable"))
        for k, txt in enumerate(cards):
            await bot.send_message(chat_id, txt, reply_markup=ikb.review_grade(first) if k == len(cards) - 1 else None)
    elif mode == "l":
        await bot.send_message(chat_id, t("recite.unavailable"), reply_markup=ikb.new_card(first, user.repeat_count))
    else:
        await bot.send_message(chat_id, t("recite.unavailable_free"))


@router.message(F.voice | F.video_note)
async def on_voice_without_state(message: Message) -> None:
    await message.answer(t("recite.no_state"))


# ── Natija tugmalari ──


@router.callback_query(Recite.filter(F.action == "listen"))
async def on_listen(
    cb: CallbackQuery, callback_data: Recite, bot: Bot, session: AsyncSession, user: User | None
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    last = callback_data.to or callback_data.ayah
    for aid in range(callback_data.ayah, last + 1):
        await flow.send_audio(bot, session, cb.message.chat.id, user, aid)


@router.callback_query(Recite.filter(F.action == "next"))
async def on_next(
    cb: CallbackQuery,
    callback_data: Recite,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]
    reviews_only = (await state.get_data()).get("mode") == "review"
    await flow.advance(bot, session, quran, state, cb.message.chat.id, user, reviews_only=reviews_only)


@router.callback_query(Info.filter())
async def on_info(cb: CallbackQuery, callback_data: Info) -> None:
    text = explain(callback_data.rule)
    if len(text) <= 200:
        await cb.answer(text, show_alert=True)
    else:
        await cb.answer()
        if cb.message is not None:
            await cb.message.answer(f"ℹ️ {escape(text)}")


# ── Erkin rejim: /sura ──


@router.message(Command("sura"))
async def cmd_sura(message: Message, user: User | None, quran: repo.QuranCache) -> None:
    if not await _need_user(message, user):
        return
    await message.answer(
        t("free.choose_surah", page=1, pages=ikb.surah_pages_total()),
        reply_markup=ikb.surah_page(quran.surah_names, "free", 0),
    )


@router.callback_query(SurahPick.filter(F.ctx == "free"))
async def on_free_surah(cb: CallbackQuery, callback_data: SurahPick, quran: repo.QuranCache, state: FSMContext) -> None:
    if cb.message is None:
        return
    await cb.answer()
    if not callback_data.surah:
        await cb.message.edit_text(  # type: ignore[union-attr]
            t("free.choose_surah", page=callback_data.page + 1, pages=ikb.surah_pages_total()),
            reply_markup=ikb.surah_page(quran.surah_names, "free", callback_data.page),
        )
        return
    s = callback_data.surah
    await state.set_state(FreeState.ayah)
    await state.update_data(free_surah=s)
    await cb.message.edit_text(
        t(
            "free.ayah_ask",
            surah=escape(quran.surah_names.get(s, str(s))),  # type: ignore[union-attr]
            count=quran.surah_counts.get(s, 0),
        )
    )


@router.message(FreeState.ayah, F.text, ~F.text.startswith("/"))
async def on_free_ayah(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None:
        return
    s = int((await state.get_data()).get("free_surah") or 1)
    try:
        n = int((message.text or "").strip())
    except ValueError:
        n = 0
    aid = await repo.ayah_id_of(session, s, n) if n > 0 else None
    if aid is None:
        await message.answer(t("free.not_found"))
        return
    await state.set_state(None)
    await show_free(bot, session, quran, message.chat.id, user, aid)


async def show_free(
    bot: Bot, session: AsyncSession, quran: repo.QuranCache, chat_id: int, user: User, ayah_id: int
) -> None:
    view = await repo.ayah_view(session, quran, user, ayah_id)
    cards = formatting.ayah_card(view)
    markup = ikb.free_card(ayah_id, ayah_id > 1, ayah_id < quran.index.last_id)
    for k, txt in enumerate(cards):
        await bot.send_message(chat_id, txt, reply_markup=markup if k == len(cards) - 1 else None)


@router.callback_query(Free.filter(F.action == "show"))
async def on_free_show(
    cb: CallbackQuery, callback_data: Free, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await show_free(bot, session, quran, cb.message.chat.id, user, callback_data.ayah)


@router.callback_query(Free.filter(F.action == "listen"))
async def on_free_listen(
    cb: CallbackQuery, callback_data: Free, bot: Bot, session: AsyncSession, user: User | None
) -> None:
    if user is None or cb.message is None:
        return
    await cb.answer()
    await flow.send_audio(bot, session, cb.message.chat.id, user, callback_data.ayah)
