"""Handlerlar end-to-end: haqiqiy aiogram Dispatcher + soxta Telegram sessiyasi + haqiqiy PostgreSQL.

Ssenariy (qabul mezoni "yangi foydalanuvchi 2 daqiqada sozlab birinchi darsni oladi"):
/start → 30-pora → 3 oyat → qori → 06:00 → Asia/Tashkent → lotin tarjima → transliteratsiya yo'q
→ "Hozir boshlaymiz" → 1-oyat kartasi (matn + audio + tugmalar) → ✅ Yodladim → 2-oyat kartasi.
"""

from __future__ import annotations

import datetime as dt
import os
import subprocess
from typing import Any

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendAudio, SendMessage, TelegramMethod
from aiogram.types import Audio, CallbackQuery, Chat, Message, Update, User
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from bot.db import repo
from bot.db.models import Ayah, Base, Surah
from bot.db.session import make_sessionmaker
from bot.handlers import help as help_h
from bot.handlers import lesson, progress, settings, start
from bot.middlewares import DbMiddleware
from bot.services import audio

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

CHAT = Chat(id=42, type="private")
TG_USER = User(id=42, is_bot=False, first_name="Anvar")


class FakeSession(BaseSession):
    """Bot API so'rovlarini yozib oladi va mos soxta javob qaytaradi."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self._id = 100

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        self.requests.append(method)
        self._id += 1
        now = dt.datetime.now(dt.UTC)
        if isinstance(method, SendMessage):
            return Message(message_id=self._id, date=now, chat=CHAT, text=method.text, reply_markup=method.reply_markup)
        if isinstance(method, SendAudio):
            return Message(
                message_id=self._id,
                date=now,
                chat=CHAT,
                caption=method.caption,
                audio=Audio(file_id=f"F{self._id}", file_unique_id=f"U{self._id}", duration=5),
                reply_markup=method.reply_markup,
            )
        return True

    async def stream_content(self, *a: Any, **kw: Any):  # pragma: no cover
        yield b""

    async def close(self) -> None:
        pass

    # ── yordamchilar ──
    def sent(self) -> list[TelegramMethod[Any]]:
        return [r for r in self.requests if isinstance(r, SendMessage | SendAudio)]

    def last_markup_buttons(self) -> list[tuple[str, str]]:
        for r in reversed(self.sent()):
            if r.reply_markup is not None:
                return [(b.text, b.callback_data) for row in r.reply_markup.inline_keyboard for b in row]
        return []


@pytest.fixture
async def env(monkeypatch):
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        s.add(Surah(id=1, name_ar="الفاتحة", name_uz="Al-Faatiha", ayah_count=1, revelation_place="meccan"))
        s.add(Surah(id=78, name_ar="النبإ", name_uz="An-Naba", ayah_count=3, revelation_place="meccan"))
        s.add(Surah(id=112, name_ar="الإخلاص", name_uz="Al-Ikhlaas", ayah_count=1, revelation_place="meccan"))
        await s.flush()
        rows = [(1, 1, 1, 1), (5673, 78, 1, 30), (5674, 78, 2, 30), (5675, 78, 3, 30), (6222, 112, 1, 30)]
        for aid, su, n, juz in rows:
            s.add(
                Ayah(
                    id=aid,
                    surah_id=su,
                    ayah_number=n,
                    text_uthmani=f"عَمَّ {su}:{n}",
                    text_simple="x",
                    words=["عَمَّ", "يَتَسَآءَلُونَ", f"{su}:{n}"],
                    translation_uz_latn=f"Tarjima {su}:{n}",
                    translation_uz_cyrl=None,
                    transliteration=f"Translit {su}:{n}",
                    juz=juz,
                    hizb=1,
                    page=582,
                    parts=None,
                )
            )
        await s.commit()
        quran = await repo.load_quran(s)

    # haqiqiy 1 soniyalik mp3 (takror ×N ffmpeg bilan haqiqatan yasaladi)
    tone = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=1", "-f", "mp3", "pipe:1"],
        capture_output=True,
        check=True,
    ).stdout

    async def fake_mp3(reciter: str, surah: int, ayah: int) -> bytes:
        return tone

    monkeypatch.setattr(audio, "fetch_mp3", fake_mp3)

    fake = FakeSession()
    bot = Bot("123456:TEST", session=fake, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp["quran"] = quran
    dp.update.outer_middleware(DbMiddleware(sm))
    routers = (start.router, lesson.router, progress.router, settings.router, help_h.router)
    for r in routers:
        dp.include_router(r)
    yield bot, dp, fake, sm
    for r in routers:  # modul darajasidagi routerlarni keyingi test uchun ajratish
        r._parent_router = None
    await engine.dispose()


_uid = 0


def _next() -> int:
    global _uid
    _uid += 1
    return _uid


async def send_text(bot: Bot, dp: Dispatcher, txt: str) -> None:
    msg = Message(message_id=_next(), date=dt.datetime.now(dt.UTC), chat=CHAT, from_user=TG_USER, text=txt)
    await dp.feed_update(bot, Update(update_id=_next(), message=msg))


async def press(bot: Bot, dp: Dispatcher, data: str) -> None:
    msg = Message(message_id=_next(), date=dt.datetime.now(dt.UTC), chat=CHAT, text="…")
    cb = CallbackQuery(id=str(_next()), from_user=TG_USER, chat_instance="ci", message=msg, data=data)
    await dp.feed_update(bot, Update(update_id=_next(), callback_query=cb))


def button(fake: FakeSession, label_part: str) -> str:
    for txt, data in fake.last_markup_buttons():
        if label_part in txt:
            return data
    raise AssertionError(f"button {label_part!r} not in {fake.last_markup_buttons()}")


def texts(fake: FakeSession) -> list[str]:
    return [r.text if isinstance(r, SendMessage) else (r.caption or "<audio>") for r in fake.sent()]


async def test_onboarding_to_first_lesson(env):
    bot, dp, fake, sm = env

    await send_text(bot, dp, "/start")
    assert "Assalomu alaykum, Anvar" in texts(fake)[0] and "ustozning oʻrnini bosmaydi" in texts(fake)[0]
    await press(bot, dp, button(fake, "30-pora"))
    assert "Kuniga nechta" in texts(fake)[-1]
    await press(bot, dp, button(fake, "3"))
    assert "Qorini tanlang" in texts(fake)[-1]
    await press(bot, dp, button(fake, "🔊"))  # namuna
    assert isinstance(fake.sent()[-1], SendAudio)
    await press(bot, dp, button(fake, "Husariy"))
    assert "eslatma" in texts(fake)[-1]
    await press(bot, dp, button(fake, "06:00"))
    await press(bot, dp, button(fake, "Asia/Tashkent"))
    await press(bot, dp, button(fake, "lotin"))
    await press(bot, dp, button(fake, "Yoʻq"))
    done = texts(fake)[-1]
    assert "Tayyor" in done and "3 ta oyat" in done and "Husariy" in done and "06:00 (Asia/Tashkent)" in done

    async with sm() as s:
        u = await repo.get_user(s, 42)
        assert u.onboarded and u.daily_new_ayahs == 3 and u.reciter == "Husary_128kbps"
        assert u.start_surah == 78 and u.direction == "backward" and u.current_ayah_id == 5673
        assert u.reminder_time == dt.time(6, 0) and u.translation == "latn" and not u.show_transliteration

    # "Hozir boshlaymiz" → 1-oyat kartasi
    await press(bot, dp, button(fake, "Hozir boshlaymiz"))
    tail = texts(fake)[-2:]
    assert "An-Naba, 1" in tail[0] and "Tarjima 78:1" in tail[0] and "Translit" not in tail[0]
    assert isinstance(fake.sent()[-1], SendAudio)
    buttons_of_card = fake.last_markup_buttons()
    assert [t for t, _ in buttons_of_card] == ["🔁 Takror ×5", "✅ Yodladim", "➡️ Keyingisi"]

    # Takror ×5: audio yasaladi va file_id (repeat=5) keshlanadi
    await press(bot, dp, button(fake, "Takror ×5"))
    assert isinstance(fake.sent()[-1], SendAudio) and "×5" in texts(fake)[-1]
    async with sm() as s:
        assert await repo.cached_file_id(s, "Husary_128kbps", 5673, 5) is not None
        assert await repo.cached_file_id(s, "Husary_128kbps", 5673, 1) is not None

    # ✅ Yodladim (1-oyat kartasidagi tugma) → keyingi oyat
    learned_cb = next(d for t, d in buttons_of_card if "Yodladim" in t)
    await press(bot, dp, learned_cb)
    joined = "\n".join(texts(fake)[-4:])
    assert "yodlanganlarga qoʻshildi" in joined and "An-Naba, 2" in joined

    # /progress, /sozlamalar, /yordam ishlaydi
    await send_text(bot, dp, "/progress")
    assert "Yodlangan: <b>1</b>" in texts(fake)[-1]
    await send_text(bot, dp, "/sozlamalar")
    assert "Kunlik hajm: 3" in texts(fake)[-1]
    await press(bot, dp, button(fake, "Kunlik hajm"))
    await press(bot, dp, button(fake, "5"))
    async with sm() as s:
        assert (await repo.get_user(s, 42)).daily_new_ayahs == 5
    await send_text(bot, dp, "/yordam")
    assert "Tanzil.net" in texts(fake)[-1]


async def test_delete_my_data(env):
    bot, dp, fake, sm = env
    await send_text(bot, dp, "/start")
    await send_text(bot, dp, "/malumotlarimni_ochir")
    await press(bot, dp, button(fake, "hammasini"))
    async with sm() as s:
        assert await repo.get_user(s, 42) is None


async def test_commands_before_start(env):
    bot, dp, fake, _ = env
    for cmd in ("/bugun", "/takror", "/progress", "/sozlamalar"):
        await send_text(bot, dp, cmd)
        assert "/start" in texts(fake)[-1]
