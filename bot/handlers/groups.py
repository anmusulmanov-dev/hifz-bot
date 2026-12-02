"""Ustoz–shogird rejimi (TZ 6.8): guruh yaratish, taklif havolasi, shogirdlar holati, vazifa berish."""

from __future__ import annotations

import datetime as dt
import logging
import secrets
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramNotFound
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db import repo
from bot.db.models import Group, User
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Grp, TaskOpen
from bot.services.formatting import ayah_range, pack, streaks
from bot.services.stats import active_in_last, activity_bar, parse_task, top_errors
from bot.texts.tajweed_uz import rule_name

log = logging.getLogger(__name__)
router = Router(name="groups")

MAX_TASK_AYAHS = 30
INVITE_PREFIX = "g_"


class GroupState(StatesGroup):
    name = State()
    task = State()


def display_name(u: User) -> str:
    return u.first_name or (f"@{u.username}" if u.username else f"#{u.id}")


async def invite_link(bot: Bot, code: str) -> str:
    me = await bot.me()
    return f"https://t.me/{me.username}?start={INVITE_PREFIX}{code}"


async def _teacher_group(session: AsyncSession, user: User | None, gid: int) -> Group | None:
    if user is None:
        return None
    m = await repo.membership(session, gid, user.id)
    if m is None or m.role != "teacher":
        return None
    return await session.get(Group, gid)


# ── Yaratish va qo'shilish ──


@router.message(Command("guruh_yarat"))
async def cmd_create(message: Message, user: User | None, state: FSMContext) -> None:
    if user is None or not user.onboarded:
        await message.answer(t("need_start"))
        return
    await state.set_state(GroupState.name)
    await message.answer(t("group.ask_name"))


@router.message(GroupState.name, F.text, ~F.text.startswith("/"))
async def on_group_name(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, state: FSMContext
) -> None:
    if user is None:
        return
    name = (message.text or "").strip()
    if not 2 <= len(name) <= 64:
        await message.answer(t("group.name_invalid"))
        return
    group = await repo.create_group(session, user, name, secrets.token_urlsafe(6))
    await state.set_state(None)
    await message.answer(
        t("group.created", name=escape(name), link=await invite_link(bot, group.invite_code)),
        disable_web_page_preview=True,
    )


async def join_by_code(bot: Bot, session: AsyncSession, message: Message, user: User, code: str) -> None:
    """/start g_<kod> — start handleridan chaqiriladi."""
    group = await repo.group_by_code(session, code)
    if group is None:
        await message.answer(t("group.not_found"))
        return
    m = await repo.membership(session, group.id, user.id)
    if m is not None:
        await message.answer(t("group.own") if m.role == "teacher" else t("group.already", name=escape(group.name)))
        return
    await repo.join_group(session, group, user)
    await message.answer(t("group.joined", name=escape(group.name)))
    for teacher in await repo.group_members(session, group.id, "teacher"):
        try:
            await bot.send_message(
                teacher.tg_id, t("group.new_student", name=escape(display_name(user)), group=escape(group.name))
            )
        except (TelegramForbiddenError, TelegramNotFound):
            log.info("teacher %s unreachable", teacher.id)


# ── Ro'yxat va boshqaruv ──


@router.message(Command("guruhlarim", "guruh"))
async def cmd_groups(message: Message, session: AsyncSession, user: User | None) -> None:
    if user is None:
        await message.answer(t("need_start"))
        return
    groups = await repo.user_groups(session, user.id)
    if not groups:
        await message.answer(t("group.list_empty"))
        return
    lines = [t("group.list_title")]
    items = []
    for g, role in groups:
        n = len(await repo.group_members(session, g.id, "student"))
        lines.append(t("group.list_line", name=escape(g.name), role=t(f"group.role_{role}"), n=n))
        items.append((g.id, g.name, role))
    await message.answer("\n".join(lines), reply_markup=ikb.groups_list(items))


