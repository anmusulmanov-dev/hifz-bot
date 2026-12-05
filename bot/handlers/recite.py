"""Ovozli tekshiruv (TZ 6.4): 🎙 tugmasi (yangi dars, takror, bog'lash), /tekshir, /sura.

Oqim: segment(lar) FSM'da → ovozli xabar → (30 s dan uzun bo'lsa bo'laklarga bo'linadi) → tajweed-service →
natija formatlanadi → recitation_attempts ga yoziladi (ovoz saqlanmaydi) → takror rejimida SRS bahosi.
"""

from __future__ import annotations

import io
import logging
from html import escape
from typing import Any

import httpx
from aiogram import Bot, F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import RECITERS
from bot.db import repo
from bot.db.models import User
from bot.handlers import flow
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Free, Info, Practice, Recite, Share, SurahPick
from bot.services import audio, surah_audio
from bot.services import recite as rc
from bot.services import tajweed_client as tc
from bot.services.formatting import pack
from bot.texts.tajweed_uz import RULE_NAMES, explain

log = logging.getLogger(__name__)
router = Router(name="recite")

GRADE_ICON = {"good": "✅", "hard": "🤏", "fail": "❌"}
MAX_RANGE = 10  # /analyze bir so'rovda ko'pi bilan 10 oyat; ko'prog'i — /analyze_long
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
    ayah_ids: list[int] | None = None,
) -> None:
    """ayah_ids — bir nechta (ketma-ket bo'lmagan) oyat, har biri alohida ovoz bilan (🎯 Mashq).
    Diapazon (butun sura ham) — bitta ovozli xabar; uzun bo'lsa uzun tekshiruvga yuboriladi."""
    if ayah_ids:
        segments = [rc.Segment(a) for a in ayah_ids]
    else:
        segments = [rc.Segment(ayah_id, ayah_to if ayah_to and ayah_to > ayah_id else None)]
    await state.set_state(ReciteState.waiting)
    data = {
        "mode": mode,
        "first": ayah_id,
        "to": ayah_to or 0,
        "segments": [s.to_dict() for s in segments],
        "i": 0,
        "results": [],
        "voice_msgs": [],
    }
    await state.update_data(recite=data)
    await _prompt(bot, session, quran, chat_id, segments[0], 0, len(segments))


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
    ref = rc.parse_check(command.args or "")
    if ref is None:
        await message.answer(t("free.tekshir_usage"))
        return
    s, a, b = ref
    count = quran.surah_counts.get(s, 0)
    a, b = a or 1, b or count
    if not count or b > count:
        await message.answer(t("free.not_found"))
        return
    aid = await repo.ayah_id_of(session, s, a)
    if aid is None:
        await message.answer(t("free.not_found"))
        return
    await begin(bot, session, quran, state, message.chat.id, "f", aid, aid + (b - a) if b > a else None)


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
    whole = seg.word_start is None and seg.word_end is None
    # uzun yozuv yoki 10 oyatdan ko'p — uzun tekshiruv: iboralar oyatlarga joylashtiriladi, tashlangan oyat topiladi
    long = whole and (duration > rc.MAX_VOICE_SEC or (seg.ayah_to or seg.ayah_id) - seg.ayah_id + 1 > MAX_RANGE)
    if duration > (rc.MAX_LONG_SEC if whole else rc.MAX_VOICE_SEC):
        await message.answer(t("recite.too_long"))
        return

    if user.id in _busy:
        await message.answer(t("recite.busy"))
        return
    _busy.add(user.id)
    try:
        text = t("recite.checking_long", min=max(1, round(duration / 60))) if long else t("recite.checking")
        status = await message.answer(text)
        await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        buf = io.BytesIO()  # ovoz faqat xotirada: diskka yozilmaydi
        await bot.download(media, destination=buf)
        try:
            if long:
                result = await tc.analyze_long(buf.getvalue(), seg.ayah_id, seg.ayah_to or seg.ayah_id)
            else:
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
    data.setdefault("voice_msgs", []).append(message.message_id)  # faqat ID (ustozga forward uchun), ovoz emas
    data.setdefault("voice_files", []).append(media.file_id)  # file_id — faqat "Ustozga yuborish"da saqlanadi
    i += 1
    if i < len(segments):
        data["i"] = i
        await state.update_data(recite=data)
        await message.answer(t("recite.part_done", i=i, n=len(segments), score=result.get("score", 0)))
        await _prompt(bot, session, quran, message.chat.id, segments[i], i, len(segments))
        return
    await state.set_state(None)
    await state.update_data(recite=None)
    await _finish(bot, session, quran, state, message.chat.id, user, data, today)


