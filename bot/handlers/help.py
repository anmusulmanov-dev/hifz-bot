"""/yordam va /malumotlarimni_ochir."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db import repo
from bot.db.models import User
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.keyboards.inline import Confirm
from bot.services.render import LEGEND

router = Router(name="help")


@router.message(Command("yordam", "help"))
async def cmd_help(message: Message) -> None:
    legend = "\n".join(f"{icon} {name}" for icon, name in LEGEND)
    await message.answer(t("help.text", disclaimer=t("disclaimer"), legend=legend), disable_web_page_preview=True)


@router.message(Command("malumotlarimni_ochir"))
async def cmd_delete(message: Message, user: User | None) -> None:
    if user is None:
        await message.answer(t("need_start"))
        return
    await message.answer(t("delete.confirm"), reply_markup=ikb.confirm("delete", t("delete.yes")))


@router.callback_query(Confirm.filter(F.what == "delete"))
async def on_delete(
    cb: CallbackQuery, callback_data: Confirm, session: AsyncSession, user: User | None, state: FSMContext
) -> None:
    if cb.message is None:
        return
    await cb.answer()
    if not callback_data.yes or user is None:
        await cb.message.edit_text(t("cancelled"))  # type: ignore[union-attr]
        return
    await repo.delete_user(session, user)
    await state.clear()
    await cb.message.edit_text(t("delete.done"))  # type: ignore[union-attr]
