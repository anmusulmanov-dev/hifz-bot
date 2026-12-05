"""Handlerlar end-to-end: haqiqiy aiogram Dispatcher + soxta Telegram sessiyasi + haqiqiy PostgreSQL.

Ssenariy (qabul mezoni "yangi foydalanuvchi 2 daqiqada sozlab birinchi darsni oladi"):
/start → 30-pora → 3 oyat → qori → 06:00 → Asia/Tashkent → lotin tarjima → transliteratsiya yo'q
→ "Hozir boshlaymiz" → 1-oyat kartasi (matn + audio + tugmalar) → ✅ Yodladim → 2-oyat kartasi.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import (
    AnswerCallbackQuery,
    ForwardMessage,
    GetFile,
    GetMe,
    SendAudio,
    SendMessage,
    SendPhoto,
    TelegramMethod,
)
from aiogram.types import Audio, CallbackQuery, Chat, File, Message, PhotoSize, Update, User, Voice
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from bot.db import repo
from bot.db.models import Ayah, Base, Surah, UserAyah
from bot.db.session import make_sessionmaker
from bot.handlers import admin, groups, lesson, progress, recite, settings, start
from bot.handlers import help as help_h
from bot.middlewares import DbMiddleware
from bot.services import audio
from bot.services import tajweed_client as tc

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
            return Message(
                message_id=self._id, date=now, chat=CHAT, text=method.text, reply_markup=method.reply_markup
            ).as_(bot)
        if isinstance(method, SendAudio):
            return Message(
                message_id=self._id,
                date=now,
                chat=CHAT,
                caption=method.caption,
                audio=Audio(file_id=f"F{self._id}", file_unique_id=f"U{self._id}", duration=5),
                reply_markup=method.reply_markup,
            ).as_(bot)
        if isinstance(method, SendPhoto):
            return Message(
                message_id=self._id,
                date=now,
                chat=CHAT,
                caption=method.caption,
                photo=[PhotoSize(file_id=f"P{self._id}", file_unique_id=f"PU{self._id}", width=1080, height=200)],
                reply_markup=method.reply_markup,
            ).as_(bot)
        if isinstance(method, GetMe):
            return User(id=1, is_bot=True, first_name="hifz", username="hifzuzbot")
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="u", file_path="voice/file_1.oga")
        return True

    async def stream_content(self, *a: Any, **kw: Any):
        yield b"OggS-fake-voice"

    async def close(self) -> None:
        pass

    # ── yordamchilar ──
    def sent(self) -> list[TelegramMethod[Any]]:
        return [r for r in self.requests if isinstance(r, SendMessage | SendAudio | SendPhoto)]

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
                    parts=[[0, 2], [2, 3]] if aid == 5674 else None,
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

    # soxta tajvid servisi: so'ralgan so'zlar oralig'i bo'yicha javob; service["down"] = True — ishlamaydi
    service: dict[str, Any] = {"down": False, "calls": [], "status": "ok"}

    def handle(req: httpx.Request) -> httpx.Response:
        if service["down"]:
            raise httpx.ConnectError("refused", request=req)
        if req.url.path == "/search":
            service["calls"].append({"search": True})
            return httpx.Response(
                200,
                json={
                    "duration_sec": 4.0,
                    "phonetic": "x",
                    "matches": [{"ayah_id": 5674, "score": 97.0}, {"ayah_id": 1, "score": 60.0}],
                },
            )
        if req.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "model": "tajweed-v2-int8"})
        body = req.content.decode(errors="ignore")
        fields = dict(re.findall(r'name="(\w+)"\r\n\r\n([^\r]*)\r\n', body))
        service["calls"].append(fields)
        aid = int(fields["ayah_id"])
        if req.url.path == "/analyze_long":
            fields["long"] = "1"
            words = [
                {"index": i, "ayah_id": a, "text": f"w{i}",
                 "status": "missing" if a in service.get("skip", ()) else service["status"], "remarks": []}
                for a in range(aid, int(fields["ayah_to"]) + 1) for i in range(3)
            ]  # fmt: skip
            return httpx.Response(200, json={"ayah_id": aid, "ayah_to": int(fields["ayah_to"]), "duration_sec": 95.0,
                                             "score": 80, "chunks": 4, "words": words})  # fmt: skip
        ws, we = int(fields.get("word_start", 0)), int(fields.get("word_end", 3))
        words = [
            {"index": i, "ayah_id": aid, "text": f"w{i}", "status": service["status"], "remarks": []}
            for i in range(ws, we)
        ]
        payload = {"ayah_id": aid, "duration_sec": 4.0, "score": 100, "words": words, "rule_errors": {}}
        return httpx.Response(200, json=payload)

    tc.set_client(httpx.AsyncClient(base_url="http://tajweed:8000", transport=httpx.MockTransport(handle)))

    fake = FakeSession()
    bot = Bot("123456:TEST", session=fake, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp["quran"] = quran
    dp.update.outer_middleware(DbMiddleware(sm))
    routers = (
        start.router,
        lesson.router,
        progress.router,
        settings.router,
        help_h.router,
        groups.router,
        admin.router,
        recite.router,
    )
    for r in routers:
        dp.include_router(r)
    yield SimpleNamespace(bot=bot, dp=dp, fake=fake, sm=sm, service=service)
    tc.set_client(None)
    for r in routers:  # modul darajasidagi routerlarni keyingi test uchun ajratish
        r._parent_router = None
    await engine.dispose()


_uid = 0


def _next() -> int:
    global _uid
    _uid += 1
    return _uid


async def send_text(bot: Bot, dp: Dispatcher, txt: str, who: User = TG_USER) -> None:
    chat = Chat(id=who.id, type="private")
    msg = Message(message_id=_next(), date=dt.datetime.now(dt.UTC), chat=chat, from_user=who, text=txt)
    await dp.feed_update(bot, Update(update_id=_next(), message=msg))


async def press(bot: Bot, dp: Dispatcher, data: str, who: User = TG_USER) -> None:
    chat = Chat(id=who.id, type="private")
    msg = Message(message_id=_next(), date=dt.datetime.now(dt.UTC), chat=chat, text="…")
    cb = CallbackQuery(id=str(_next()), from_user=who, chat_instance="ci", message=msg, data=data)
    await dp.feed_update(bot, Update(update_id=_next(), callback_query=cb))


def button(fake: FakeSession, label_part: str) -> str:
    for txt, data in fake.last_markup_buttons():
        if label_part in txt:
            return data
    raise AssertionError(f"button {label_part!r} not in {fake.last_markup_buttons()}")


def texts(fake: FakeSession) -> list[str]:
    return [r.text if isinstance(r, SendMessage) else (r.caption or "<audio>") for r in fake.sent()]


async def test_onboarding_to_first_lesson(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm

    await send_text(bot, dp, "/start")
    assert "Assalomu alaykum, Anvar" in texts(fake)[0] and "ustozning oʻrnini bosmaydi" in texts(fake)[0]
    await press(bot, dp, button(fake, "30-pora"))
    assert "Kuniga nechta" in texts(fake)[-1]
    await press(bot, dp, button(fake, "3"))
    assert "Qorini tanlang" in texts(fake)[-1]
    await press(bot, dp, button(fake, "🔊"))  # namuna
    assert isinstance(fake.sent()[-1], SendAudio)
    await press(bot, dp, button(fake, "Mahmud Xalil Husariy"))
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
    assert [t for t, _ in buttons_of_card] == ["🔁 Takror ×5", "🎙 Oʻqib tekshirish", "✅ Yodladim", "➡️ Keyingisi"]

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
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await send_text(bot, dp, "/start")
    await send_text(bot, dp, "/malumotlarimni_ochir")
    await press(bot, dp, button(fake, "hammasini"))
    async with sm() as s:
        assert await repo.get_user(s, 42) is None


async def test_commands_before_start(env):
    bot, dp, fake = env.bot, env.dp, env.fake
    for cmd in ("/bugun", "/takror", "/progress", "/sozlamalar"):
        await send_text(bot, dp, cmd)
        assert "/start" in texts(fake)[-1]


# ── 2-bosqich: ovozli tekshiruv ──


async def send_voice(bot: Bot, dp: Dispatcher, duration: int = 5, who: User = TG_USER) -> None:
    msg = Message(
        message_id=_next(),
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=who.id, type="private"),
        from_user=who,
        voice=Voice(file_id=f"V{_next()}", file_unique_id="vu", duration=duration),
    )
    await dp.feed_update(bot, Update(update_id=_next(), message=msg))


async def onboarded_user(sm, learned_due: list[int] | None = None, who: User = TG_USER) -> None:
    async with sm() as s:
        u = await repo.get_or_create_user(s, who.id, who.first_name, None)
        u.onboarded, u.start_surah, u.direction, u.timezone = True, 78, "backward", "Asia/Tashkent"
        await s.flush()
        today = repo.local_today(u)
        for aid in learned_due or []:
            s.add(
                UserAyah(
                    user_id=u.id,
                    ayah_id=aid,
                    status="learning",
                    interval_days=1,
                    ease=2.5,
                    due_date=today,
                    reps=0,
                    lapses=0,
                )
            )
        await s.commit()


async def test_free_check_with_voice(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    await send_text(bot, dp, "/tekshir 78:1")
    assert "An-Naba, 1" in texts(fake)[-1] and "ovozli xabar" in texts(fake)[-1]
    await send_voice(bot, dp)
    result = texts(fake)[-1]
    assert result.startswith("📖 An-Naba, 1 · Natija: <b>100/100</b>")
    assert "✅ عَمَّ  ✅ يَتَسَآءَلُونَ  ✅ 78:1" in result  # bazadagi (Tanzil) so'zlar ko'rsatiladi
    assert "Hifz: xato yoʻq" in result
    assert [t for t, _ in fake.last_markup_buttons()][:2] == ["🔁 Qayta oʻqish", "🔊 Qorini eshitish"]
    assert env.service["calls"][-1]["ayah_id"] == "5673"
    async with sm() as s:
        assert (await s.execute(text("select count(*) from recitation_attempts"))).scalar() == 1
        assert (await s.execute(text("select recite_count from daily_log"))).scalar() == 1
    # holat tozalandi: yana ovoz yuborilsa — ko'rsatma
    await send_voice(bot, dp)
    assert "Bu oyat" in texts(fake)[-1]
    assert [t for t, _ in fake.last_markup_buttons()] == ["📖 An-Naba, 2"]


async def test_review_voice_sets_srs_grade_once(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm, learned_due=[5673])
    await send_text(bot, dp, "/takror")
    assert "Takror 1/1" in texts(fake)[-1]
    await press(bot, dp, button(fake, "Oʻqib yuboring"))
    await send_voice(bot, dp)
    assert "Baho: Bildim" in texts(fake)[-1] and "3 kundan keyin" in texts(fake)[-1]
    async with sm() as s:
        row = await s.get(UserAyah, (1, 5673))
        assert row.interval_days == 3 and row.last_result == "good"
    # qayta o'qish SRS'ni ikkinchi marta o'zgartirmaydi
    env.service["status"] = "missing"
    await press(bot, dp, button(fake, "Qayta"))
    await send_voice(bot, dp)
    assert "Baho" not in texts(fake)[-1] and "3 ta soʻz tushib qolgan" in texts(fake)[-1]
    async with sm() as s:
        assert (await s.get(UserAyah, (1, 5673))).interval_days == 3
    await press(bot, dp, button(fake, "Keyingisi"))
    assert "takrorlar tugadi" in texts(fake)[-1]


async def test_long_voice_goes_to_long_check(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    await send_text(bot, dp, "/tekshir 78:2")
    await send_voice(bot, dp, duration=45)  # 30 s dan uzun — bo'laklarga bo'linmaydi, uzun tekshiruvga ketadi
    final = texts(fake)[-1]
    assert final.startswith("📖 An-Naba, 2 · Natija: <b>100/100</b>") and final.count("✅") == 3
    assert [(c["long"], c["ayah_id"], c["ayah_to"]) for c in env.service["calls"]] == [("1", "5674", "5674")]
    await send_text(bot, dp, "/tekshir 78:2")
    await send_voice(bot, dp, duration=16 * 60)
    assert "15 daqiqadan uzun" in texts(fake)[-1] and len(env.service["calls"]) == 1


async def test_tekshir_whole_surah_and_range(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    env.service["skip"] = {5674}
    await send_text(bot, dp, "/tekshir 78")
    assert "An-Naba, 1–3" in texts(fake)[-1] and "15 daqiqagacha" in texts(fake)[-1]
    await send_voice(bot, dp, duration=95)
    assert "Uzun oʻqish tekshirilmoqda" in "\n".join(texts(fake)[-3:])
    final = texts(fake)[-1]
    assert final.startswith("📖 An-Naba, 1 – 3") and "3 ta soʻz tushib qolgan" in final
    assert (env.service["calls"][-1]["ayah_id"], env.service["calls"][-1]["ayah_to"]) == ("5673", "5675")
    async with sm() as s:  # har oyat uchun alohida urinish
        assert (await s.execute(text("select count(*) from recitation_attempts"))).scalar() == 3
    # qisqa diapazon va qisqa ovoz — oddiy tekshiruv
    await send_text(bot, dp, "/tekshir 78:2-3")
    await send_voice(bot, dp, duration=20)
    assert "long" not in env.service["calls"][-1] and env.service["calls"][-1]["ayah_to"] == "5675"
    await send_text(bot, dp, "/tekshir 78:2-9")
    assert "topilmadi" in texts(fake)[-1].lower() or "yoʻq" in texts(fake)[-1].lower()


async def test_service_down_falls_back_to_manual(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm, learned_due=[5673])
    env.service["down"] = True
    await send_text(bot, dp, "/takror")
    await press(bot, dp, button(fake, "Oʻqib yuboring"))
    await send_voice(bot, dp)
    joined = "\n".join(texts(fake)[-3:])
    assert "vaqtincha ishlamayapti" in joined
    assert [t for t, _ in fake.last_markup_buttons()][:3] == ["✅ Bildim", "🤏 Qiynaldim", "❌ Adashdim"]
    await press(bot, dp, button(fake, "Qiynaldim"))
    async with sm() as s:
        assert (await s.get(UserAyah, (1, 5673))).last_result == "hard"
    # yangi dars rejimida ham bot qulamaydi
    await press(bot, dp, "rc:start:5674:l:0")
    await send_voice(bot, dp)
    assert "vaqtincha ishlamayapti" in texts(fake)[-1]
    assert "✅ Yodladim" in [t for t, _ in fake.last_markup_buttons()]


async def test_info_button_and_voice_without_state(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    await send_voice(bot, dp)
    assert "Bu oyat" in texts(fake)[-1]
    assert [t for t, _ in fake.last_markup_buttons()] == ["📖 An-Naba, 2"]
    await press(bot, dp, "if:gunna")
    ans = [r for r in fake.requests if isinstance(r, AnswerCallbackQuery)][-1]
    assert ans.show_alert and "Gʻunna" in ans.text


async def test_sura_browser(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    await send_text(bot, dp, "/sura")
    await press(bot, dp, "sp:free:3:78")
    await send_text(bot, dp, "2")
    assert "An-Naba, 2" in texts(fake)[-1]
    assert [t for t, _ in fake.last_markup_buttons()] == [
        "🔊 Eshitish",
        "🎙 Oʻqib tekshirish",
        "◀️ Oldingi",
        "Keyingi ▶️",
        "🎧 Toʻliq surani eshitish",
    ]
    await press(bot, dp, button(fake, "Eshitish"))
    assert isinstance(fake.sent()[-1], SendAudio)


# ── 3-bosqich: statistika, mashq, guruhlar, admin ──

STUDENT = User(id=77, is_bot=False, first_name="Shogird")


def sent_to(fake: FakeSession, chat_id: int) -> list[str]:
    return [
        r.text if isinstance(r, SendMessage) else (r.caption or "<audio>")
        for r in fake.sent()
        if int(r.chat_id) == chat_id
    ]


async def test_progress_tajweed_stats_and_practice(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm, learned_due=[5673, 5674])
    # ikki oyatni o'qib, g'unna xatosi bilan natija olamiz
    env.service["status"] = "warning"
    orig = env.service.copy()

    for ref in ("78:1", "78:2"):
        await send_text(bot, dp, f"/tekshir {ref}")
        await send_voice(bot, dp)
    async with sm() as s:
        # soxta servis remarks bermaydi — statistikani to'g'ridan-to'g'ri yozamiz
        await s.execute(text('update recitation_attempts set rule_errors = \'{"gunna": 3, "soz_tushgan": 2}\''))
        await s.commit()
    assert orig["status"] == "warning"

    await send_text(bot, dp, "/progress")
    msg = texts(fake)[-1]
    assert "Tajvid (oxirgi 30 kun)" in msg and "Gʻunnada koʻp adashyapsiz — 6 marta" in msg
    assert "Tushib qolgan" not in msg  # so'z tushishi tajvid statistikasiga kirmaydi
    await press(bot, dp, button(fake, "Mashq: Gʻunna"))
    joined = "\n".join(texts(fake)[-2:])
    assert "Gʻunna</b> mashqi: 2 ta oyat" in joined and "(1/2)" in joined
    env.service["status"] = "ok"
    await send_voice(bot, dp)
    assert "1/2-boʻlak qabul qilindi" in "\n".join(texts(fake)[-2:])
    await send_voice(bot, dp)
    assert texts(fake)[-1].startswith("📖 An-Naba, 1 – 2")


async def test_practice_without_errors(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm, learned_due=[5673])
    await press(bot, dp, "pr:qalqala")
    ans = [r for r in fake.requests if isinstance(r, AnswerCallbackQuery)][-1]
    assert ans.show_alert and "xato topilmadi" in ans.text


async def test_teacher_student_flow(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)  # ustoz (42)
    await send_text(bot, dp, "/guruh_yarat")
    await send_text(bot, dp, "Hifz halqasi")
    created = texts(fake)[-1]
    assert "«Hifz halqasi» guruhi yaratildi" in created
    link = next(w for w in created.split() if w.startswith("https://t.me/hifzuzbot?start=g_"))
    code = link.split("start=")[1]

    # shogird havola orqali keladi (hali sozlanmagan) → qo'shiladi va onboarding boshlanadi
    await send_text(bot, dp, f"/start {code}", who=STUDENT)
    student_msgs = sent_to(fake, STUDENT.id)
    assert "guruhiga shogird sifatida qoʻshildingiz" in student_msgs[0]
    assert "Assalomu alaykum" in student_msgs[1]
    assert "Shogird «Hifz halqasi» guruhiga qoʻshildi" in sent_to(fake, 42)[-1]
    # qayta bosilsa — "allaqachon"
    await send_text(bot, dp, f"/start {code}", who=STUDENT)
    assert any("allaqachon" in m for m in sent_to(fake, STUDENT.id)[-3:])
    await onboarded_user(sm, who=STUDENT)

    # ustoz: ro'yxat → dashboard
    await send_text(bot, dp, "/guruhlarim")
    assert "«Hifz halqasi» — ustoz, 1 shogird" in texts(fake)[-1]
    await press(bot, dp, button(fake, "Hifz halqasi"))
    dash = "\n".join(sent_to(fake, 42)[-2:])
    assert "1 shogird" in dash and "<b>Shogird</b>" in dash and "7 kun:" in dash

    # vazifa berish
    await press(bot, dp, button(fake, "Vazifa berish"))
    await send_text(bot, dp, "78:1-3 yoddan")
    assert "Vazifa berildi: An-Naba 1–3" in sent_to(fake, 42)[-1] and "1 ta shogirdga" in sent_to(fake, 42)[-1]
    notify = sent_to(fake, STUDENT.id)[-1]
    assert "Ustozdan vazifa" in notify and "An-Naba 1–3" in notify and "yoddan" in notify
    await send_text(bot, dp, "/vazifalar", who=STUDENT)
    assert "An-Naba 1–3" in sent_to(fake, STUDENT.id)[-1]

    # shogird vazifani o'qiydi va ustozga yuboradi (faqat o'zi bosganda)
    await press(bot, dp, "rc:start:5673:f:5673", who=STUDENT)
    await send_voice(bot, dp, who=STUDENT)
    assert "📤 Ustozga yuborish" in [t for t, _ in fake.last_markup_buttons()]
    forwards_before = len([r for r in fake.requests if isinstance(r, ForwardMessage)])
    await press(bot, dp, button(fake, "Ustozga yuborish"), who=STUDENT)
    fwd = [r for r in fake.requests if isinstance(r, ForwardMessage)]
    assert len(fwd) == forwards_before + 1 and int(fwd[-1].chat_id) == 42 and int(fwd[-1].from_chat_id) == STUDENT.id
    assert "🎙 Shogird: An-Naba, 1 · 100/100" in sent_to(fake, 42)[-1]

    # ustoz bo'lmagan foydalanuvchi dashboardni ocholmaydi
    await press(bot, dp, "gr:open:1", who=STUDENT)
    ans = [r for r in fake.requests if isinstance(r, AnswerCallbackQuery)][-1]
    assert ans.show_alert and "faqat guruh ustozi" in ans.text

    # shogird chiqadi
    await send_text(bot, dp, "/guruhlarim", who=STUDENT)
    await press(bot, dp, button(fake, "dan chiqish"), who=STUDENT)
    async with sm() as s:
        assert (await s.execute(text("select count(*) from group_members where role='student'"))).scalar() == 0


async def test_admin_stats_access(env, monkeypatch):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    monkeypatch.setattr(admin, "get_settings", lambda: SimpleNamespace(admin_tg_id=999, default_timezone="UTC"))
    await send_text(bot, dp, "/admin_stats")
    assert "faqat administrator" in texts(fake)[-1]
    monkeypatch.setattr(admin, "get_settings", lambda: SimpleNamespace(admin_tg_id=42, default_timezone="UTC"))
    await send_text(bot, dp, "/admin_stats")
    msg = texts(fake)[-1]
    assert "Admin statistika" in msg and "Foydalanuvchilar: 1" in msg and "Guruhlar: 0" in msg


async def test_full_surah_audio_url_then_cache(env, monkeypatch):
    from bot.services import surah_audio

    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    calls = []

    async def fake_prepare(client, reciter, surah):
        calls.append((reciter, surah))
        return f"https://cdn.mp3quran.net/audio/x/{surah:03d}.mp3"

    monkeypatch.setattr(surah_audio, "prepare", fake_prepare)
    await send_text(bot, dp, "/sura")
    await press(bot, dp, "sp:free:3:78")
    from aiogram.methods import EditMessageText

    edit = [r for r in fake.requests if isinstance(r, EditMessageText)][-1]
    labels = {b.text: b.callback_data for row in edit.reply_markup.inline_keyboard for b in row}
    await press(bot, dp, labels["🎧 Toʻliq surani eshitish"])
    audio_req = fake.sent()[-1]
    assert isinstance(audio_req, SendAudio) and audio_req.audio.endswith("/078.mp3")
    assert "An-Naba" in audio_req.caption
    await press(bot, dp, "fr:surah:78")  # ikkinchi marta — keshdan, prepare chaqirilmaydi
    assert calls == [("Alafasy_128kbps", 78)]
    assert fake.sent()[-1].audio.startswith("F")


async def test_blocked_user_is_ignored(env):
    bot, dp, fake, sm = env.bot, env.dp, env.fake, env.sm
    await onboarded_user(sm)
    async with sm() as s:
        (await repo.get_user(s, 42)).is_blocked = True
        await s.commit()
    before = len(fake.sent())
    await send_text(bot, dp, "/bugun")
    assert len(fake.sent()) == before
