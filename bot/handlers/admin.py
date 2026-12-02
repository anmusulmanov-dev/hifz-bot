"""/admin_stats — faqat ADMIN_TG_ID uchun."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import get_settings
from bot.db import repo
from bot.i18n import t
from bot.services import tajweed_client

router = Router(name="admin")


@router.message(Command("admin_stats"))
async def cmd_admin_stats(message: Message, session: AsyncSession) -> None:
    s = get_settings()
    if not s.admin_tg_id or message.from_user is None or message.from_user.id != s.admin_tg_id:
        await message.answer(t("admin.only"))
        return
    today = dt.datetime.now(ZoneInfo(s.default_timezone)).date()
    st = await repo.admin_stats(session, today)
    ok = await tajweed_client.health()
    await message.answer(
        t(
            "admin.stats",
            users=st.users,
            onboarded=st.onboarded,
            active=st.active,
            today_active=st.today_active,
            rec_today=st.recitations_today,
            rec_total=st.recitations_total,
            groups=st.groups,
            service=t("admin.service_ok") if ok else t("admin.service_down"),
        )
    )
