"""Integratsion test (haqiqiy PostgreSQL): 1-bosqich qabul mezoni ssenariysi.

1-kun: foydalanuvchi sozlangan, /bugun → 3 ta yangi oyat kartasi → ✅ Yodladim ×3 → bog'lab yodlash → reja bajarildi.
2-kun: 06:00 da eslatma keladi ("3 ta takror"), /bugun avval o'sha 3 oyatni takrorga chiqaradi.

TEST_DATABASE_URL berilmasa test o'tkazib yuboriladi.
"""

from __future__ import annotations

import datetime as dt
import os
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from bot.db import repo
from bot.db.models import Ayah, Base, RecitationAttempt, Surah
from bot.db.session import make_sessionmaker
from bot.handlers import flow
from bot.scheduler import reminders
from bot.services import audio

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

TZ = ZoneInfo("Asia/Tashkent")
DAY1 = dt.date(2026, 12, 2)
DAY2 = DAY1 + dt.timedelta(days=1)


class FakeBot:
    """Yuborilgan xabarlarni yozib oluvchi Bot o'rnini bosuvchi."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []
        self._n = 0

    async def send_message(self, chat_id: int, text: str, **kw: Any) -> SimpleNamespace:
        self.sent.append(("text", text))
        return SimpleNamespace(message_id=self._next())

    async def send_photo(self, chat_id: int, photo: Any, **kw: Any) -> SimpleNamespace:
        self.sent.append(("text", kw.get("caption") or ""))
        return SimpleNamespace(photo=[SimpleNamespace(file_id=f"photo{self._next()}")])

    async def send_audio(self, chat_id: int, audio_: Any, **kw: Any) -> SimpleNamespace:
        self.sent.append(("audio", kw.get("caption")))
        return SimpleNamespace(audio=SimpleNamespace(file_id=f"file{self._next()}"))

    async def send_chat_action(self, *a: Any, **kw: Any) -> None:
        pass

    def _next(self) -> int:
        self._n += 1
        return self._n

    def texts(self) -> list[str]:
        return [x for k, x in self.sent if k == "text"]


@pytest.fixture
async def db(monkeypatch):
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    sm = make_sessionmaker(engine)
    async with sm() as s:  # kichik Qur'on: An-Naba 1–6 (30-pora) va An-Naziat 1–2
        s.add_all(
            [
                Surah(id=78, name_ar="النبإ", name_uz="An-Naba", ayah_count=6, revelation_place="meccan"),
                Surah(id=79, name_ar="النازعات", name_uz="An-Naziat", ayah_count=2, revelation_place="meccan"),
            ]
        )
        await s.flush()
        rows = [(78, n) for n in range(1, 7)] + [(79, 1), (79, 2)]
        for i, (su, n) in enumerate(rows, start=1):
            # oyat raqami oxirgi so'zda: takror kartochkasida (faqat 2 so'z) ko'rinmasligi kerak
            s.add(
                Ayah(
                    id=i,
                    surah_id=su,
                    ayah_number=n,
                    text_uthmani=f"نص كلمة أخرى {su}:{n}",
                    text_simple="x",
                    words=["نص", "كلمة", "أخرى", f"{su}:{n}"],
                    translation_uz_latn=f"tarjima {n}",
                    translation_uz_cyrl=None,
                    transliteration=None,
                    juz=30,
                    hizb=59,
                    page=582,
                    parts=None,
                )
            )
        await s.commit()

    async def fake_mp3(reciter: str, surah: int, ayah: int) -> bytes:
        return b"ID3fake"

    async def fake_joined(reciter: str, keys: list) -> bytes:
        return b"ID3joined"

    monkeypatch.setattr(audio, "fetch_mp3", fake_mp3)
    monkeypatch.setattr(audio, "joined", fake_joined)
    yield sm
    await engine.dispose()


def at(day: dt.date, h: int, m: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=TZ)


def freeze(monkeypatch, moment: dt.datetime) -> None:
    monkeypatch.setattr(repo, "local_today", lambda user, now=None: moment.astimezone(ZoneInfo(user.timezone)).date())


async def test_day1_learn_then_day2_reminder_and_reviews(db, monkeypatch):
    sm = db
    bot = FakeBot()
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=100, user_id=100))

    async with sm() as s:
        quran = await repo.load_quran(s)
        user = await repo.get_or_create_user(s, 100, "Test", None)
        user.timezone, user.daily_new_ayahs, user.start_surah, user.direction = "Asia/Tashkent", 3, 78, "backward"
        user.onboarded = True
        await s.commit()

    # ── 1-kun, 07:00: dars ──
    freeze(monkeypatch, at(DAY1, 7))
    async with sm() as s:
        user = await repo.get_user(s, 100)
        summary, empty = await flow.plan_text(s, user)
        assert not empty and "<b>3</b> ta yangi oyat + <b>0</b> ta takror" in summary
        await flow.advance(bot, s, quran, state, 100, user)
        for expected_id in (1, 2, 3):
            # oxirgi yuborilgan karta — kutilgan oyat (78:1, 78:2, 78:3)
            assert any(f"An-Naba, {expected_id}<" in x for x in bot.texts()[-3:])
            assert await repo.mark_learned(s, quran, user, expected_id, repo.local_today(user))
            await flow.remember_learned(state, user, expected_id)
            await s.flush()
            await flow.advance(bot, s, quran, state, 100, user)
        await s.commit()
    assert ("audio", "🔗 An-Naba 1–3") in bot.sent  # bog'lab yodlash
    assert "reja bajarildi" in bot.texts()[-1]
    async with sm() as s:
        user = await repo.get_user(s, 100)
        assert user.current_ayah_id == 4
        assert await repo.due_ayah_ids(s, user.id, DAY1, 50) == []  # bugun takror yo'q
        assert await repo.due_ayah_ids(s, user.id, DAY2, 50) == [1, 2, 3]

    # ── 2-kun, 05:59 — hali eslatma yo'q; 06:00 — eslatma ──
    bot2 = FakeBot()
    freeze(monkeypatch, at(DAY2, 6))
    assert await reminders.tick(bot2, sm, now=at(DAY2, 5, 59)) == 0
    assert await reminders.tick(bot2, sm, now=at(DAY2, 6, 0)) == 1
    assert "<b>3</b> ta yangi oyat + <b>3</b> ta takror" in bot2.texts()[-1]
    assert await reminders.tick(bot2, sm, now=at(DAY2, 6, 1)) == 0  # takrorlanmaydi

    # ── 2-kun: /bugun avval takror ──
    bot3 = FakeBot()
    async with sm() as s:
        user = await repo.get_user(s, 100)
        await flow.advance(bot3, s, quran, state, 100, user)
        assert "Takror 1/3" in bot3.texts()[-1] and "78:1" not in bot3.texts()[-1]  # faqat oyat boshi
        for aid in (1, 2, 3):
            row = await repo.grade(s, user, aid, "good", DAY2)
            assert row.interval_days == 3 and row.due_date == DAY2 + dt.timedelta(days=3)
            await s.flush()
            await flow.advance(bot3, s, quran, state, 100, user)
        # takrorlardan keyin yangi dars: 78:4
        assert any("An-Naba, 4<" in x for x in bot3.texts()[-2:])
        await s.commit()


async def test_evening_reminder_and_blocked_user(db, monkeypatch):
    sm = db
    async with sm() as s:
        u = await repo.get_or_create_user(s, 200, "A", None)
        u.onboarded, u.timezone = True, "Asia/Tashkent"
        await s.commit()

    class Blocked(FakeBot):
        async def send_message(self, chat_id, text, **kw):
            from aiogram.exceptions import TelegramForbiddenError
            from aiogram.methods import SendMessage

            raise TelegramForbiddenError(SendMessage(chat_id=chat_id, text=text), "blocked")

    bot = FakeBot()
    assert await reminders.tick(bot, sm, now=at(DAY1, 21, 0)) == 1
    assert "mashq qilmadingiz" in bot.texts()[-1]
    async with sm() as s:
        u = await repo.get_user(s, 200)
        u.last_reminder_date = None
        await s.commit()
    assert await reminders.tick(Blocked(), sm, now=at(DAY2, 6, 0)) == 0
    async with sm() as s:
        assert (await repo.get_user(s, 200)).is_active is False


async def test_delete_user_cascades(db):
    sm = db
    async with sm() as s:
        quran = await repo.load_quran(s)
        u = await repo.get_or_create_user(s, 300, "B", None)
        await s.flush()
        await repo.mark_learned(s, quran, u, 1, DAY1)
        await s.commit()
    async with sm() as s:
        await repo.delete_user(s, await repo.get_user(s, 300))
        await s.commit()
    async with sm() as s:
        assert (await s.execute(text("select count(*) from user_ayah"))).scalar() == 0
        assert (await s.execute(text("select count(*) from daily_log"))).scalar() == 0


async def test_weekly_report_on_sunday(db, monkeypatch):
    sm = db
    sunday = dt.date(2026, 12, 6)
    async with sm() as s:
        quran = await repo.load_quran(s)
        u = await repo.get_or_create_user(s, 400, "C", None)
        u.onboarded, u.timezone = True, "Asia/Tashkent"
        u.last_reminder_date = sunday  # ertalabki eslatma bu testga aralashmasin
        await s.flush()
        for i, aid in enumerate((1, 2, 3)):
            await repo.mark_learned(s, quran, u, aid, sunday - dt.timedelta(days=i))
        s.add(
            RecitationAttempt(
                user_id=u.id, ayah_id=1, part_index=None, duration_sec=4.0, score=80, words=[], rule_errors={"gunna": 4}
            )
        )
        await s.commit()

    bot = FakeBot()
    assert await reminders.tick(bot, sm, now=at(sunday, 19, 59)) == 0
    assert await reminders.tick(bot, sm, now=at(sunday, 20, 0)) == 1
    report = bot.texts()[-1]
    assert "Haftalik hisobot" in report and "30.11 – 06.12" in report
    assert "Yangi oyatlar: <b>3</b>" in report and "oʻrtacha 80/100" in report
    assert "Faol kunlar: 3/7" in report and "Gʻunna (4 marta)" in report
    assert await reminders.tick(bot, sm, now=at(sunday, 20, 1)) == 0  # takrorlanmaydi


async def test_morning_reminder_lists_task_due_tomorrow(db):
    sm = db
    async with sm() as s:
        teacher = await repo.get_or_create_user(s, 500, "Ustoz", None)
        student = await repo.get_or_create_user(s, 501, "Shogird", None)
        student.onboarded, student.timezone = True, "Asia/Tashkent"
        await s.flush()
        g = await repo.create_group(s, teacher, "Halqa", "code1")
        await repo.join_group(s, g, student)
        await repo.add_task(s, g.id, 1, 3, DAY1 + dt.timedelta(days=1), None)
        await s.commit()
    bot = FakeBot()
    assert await reminders.tick(bot, sm, now=at(DAY1, 6, 0)) == 1
    msg = bot.texts()[-1]
    assert "📝 Vazifa: <b>An-Naba 1–3</b> — muddat ertaga (0/3" in msg
