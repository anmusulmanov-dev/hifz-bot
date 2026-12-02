"""/progress (TZ 6.5): yodlanganlar, streak, takror sog'lig'i, tajvid statistikasi va 🎯 Mashq."""

from __future__ import annotations

import datetime as dt
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db import repo
from bot.db.models import Ayah, User
from bot.i18n import t
from bot.keyboards import inline as ikb
from bot.services.formatting import pack, percent, streaks
from bot.services.stats import top_errors
from bot.texts.tajweed_uz import rule_name

router = Router(name="progress")
MAX_SURAH_LINES = 40
TAJWEED_DAYS = 30


def progress_text(
    data: repo.ProgressData,
    quran: repo.QuranCache,
    current_juz: int,
    streak: tuple[int, int],
    errors: list[tuple[str, int]] | None = None,
) -> str:
    if data.learned == 0:
        return t("progress.empty")
    juz_total = quran.juz_totals.get(current_juz, 0)
    juz_done = data.per_juz.get(current_juz, 0)
    lines = [
        t("progress.title"),
        "",
        t("progress.learned", learned=data.learned, pct=percent(data.learned, quran.index.total)),
        t("progress.juz", juz=current_juz, done=juz_done, total=juz_total, pct=percent(juz_done, juz_total)),
        t("progress.streak", streak=streak[0], best=streak[1]),
        t("progress.health", due=data.due_today, overdue=data.overdue, mastered=data.mastered),
        "",
        t("progress.tajweed_title"),
    ]
    if errors:
        lines += [t("progress.tajweed_line", name=escape(rule_name(r)), n=n) for r, n in errors]
    else:
        lines.append(t("progress.tajweed_none"))
    lines += ["", t("progress.surahs")]
    surahs = sorted(data.per_surah.items())
    for sid, done in surahs[:MAX_SURAH_LINES]:
        total = quran.surah_counts.get(sid, 0)
        lines.append(
            t(
                "progress.surah_line",
                icon="✅" if done >= total else "🟡",
                name=escape(quran.surah_names.get(sid, str(sid))),
                done=done,
                total=total,
            )
        )
    if len(surahs) > MAX_SURAH_LINES:
        lines.append(t("progress.more", n=len(surahs) - MAX_SURAH_LINES))
    return "\n".join(lines)


@router.message(Command("progress"))
async def cmd_progress(message: Message, session: AsyncSession, user: User | None, quran: repo.QuranCache) -> None:
    if user is None or not user.onboarded:
        await message.answer(t("need_start"))
        return
    today = repo.local_today(user)
    data = await repo.progress(session, user.id, today)
    current_juz = 30
    if user.current_ayah_id:
        a = await session.get(Ayah, user.current_ayah_id)
        current_juz = a.juz if a else current_juz
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=TAJWEED_DAYS)
    errors = top_errors(await repo.rule_errors_since(session, user.id, since), 3)
    text = progress_text(data, quran, current_juz, streaks(await repo.active_days(session, user.id), today), errors)
    markup = ikb.practice_buttons([(r, rule_name(r)) for r, _ in errors]) if data.learned else None
    chunks = pack(text.split("\n\n"))
    for k, chunk in enumerate(chunks):
        await message.answer(chunk, reply_markup=markup if k == len(chunks) - 1 else None)