async def dashboard_text(session: AsyncSession, group: Group, today: dt.date) -> str:
    students = await repo.group_members(session, group.id, "student")
    parts = [t("group.dash_title", name=escape(group.name), n=len(students))]
    if not students:
        parts.append("\n" + t("group.dash_empty"))
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    for s in students:
        days = await repo.active_days(session, s.id)
        errs = top_errors(await repo.rule_errors_since(session, s.id, since), 2)
        err_text = (
            t("group.dash_errors", list=", ".join(f"{rule_name(r)} ({n})" for r, n in errs))
            if errs
            else t("group.dash_no_errors")
        )
        parts.append(
            t(
                "group.dash_line",
                name=escape(display_name(s)),
                streak=streaks(days, today)[0],
                learned=await repo.learned_count(session, s.id),
                bar=activity_bar(active_in_last(days, today, 7)),
                errors=escape(err_text),
            )
        )
    return "\n".join(parts)


@router.callback_query(Grp.filter(F.action == "open"))
async def on_open(cb: CallbackQuery, callback_data: Grp, session: AsyncSession, user: User | None) -> None:
    group = await _teacher_group(session, user, callback_data.gid)
    if group is None or cb.message is None or user is None:
        await cb.answer(t("group.not_teacher"), show_alert=True)
        return
    await cb.answer()
    text = await dashboard_text(session, group, repo.local_today(user))
    chunks = pack(text.split("\n\n"))
    for k, chunk in enumerate(chunks):
        await cb.message.answer(chunk, reply_markup=ikb.group_dashboard(group.id) if k == len(chunks) - 1 else None)


@router.callback_query(Grp.filter(F.action == "link"))
async def on_link(cb: CallbackQuery, callback_data: Grp, bot: Bot, session: AsyncSession, user: User | None) -> None:
    group = await _teacher_group(session, user, callback_data.gid)
    if group is None or cb.message is None:
        await cb.answer(t("group.not_teacher"), show_alert=True)
        return
    await cb.answer()
    await cb.message.answer(
        t("group.link", link=await invite_link(bot, group.invite_code)), disable_web_page_preview=True
    )


@router.callback_query(Grp.filter(F.action == "delete"))
async def on_delete(cb: CallbackQuery, callback_data: Grp, session: AsyncSession, user: User | None) -> None:
    group = await _teacher_group(session, user, callback_data.gid)
    if group is None or cb.message is None:
        await cb.answer(t("group.not_teacher"), show_alert=True)
        return
    await cb.answer()
    await cb.message.answer(
        t("group.delete_confirm", name=escape(group.name)),
        reply_markup=ikb.kb(
            [
                [
                    (t("group.delete_yes"), Grp(action="delete_yes", gid=group.id).pack()),
                    (t("btn.cancel"), Grp(action="cancel", gid=group.id).pack()),
                ]
            ]
        ),
    )


@router.callback_query(Grp.filter(F.action == "delete_yes"))
async def on_delete_yes(cb: CallbackQuery, callback_data: Grp, session: AsyncSession, user: User | None) -> None:
    group = await _teacher_group(session, user, callback_data.gid)
    if group is None or cb.message is None:
        await cb.answer(t("group.not_teacher"), show_alert=True)
        return
    await repo.delete_group(session, group.id)
    await cb.answer()
    await cb.message.edit_text(t("group.deleted"))  # type: ignore[union-attr]


@router.callback_query(Grp.filter(F.action == "cancel"))
async def on_cancel(cb: CallbackQuery) -> None:
    await cb.answer()
    if cb.message is not None:
        await cb.message.edit_text(t("cancelled"))  # type: ignore[union-attr]


@router.callback_query(Grp.filter(F.action == "leave"))
async def on_leave(cb: CallbackQuery, callback_data: Grp, session: AsyncSession, user: User | None) -> None:
    if user is None or cb.message is None:
        return
    m = await repo.membership(session, callback_data.gid, user.id)
    if m is None or m.role != "student":
        await cb.answer()
        return
    await repo.leave_group(session, callback_data.gid, user.id)
    await cb.answer()
    await cb.message.answer(t("group.left"))


# ── Vazifalar ──


