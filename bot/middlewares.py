from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.db import repo


class DbMiddleware(BaseMiddleware):
    """Har update uchun bitta sessiya; `session` va `user` (bo'lmasa None) handlerga beriladi."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.sessionmaker = sessionmaker

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with self.sessionmaker() as session:
            data["session"] = session
            tg_user = data.get("event_from_user")
            user = await repo.get_user(session, tg_user.id) if tg_user else None
            if user is not None and user.is_blocked:
                return None  # admin bloklagan foydalanuvchi: bot javob bermaydi
            data["user"] = user
            result = await handler(event, data)
            await session.commit()
            return result