REJECT_CODES = {"audio_empty", "audio_too_long", "audio_invalid", "unknown_ayah"}


async def _finish(
    bot: Bot,
    session: AsyncSession,
    quran: repo.QuranCache,
    state: FSMContext,
    chat_id: int,
    user: User,
    data: dict[str, Any],
    today: Any,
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
    has_teacher = bool(await repo.teachers_of(session, user.id))
    if has_teacher:
        title = headers.get(ids[0], "") + (f" – {headers.get(ids[-1], '')}" if len(ids) > 1 else "")
        compact = [{"i": w["index"], "a": w["ayah_id"], "s": w.get("status")} for w in words]
        share = {"msgs": data.get("voice_msgs", []), "files": data.get("voice_files", []), "title": title,
                 "score": summary.score, "first": ids[0], "last": ids[-1], "words": compact,
                 "missing": summary.missing}  # fmt: skip
        await state.update_data(last_share=share)
    await flow.celebrate(bot, session, quran, chat_id, user)  # tabrik natijadan oldin: tugmalar pastda qolsin
    markup = ikb.recite_result(first, mode, to, rc.top_rules(summary.rule_errors, 4), RULE_NAMES, share=has_teacher)
    chunks = pack(text.split("\n\n"))
    for k, chunk in enumerate(chunks):
        await bot.send_message(chat_id, chunk, reply_markup=markup if k == len(chunks) - 1 else None)


@router.callback_query(Share.filter())
async def on_share(cb: CallbackQuery, bot: Bot, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    """Shogird o'z o'qishini (ovozli xabarlarini) ustozga yuboradi — faqat o'zi bosganda (rozilik)."""
    if user is None or cb.message is None:
        return
    share = (await state.get_data()).get("last_share") or {}
    teachers = await repo.teachers_of(session, user.id)
    if not teachers:
        await cb.answer(t("share.none"), show_alert=True)
        return
    if not share.get("msgs"):
        await cb.answer(t("share.expired"), show_alert=True)
        return
    student = escape(user.first_name or (f"@{user.username}" if user.username else str(user.tg_id)))
    caption = t("share.caption", student=student, title=escape(share.get("title", "")), score=share.get("score", 0))
    sent = 0
    for teacher in teachers:
        try:
            await bot.send_message(teacher.tg_id, caption)
            for mid in share["msgs"]:
                await bot.forward_message(teacher.tg_id, from_chat_id=cb.message.chat.id, message_id=mid)
            sent += 1
        except Exception:  # ustoz botni bloklagan va h.k. — boshqalariga yuborishda davom etamiz
            log.warning("cannot share to teacher %s", teacher.id, exc_info=True)
    if share.get("files"):  # ustoz Mini App'da ham tinglay olsin (ovoz 30 kundan keyin o'chiriladi)
        summ = {"words": share.get("words", []), "missing": share.get("missing", 0)}
        await repo.add_submission(session, user, int(share.get("first", 0)), int(share.get("last", 0)) or None,
                                  int(share.get("score", 0)), summ, tg_file_ids=share["files"])  # fmt: skip
    await state.update_data(last_share=None)
    await cb.answer(t("share.sent", n=sent), show_alert=True)
    await cb.message.edit_reply_markup(reply_markup=None)  # type: ignore[union-attr]


@router.callback_query(Practice.filter())
async def on_practice(
    cb: CallbackQuery,
    callback_data: Practice,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
    state: FSMContext,
) -> None:
    """🎯 Mashq: shu qoida bo'yicha xato uchragan, yodlangan 5 ta oyat — har biri alohida ovoz bilan."""
    if user is None or cb.message is None:
        return
    ids = await repo.practice_ayahs(session, user.id, callback_data.rule, 5)
    if not ids:
        await cb.answer(t("practice.none"), show_alert=True)
        return
    await cb.answer()
    name = RULE_NAMES.get(callback_data.rule, callback_data.rule)
    await bot.send_message(cb.message.chat.id, t("practice.intro", name=escape(name), n=len(ids)))
    await begin(bot, session, quran, state, cb.message.chat.id, "f", ids[0], ayah_ids=ids)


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
        await bot.send_message(chat_id, t("recite.unavailable"))
        await flow.send_ayah(bot, session, quran, chat_id, user, first, reply_markup=ikb.review_grade(first))
    elif mode == "l":
        await bot.send_message(chat_id, t("recite.unavailable"), reply_markup=ikb.new_card(first, user.repeat_count))
    else:
        await bot.send_message(chat_id, t("recite.unavailable_free"))


@router.message(F.voice | F.video_note)
async def on_voice_without_state(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache
) -> None:
    """Holatsiz ovozli xabar: qaysi oyat o'qilganini topish (ovoz bo'yicha qidiruv)."""
    info = _voice_info(message)
    if user is None or info is None:
        await message.answer(t("recite.no_state"))
        return
    media, duration = info
    if duration > rc.MAX_VOICE_SEC:
        await message.answer(t("search.too_long"))
        return
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    buf = io.BytesIO()
    await bot.download(media, destination=buf)
    try:
        res = await tc.search(buf.getvalue(), 3)
    except tc.TajweedRejected as e:
        await message.answer(t(f"recite.rejected.{e.code}") if e.code in REJECT_CODES else t("recite.no_state"))
        return
    except tc.TajweedUnavailable:
        await message.answer(t("recite.unavailable_free"))
        return
    finally:
        buf.close()
    matches = [m for m in res["matches"] if m["score"] >= 70]
    if not matches:
        await message.answer(t("search.none"))
        return
    ayahs = await repo.get_ayahs(session, [m["ayah_id"] for m in matches])
    rows = []
    for m in matches:
        a = ayahs.get(m["ayah_id"])
        if a is not None:
            rows.append([(f"📖 {_title(quran, a.surah_id, a.ayah_number)}", Free(action="show", ayah=a.id).pack())])
    head = t("search.found") if tc.confident(res["matches"]) else t("search.maybe")
    await message.answer(head, reply_markup=ikb.kb(rows))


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
async def cmd_sura(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    user: User | None,
    quran: repo.QuranCache,
) -> None:
    """/sura — ro'yxat; /sura 2:255, /sura Baqara 255, /sura 50-sahifa, /sura 30-pora — to'g'ridan-to'g'ri."""
    if not await _need_user(message, user):
        return
    assert user is not None
    if command.args:
        from sqlalchemy import func, select

        from bot.db.models import Ayah
        from bot.services.navigate import parse_goto

        r = parse_goto(command.args)
        aid = None
        if r and r[0] == "ayah":
            aid = await repo.ayah_id_of(session, r[1], r[2])
        elif r and r[0] == "page":
            aid = await session.scalar(select(func.min(Ayah.id)).where(Ayah.page == r[1]))
        elif r and r[0] == "juz":
            aid = await session.scalar(select(func.min(Ayah.id)).where(Ayah.juz == r[1]))
        if aid is None:
            await message.answer(t("free.goto_usage"))
            return
        await show_free(bot, session, quran, message.chat.id, user, aid)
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
    await cb.message.edit_text(  # type: ignore[union-attr]
        t("free.ayah_ask", surah=escape(quran.surah_names.get(s, str(s))), count=quran.surah_counts.get(s, 0)),
        reply_markup=ikb.surah_listen(s),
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
    surah = quran.index.surah[quran.index.ids.index(ayah_id)] if quran.index.ids else None
    markup = ikb.free_card(ayah_id, ayah_id > 1, ayah_id < quran.index.last_id, surah)
    await flow.send_ayah(bot, session, quran, chat_id, user, ayah_id, reply_markup=markup)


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


@router.callback_query(Free.filter(F.action == "surah"))
async def on_full_surah(
    cb: CallbackQuery, callback_data: Free, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache
) -> None:
    """🎧 To'liq sura (mp3quran.net). Bir marta tayyorlanadi, keyin Telegram file_id keshidan."""
    if user is None or cb.message is None:
        return
    surah = callback_data.ayah  # Free.ayah maydonida sura raqami
    chat_id = cb.message.chat.id
    name = quran.surah_names.get(surah, str(surah))
    reciter = RECITERS.get(user.reciter, user.reciter)
    caption = t("surah.caption", name=escape(name), reciter=escape(reciter))
    key = f"surah:{user.reciter}:{surah}"
    cached = await repo.cached_images(session, key)
    if cached:
        await cb.answer()
        await bot.send_audio(chat_id, cached[0], caption=caption)
        return
    if user.id in _busy:
        await cb.answer(t("recite.busy"), show_alert=True)
        return
    await cb.answer(t("surah.preparing_short"))
    _busy.add(user.id)
    status = await bot.send_message(chat_id, t("surah.preparing", name=escape(name)))
    try:
        await bot.send_chat_action(chat_id, ChatAction.UPLOAD_VOICE)
        try:
            src = await surah_audio.prepare(audio.client(), user.reciter, surah)
            media: str | BufferedInputFile = src if isinstance(src, str) else BufferedInputFile(src, f"{surah:03d}.mp3")
            try:
                msg = await bot.send_audio(
                    chat_id, media, caption=caption, title=name, performer=reciter, request_timeout=600
                )
            except TelegramBadRequest:
                if not isinstance(src, str):
                    raise
                # Telegram havolani o'zi yuklay olmadi — o'zimiz yuklab yuboramiz
                r = await audio.client().get(src, timeout=300)
                r.raise_for_status()
                msg = await bot.send_audio(
                    chat_id,
                    BufferedInputFile(r.content, f"{surah:03d}.mp3"),
                    caption=caption,
                    title=name,
                    performer=reciter,
                    request_timeout=600,
                )
        except (audio.AudioUnavailable, TelegramBadRequest, httpx.HTTPError) as e:
            log.warning("full surah %s/%s failed: %s", user.reciter, surah, e)
            await status.edit_text(t("surah.unavailable"))
            return
        if msg.audio:
            await repo.save_image(session, f"{key}:0", msg.audio.file_id)
        await status.delete()
    finally:
        _busy.discard(user.id)


# ── Imtihon (bot) ──


@router.message(Command("imtihon"))
async def cmd_exam(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    """Yodlanganlardan tasodifiy oyat: oldingi oyat oxiri ko'rsatiladi, foydalanuvchi davomini ovoz bilan o'qiydi."""
    from bot.services.hifz import exam_questions

    if not await _need_user(message, user):
        return
    assert user is not None
    qs = exam_questions(sorted(await repo.learned_ids(session, user.id)), 1)
    if not qs:
        await message.answer(t("exam.none"))
        return
    aid = qs[0]
    ayahs = await repo.get_ayahs(session, [aid, aid - 1])
    a, prev = ayahs[aid], ayahs.get(aid - 1)
    cue = (
        t("exam.cue_prev", words=escape(" ".join(prev.words[-4:])))
        if prev is not None and prev.surah_id == a.surah_id
        else t("exam.cue_start")
    )
    await message.answer(t("exam.q", title=escape(_title(quran, a.surah_id, a.ayah_number)), cue=cue))
    seg = rc.Segment(aid)
    await state.set_state(ReciteState.waiting)
    await state.update_data(recite={"mode": "f", "first": aid, "to": 0, "segments": [seg.to_dict()], "i": 0,
                                    "results": [], "voice_msgs": []})  # fmt: skip