@router.callback_query(Grp.filter(F.action == "task"))
async def on_task(
    cb: CallbackQuery, callback_data: Grp, session: AsyncSession, user: User | None, state: FSMContext
) -> None:
    group = await _teacher_group(session, user, callback_data.gid)
    if group is None or cb.message is None:
        await cb.answer(t("group.not_teacher"), show_alert=True)
        return
    await cb.answer()
    await state.set_state(GroupState.task)
    await state.update_data(task_group=group.id)
    await cb.message.answer(t("task.ask"))


@router.message(GroupState.task, F.text, ~F.text.startswith("/"))
async def on_task_text(
    message: Message, bot: Bot, session: AsyncSession, user: User | None, quran: repo.QuranCache, state: FSMContext
) -> None:
    if user is None:
        return
    gid = int((await state.get_data()).get("task_group") or 0)
    group = await _teacher_group(session, user, gid)
    if group is None:
        await state.set_state(None)
        await message.answer(t("group.not_teacher"))
        return
    spec = parse_task(message.text or "", repo.local_today(user))
    if spec is None:
        await message.answer(t("task.invalid"))
        return
    first = await repo.ayah_id_of(session, spec.surah, spec.ayah_from)
    last = await repo.ayah_id_of(session, spec.surah, spec.ayah_to)
    if first is None or last is None:
        await message.answer(t("task.bad_ayah", surah=spec.surah, count=quran.surah_counts.get(spec.surah, 0)))
        return
    if last - first + 1 > MAX_TASK_AYAHS:
        await message.answer(t("task.too_long"))
        return
    await repo.add_task(session, group.id, first, last, spec.due, spec.note)
    await state.set_state(None)
    label = ayah_range(quran.surah_names, [(spec.surah, spec.ayah_from), (spec.surah, spec.ayah_to)])
    due = spec.due.strftime("%d.%m")
    note = f"\n<i>{escape(spec.note)}</i>" if spec.note else ""
    students = await repo.group_members(session, group.id, "student")
    sent = 0
    for s in students:
        try:
            await bot.send_message(
                s.tg_id,
                t("task.notify", group=escape(group.name), range=escape(label), due=due, note=note),
                reply_markup=ikb.task_card(first, last),
            )
            sent += 1
        except (TelegramForbiddenError, TelegramNotFound):
            log.info("student %s unreachable", s.id)
    await message.answer(t("task.created", range=escape(label), due=due, n=sent))


async def _task_label(session: AsyncSession, quran: repo.QuranCache, first: int, last: int) -> str:
    keys = await repo.ayah_keys(session, [first, last] if last != first else [first])
    return ayah_range(quran.surah_names, keys)


@router.message(Command("vazifalar"))
async def cmd_tasks(message: Message, session: AsyncSession, user: User | None, quran: repo.QuranCache) -> None:
    if user is None:
        await message.answer(t("need_start"))
        return
    tasks = await repo.active_tasks(session, user.id, repo.local_today(user))
    if not tasks:
        await message.answer(t("task.none"))
        return
    lines = [t("task.list_title")]
    items = []
    for task, group in tasks:
        label = await _task_label(session, quran, task.ayah_from, task.ayah_to)
        note = f" — <i>{escape(task.note)}</i>" if task.note else ""
        lines.append(
            t(
                "task.list_line",
                range=escape(label),
                due=task.due_date.strftime("%d.%m"),
                group=escape(group.name),
                note=note,
            )
        )
        items.append((task.id, label))
    await message.answer("\n".join(lines), reply_markup=ikb.tasks_list(items))


@router.callback_query(TaskOpen.filter())
async def on_task_open(
    cb: CallbackQuery, callback_data: TaskOpen, session: AsyncSession, user: User | None, quran: repo.QuranCache
) -> None:
    if user is None or cb.message is None:
        return
    tasks = {tk.id: tk for tk, _ in await repo.active_tasks(session, user.id, repo.local_today(user))}
    task = tasks.get(callback_data.tid)
    await cb.answer()
    if task is None:
        await cb.message.answer(t("task.none"))
        return
    label = await _task_label(session, quran, task.ayah_from, task.ayah_to)
    await cb.message.answer(f"📖 <b>{escape(label)}</b>", reply_markup=ikb.task_card(task.ayah_from, task.ayah_to))
