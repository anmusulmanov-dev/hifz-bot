"""Telegram Mini App: API + statik frontend (bot bilan bir xil baza).

Har so'rovda `X-Telegram-Init-Data` sarlavhasi tekshiriladi (webapp/auth.py). Port faqat 127.0.0.1 da ochiladi,
tashqariga Cloudflare Tunnel orqali chiqadi.
"""

from __future__ import annotations

import datetime as dt
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.config import EVERYAYAH_URL, RECITERS, get_settings
from bot.db import repo
from bot.db.models import Ayah, Group, User
from bot.db.session import make_engine, make_sessionmaker
from bot.handlers.common import parse_time, parse_tz
from bot.services import recite as rc
from bot.services import srs, surah_audio, timings
from bot.services import tajweed_client as tc
from bot.services.formatting import streaks
from bot.services.lesson import day_plan
from bot.services.stats import parse_task, top_errors
from bot.texts.tajweed_uz import RULE_NAMES, explain, remark_text
from webapp import auth, views

log = logging.getLogger("webapp")
STATIC = Path(__file__).parent / "static"
FONTS = Path(__file__).resolve().parents[1] / "bot" / "assets" / "fonts"
MAX_AUDIO = 10 * 1024 * 1024
MAX_LONG_AUDIO = 24 * 1024 * 1024  # 15 daqiqagacha (Safari m4a ham sig'adi)

state: dict[str, Any] = {}
_busy: set[int] = set()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    logging.basicConfig(level=s.log_level)
    engine = make_engine(s.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session:
        state["quran"] = await repo.load_quran(session)
        rows = (await session.execute(select(Ayah.surah_id, func.min(Ayah.page)).group_by(Ayah.surah_id))).all()
        state["first_pages"] = {s_: p for s_, p in rows}
    state["sm"] = sm
    state["bot_username"] = await _bot_username(s.bot_token)
    import asyncio

    watcher = asyncio.create_task(_watch_bot()) if s.admin_tg_id and s.bot_token else None
    yield
    if watcher:
        watcher.cancel()
    await tc.close()
    await engine.dispose()
    state.clear()


async def _watch_bot() -> None:
    """Bot yurak urishini kuzatish: bot yiqilsa (heartbeat yo'q) — adminga to'g'ridan-to'g'ri Bot API orqali."""
    import asyncio

    from redis.asyncio import Redis

    from bot.services.monitor import HEARTBEAT_KEY, Monitor, alert_text

    mon = Monitor("bot")
    await asyncio.sleep(240)  # ishga tushganda bot ham endi ko'tarilayotgan bo'lishi mumkin
    while True:
        try:
            redis = Redis.from_url(get_settings().redis_url)
            try:
                ok = bool(await redis.exists(HEARTBEAT_KEY))
            finally:
                await redis.aclose()
        except Exception:
            ok = False
        ev = mon.check(ok)
        if ev:
            bot = _bot()
            try:
                await bot.send_message(get_settings().admin_tg_id, alert_text("bot", ev))
            except Exception:
                log.warning("cannot alert admin about bot")
            finally:
                await bot.session.close()
        await asyncio.sleep(60)


async def _bot_username(token: str) -> str | None:
    if not token:
        return None
    from aiogram import Bot

    bot = Bot(token)
    try:
        return (await bot.get_me()).username
    except Exception:
        log.warning("cannot get bot username")
        return None
    finally:
        await bot.session.close()


app = FastAPI(title="Hifz Mini App", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# ── Kirish ──


async def db() -> AsyncIterator[AsyncSession]:
    sm: async_sessionmaker[AsyncSession] = state["sm"]
    async with sm() as session:
        yield session
        await session.commit()


async def current_user(
    session: Annotated[AsyncSession, Depends(db)],
    init_data: Annotated[str, Header(alias="X-Telegram-Init-Data")] = "",
) -> User:
    try:
        tg = auth.verify(init_data, get_settings().bot_token)
    except auth.AuthError as e:
        raise HTTPException(401, "unauthorized") from e
    s = get_settings()
    user = await repo.get_or_create_user(
        session, tg.id, tg.first_name, tg.username, {"timezone": s.default_timezone, "reciter": s.default_reciter}
    )
    if user.is_blocked:
        raise HTTPException(403, "blocked")
    return user


Session = Annotated[AsyncSession, Depends(db)]
Me = Annotated[User, Depends(current_user)]


def quran() -> repo.QuranCache:
    return state["quran"]


# ── Ma'lumot shakllari ──


def surah_of(aid: int) -> int:
    q = quran()
    return q.index.surah[q.index.ids.index(aid)] if q.index.ids else 0


def ayah_json(a: Ayah, user: User, learned: set[int] | None = None) -> dict[str, Any]:
    tr = None
    if user.show_translation and user.translation != "none":
        tr = a.translation_uz_cyrl if user.translation == "cyrl" else a.translation_uz_latn
    return {
        "id": a.id,
        "surah": a.surah_id,
        "surah_name": quran().surah_names.get(a.surah_id, str(a.surah_id)),
        "number": a.ayah_number,
        "page": a.page,
        "juz": a.juz,
        "html": views.tajweed_html(a.text_tajweed) if a.text_tajweed else views.plain_html(a.text_uthmani),
        "words": a.words,
        "parts": a.parts,
        "translation": tr,
        "translit": a.transliteration if user.show_transliteration else None,
        "audio": EVERYAYAH_URL.format(reciter=user.reciter, surah=a.surah_id, ayah=a.ayah_number),
        "learned": (a.id in learned) if learned is not None else None,
    }


def settings_json(u: User) -> dict[str, Any]:
    return {
        "first_name": u.first_name,
        "onboarded": u.onboarded,
        "daily_new_ayahs": u.daily_new_ayahs,
        "reciter": u.reciter,
        "reciters": [{"id": k, "name": v} for k, v in RECITERS.items()],
        "reminder_time": u.reminder_time.strftime("%H:%M"),
        "timezone": u.timezone,
        "start_surah": u.start_surah,
        "direction": u.direction,
        "translation": u.translation if u.show_translation else "none",
        "show_transliteration": u.show_transliteration,
        "repeat_count": u.repeat_count,
        "review_limit": u.review_limit,
        "sabqi_days": u.sabqi_days,
        "manzil_pages": u.manzil_pages,
        "word_timings": timings.supported(u.reciter),
        "is_admin": bool(get_settings().admin_tg_id and u.tg_id == get_settings().admin_tg_id),
        "tg_id": u.tg_id,
    }


# ── Foydalanuvchi va sozlamalar ──


@app.get("/api/me")
async def me(user: Me) -> dict[str, Any]:
    return settings_json(user)


class SettingsIn(BaseModel):
    daily_new_ayahs: int | None = Field(None, ge=1, le=50)
    reciter: str | None = None
    reminder_time: str | None = None
    timezone: str | None = None
    start_surah: int | None = Field(None, ge=1, le=114)
    direction: Literal["forward", "backward"] | None = None
    translation: Literal["latn", "cyrl", "none"] | None = None
    show_transliteration: bool | None = None
    repeat_count: int | None = Field(None, ge=1, le=20)
    review_limit: int | None = Field(None, ge=5, le=300)
    sabqi_days: int | None = Field(None, ge=0, le=30)
    manzil_pages: int | None = Field(None, ge=0, le=40)
    onboarded: bool | None = None


@app.post("/api/settings")
async def save_settings(body: SettingsIn, user: Me) -> dict[str, Any]:
    if body.reciter is not None:
        if body.reciter not in RECITERS:
            raise HTTPException(400, "bad reciter")
        user.reciter = body.reciter
    if body.reminder_time is not None:
        tm = parse_time(body.reminder_time)
        if tm is None:
            raise HTTPException(400, "bad time")
        user.reminder_time, user.last_reminder_date = tm, None
    if body.timezone is not None:
        user.timezone = parse_tz(body.timezone) or user.timezone
    if body.translation is not None:
        user.translation = body.translation
        user.show_translation = body.translation != "none"
    restart = body.start_surah is not None or body.direction is not None
    fields = ("daily_new_ayahs", "start_surah", "direction", "show_transliteration", "repeat_count", "review_limit",
              "sabqi_days", "manzil_pages")  # fmt: skip
    for f in fields:
        v = getattr(body, f)
        if v is not None:
            setattr(user, f, v)
    if restart:
        user.current_ayah_id = quran().sequence(user.direction, user.start_surah)[0]
    if body.onboarded:
        user.onboarded = True
        user.current_ayah_id = user.current_ayah_id or quran().sequence(user.direction, user.start_surah)[0]
    return settings_json(user)


# ── Qur'on ──


@app.get("/api/surahs")
async def surahs(session: Session, user: Me) -> list[dict[str, Any]]:
    q = quran()
    learned = await repo.learned_per_surah(session, user.id)
    first_pages: dict[int, int] = state.get("first_pages", {})
    return [
        {
            "id": s,
            "name": q.surah_names.get(s),
            "count": q.surah_counts.get(s, 0),
            "learned": learned.get(s, 0),
            "page": first_pages.get(s, 1),
            "full_audio": surah_audio.url(user.reciter, s) if user.reciter in surah_audio.MP3QURAN else None,
        }
        for s in range(1, 115)
    ]


@app.get("/api/page/{n}")
async def page(n: int, session: Session, user: Me) -> dict[str, Any]:
    if not 1 <= n <= 604:
        raise HTTPException(404, "no page")
    ayahs = await repo.page_ayahs(session, n)
    learned = await repo.learned_ids(session, user.id)
    return {"page": n, "juz": ayahs[0].juz if ayahs else None, "ayahs": [ayah_json(a, user, learned) for a in ayahs]}


@app.get("/api/ayah/{aid}")
async def ayah(aid: int, session: Session, user: Me) -> dict[str, Any]:
    a = await session.get(Ayah, aid)
    if a is None:
        raise HTTPException(404, "no ayah")
    return ayah_json(a, user, await repo.learned_ids(session, user.id))


# ── Bugungi dars ──


@app.get("/api/today")
async def today(session: Session, user: Me, extra: int = 0) -> dict[str, Any]:
    day = repo.local_today(user)
    lg = await repo.day_log(session, user.id, day)
    done_new, done_rev = (lg.new_count, lg.review_count) if lg else (0, 0)
    plan = day_plan(user.daily_new_ayahs + max(0, extra), done_new, await repo.count_due(session, user.id, day),
                    user.review_limit, done_rev)  # fmt: skip
    due = await repo.due_ayah_ids(session, user.id, day, plan.reviews)
    new = await repo.next_new_ayah_ids(session, quran(), user, plan.new)
    ayahs = await repo.get_ayahs(session, due + new)
    return {
        "date": day.isoformat(),
        "done_new": done_new,
        "done_reviews": done_rev,
        "daily_new": user.daily_new_ayahs,
        "reviews": [{**ayah_json(ayahs[a], user), "hint": views.hint(ayahs[a].words)} for a in due if a in ayahs],
        "new": [ayah_json(ayahs[a], user) for a in new if a in ayahs],
        "repeat_count": user.repeat_count,
    }


class AyahIn(BaseModel):
    ayah_id: int


@app.post("/api/learned")
async def learned(body: AyahIn, session: Session, user: Me) -> dict[str, Any]:
    if await session.get(Ayah, body.ayah_id) is None:
        raise HTTPException(404, "no ayah")
    day = repo.local_today(user)
    added = await repo.mark_learned(session, quran(), user, body.ayah_id, day)
    return {"added": added, "due_date": (day + dt.timedelta(days=srs.LADDER[0])).isoformat(),
            "achievements": await features.achievements_json(session, user)}  # fmt: skip


class GradeIn(BaseModel):
    ayah_id: int
    result: Literal["good", "hard", "fail"]


@app.post("/api/grade")
async def grade(body: GradeIn, session: Session, user: Me) -> dict[str, Any]:
    row = await repo.grade(session, user, body.ayah_id, body.result, repo.local_today(user))
    if row is None:
        raise HTTPException(404, "not learned")
    return {"interval_days": row.interval_days, "due_date": row.due_date.isoformat(), "status": row.status,
            "achievements": await features.achievements_json(session, user)}  # fmt: skip


# ── Ovozli tekshiruv ──


@app.post("/api/recite")
async def recite(
    session: Session,
    user: Me,
    audio: Annotated[UploadFile, File()],
    ayah_id: Annotated[int, Form()],
    word_start: Annotated[int | None, Form()] = None,
    word_end: Annotated[int | None, Form()] = None,
    part_index: Annotated[int | None, Form()] = None,
    review: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    a = await session.get(Ayah, ayah_id)
    if a is None:
        raise HTTPException(404, "no ayah")
    data = await audio.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(400, "audio_too_long")
    if user.id in _busy:
        raise HTTPException(429, "busy")
    _busy.add(user.id)
    try:
        seg = rc.Segment(ayah_id, word_start=word_start, word_end=word_end, part_index=part_index)
        try:
            result = await tc.analyze(data, seg, filename=audio.filename or "rec.webm")
        except tc.TajweedRejected as e:
            raise HTTPException(400, e.code) from e
        except tc.TajweedUnavailable as e:
            raise HTTPException(503, "unavailable") from e
    finally:
        _busy.discard(user.id)
        del data
    day = repo.local_today(user)
    await repo.save_attempt(session, user, result, part_index, day)
    words = rc.merge_results([result])
    summary = rc.summarize(words)
    graded = None
    whole = word_start is None and word_end is None
    if review and whole and await repo.is_due(session, user.id, ayah_id, day):
        row = await repo.grade(session, user, ayah_id, summary.srs_result, day)
        if row is not None:
            graded = {"result": summary.srs_result, "interval_days": row.interval_days,
                      "due_date": row.due_date.isoformat()}  # fmt: skip
    return {
        "score": summary.score,
        "warnings": summary.warnings,
        "errors": summary.errors,
        "missing": summary.missing,
        "words": [
            {
                "index": w["index"],
                "text": a.words[w["index"]] if 0 <= w["index"] < len(a.words) else w.get("text", ""),
                "status": w.get("status", "ok"),
                "remarks": [remark_text(r) for r in (w.get("remarks") or [])],
            }
            for w in words
        ],
        "rules": [
            {"rule": r, "name": RULE_NAMES.get(r, r), "explain": explain(r)}
            for r in rc.top_rules(summary.rule_errors, 4)
        ],  # fmt: skip
        "graded": graded,
        "achievements": await features.achievements_json(session, user),
        "can_share": bool(await repo.teachers_of(session, user.id)),
    }


@app.post("/api/recite_long")
async def recite_long(
    session: Session,
    user: Me,
    audio: Annotated[UploadFile, File()],
    ayah_id: Annotated[int, Form()],
    to_number: Annotated[int, Form()] = 0,
    whole: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    """Bir necha oyat (ayah_id dan shu suradagi to_number-oyatgacha; 0 — sura oxirigacha) yoki butun sura (whole) —
    bitta yozuv, 15 daqiqagacha. Natija oyatma-oyat."""
    a = await session.get(Ayah, ayah_id)
    if a is None:
        raise HTTPException(404, "no ayah")
    count = quran().surah_counts.get(a.surah_id, a.ayah_number)
    first_n = 1 if whole else a.ayah_number
    last_n = count if whole or to_number <= 0 else min(max(to_number, first_n), count)
    first_id = ayah_id - (a.ayah_number - first_n)
    last_id = first_id + (last_n - first_n)
    data = await audio.read(MAX_LONG_AUDIO + 1)
    if len(data) > MAX_LONG_AUDIO:
        raise HTTPException(400, "audio_too_long")
    if user.id in _busy:
        raise HTTPException(429, "busy")
    _busy.add(user.id)
    try:
        try:
            result = await tc.analyze_long(data, first_id, last_id, filename=audio.filename or "rec.webm")
        except tc.TajweedRejected as e:
            raise HTTPException(400, e.code) from e
        except tc.TajweedUnavailable as e:
            raise HTTPException(503, "unavailable") from e
    finally:
        _busy.discard(user.id)
        del data
    day = repo.local_today(user)
    await repo.save_attempt(session, user, result, None, day)
    words = rc.merge_results([result])
    summary = rc.summarize(words)
    ayahs = await repo.get_ayahs(session, list(range(first_id, last_id + 1)))
    by: dict[int, list[dict[str, Any]]] = {}
    for w in words:
        by.setdefault(int(w["ayah_id"]), []).append(w)
    out = []
    for aid in range(first_id, last_id + 1):
        ay = ayahs.get(aid)
        if ay is None:
            continue
        ws = by.get(aid, [])
        out.append({
            "id": aid, "surah": ay.surah_id, "number": ay.ayah_number, "score": rc.summarize(ws).score if ws else 0,
            "words": [{"index": w["index"],
                       "text": ay.words[w["index"]] if 0 <= w["index"] < len(ay.words) else w.get("text", ""),
                       "status": w.get("status", "ok"),
                       "remarks": [remark_text(r) for r in (w.get("remarks") or [])]} for w in ws],
        })  # fmt: skip
    return {
        "score": summary.score,
        "warnings": summary.warnings,
        "errors": summary.errors,
        "missing": summary.missing,
        "duration_sec": result.get("duration_sec", 0),
        "surah_name": quran().surah_names.get(a.surah_id, str(a.surah_id)),
        "ayahs": out,
        "rules": [
            {"rule": r, "name": RULE_NAMES.get(r, r), "explain": explain(r)}
            for r in rc.top_rules(summary.rule_errors, 4)
        ],  # fmt: skip
        "achievements": await features.achievements_json(session, user),
    }


# ── Progress ──


@app.get("/api/progress")
async def progress(session: Session, user: Me) -> dict[str, Any]:
    day = repo.local_today(user)
    p = await repo.progress(session, user.id, day)
    days = await repo.active_days(session, user.id)
    cur, best = streaks(days, day)
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    q = quran()
    return {
        "learned": p.learned,
        "total": q.index.total,
        "streak": cur,
        "best_streak": best,
        "due_today": p.due_today,
        "overdue": p.overdue,
        "mastered": p.mastered,
        "per_juz": [{"juz": j, "done": p.per_juz.get(j, 0), "total": q.juz_totals.get(j, 0)} for j in range(1, 31)],
        "per_surah": [
            {"id": s, "name": q.surah_names.get(s), "done": p.per_surah.get(s, 0), "total": q.surah_counts.get(s, 0)}
            for s in range(1, 115)
        ],  # fmt: skip
        "activity": views.activity_series(days, day),
        "errors": [
            {"rule": r, "name": RULE_NAMES.get(r, r), "count": n, "explain": explain(r)}
            for r, n in top_errors(await repo.rule_errors_since(session, user.id, since), 5)
        ],  # fmt: skip
    }


@app.get("/api/practice/{rule}")
async def practice(rule: str, session: Session, user: Me) -> list[dict[str, Any]]:
    ids = await repo.practice_ayahs(session, user.id, rule, 5)
    ayahs = await repo.get_ayahs(session, ids)
    return [ayah_json(ayahs[a], user) for a in ids if a in ayahs]


# ── Guruhlar ──


async def _label(session: AsyncSession, first: int, last: int) -> str:
    from bot.services.formatting import ayah_range

    return ayah_range(quran().surah_names, await repo.ayah_keys(session, [first, last] if last != first else [first]))


@app.get("/api/groups")
async def groups(session: Session, user: Me) -> dict[str, Any]:
    day = repo.local_today(user)
    teaching, studying = [], []
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    me_bot = state.get("bot_username")
    for g, role in await repo.user_groups(session, user.id):
        if role != "teacher":
            studying.append({"id": g.id, "name": g.name})
            continue
        students = await repo.group_members(session, g.id, "student")
        tasks = await repo.group_tasks(session, g.id)
        st_rows = []
        for s in students:
            sd = await repo.active_days(session, s.id)
            st_rows.append({
                "name": s.first_name or (f"@{s.username}" if s.username else f"#{s.id}"),
                "streak": streaks(sd, day)[0],
                "learned": await repo.learned_count(session, s.id),
                "activity": views.activity_series(sd, day, 7),
                "errors": [{"name": RULE_NAMES.get(r, r), "count": n}
                           for r, n in top_errors(await repo.rule_errors_since(session, s.id, since), 2)],
            })  # fmt: skip
        task_rows = []
        for tk in tasks:
            per = []
            exam_scores = await repo.exam_results_for_task(session, tk.id) if tk.kind == "exam" else {}
            for s in students:
                if tk.kind == "exam":
                    sc = exam_scores.get(s.id)
                    per.append({"name": s.first_name or f"#{s.id}", "done": sc or 0, "total": 100,
                                "exam": sc})  # fmt: skip
                    continue
                done, total = views.task_completion(range(tk.ayah_from, tk.ayah_to + 1),
                                                    await repo.task_done_ayahs(session, s.id, tk))  # fmt: skip
                per.append({"name": s.first_name or f"#{s.id}", "done": done, "total": total})
            task_rows.append({"id": tk.id, "kind": tk.kind, "range": await _label(session, tk.ayah_from, tk.ayah_to),
                              "due": tk.due_date.isoformat(), "note": tk.note, "students": per})  # fmt: skip
        teaching.append({
            "id": g.id, "name": g.name, "students": st_rows, "tasks": task_rows,
            "invite": f"https://t.me/{me_bot}?start=g_{g.invite_code}" if me_bot else None,
        })  # fmt: skip
    my_tasks = []
    for tk, g in await repo.active_tasks(session, user.id, day):
        done, total = views.task_completion(range(tk.ayah_from, tk.ayah_to + 1),
                                            await repo.task_done_ayahs(session, user.id, tk))  # fmt: skip
        label = await _label(session, tk.ayah_from, tk.ayah_to)
        my_tasks.append({"id": tk.id, "kind": tk.kind, "group": g.name, "range": label,
                         "first": tk.ayah_from, "last": tk.ayah_to, "due": tk.due_date.isoformat(),
                         "note": tk.note, "done": done, "total": total})  # fmt: skip
    return {"teaching": teaching, "studying": studying, "tasks": my_tasks}


class GroupIn(BaseModel):
    name: str = Field(min_length=2, max_length=64)


@app.post("/api/groups")
async def create_group(body: GroupIn, session: Session, user: Me) -> dict[str, Any]:
    g = await repo.create_group(session, user, body.name.strip(), secrets.token_urlsafe(6))
    return {"id": g.id}


class TaskIn(BaseModel):
    spec: str = Field(max_length=300)  # "67:1-10 05.12 izoh"
    kind: Literal["memorize", "exam"] = "memorize"


@app.post("/api/groups/{gid}/tasks")
async def create_task(gid: int, body: TaskIn, session: Session, user: Me) -> dict[str, Any]:
    m = await repo.membership(session, gid, user.id)
    if m is None or m.role != "teacher":
        raise HTTPException(403, "not teacher")
    spec = parse_task(body.spec, repo.local_today(user))
    if spec is None:
        raise HTTPException(400, "bad task")
    first = await repo.ayah_id_of(session, spec.surah, spec.ayah_from)
    last = await repo.ayah_id_of(session, spec.surah, spec.ayah_to)
    if first is None or last is None or last - first + 1 > 30:
        raise HTTPException(400, "bad range")
    tk = await repo.add_task(session, gid, first, last, spec.due, spec.note)
    tk.kind = body.kind
    await _notify_students(session, gid, tk.id)
    return {"id": tk.id}


async def _notify_students(session: AsyncSession, gid: int, task_id: int) -> None:
    """Vazifa haqida shogirdlarga bot orqali xabar (bot ishlamasa — jim)."""
    from html import escape

    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    from bot.db.models import GroupTask
    from bot.i18n import t
    from bot.keyboards import inline as ikb

    tk = await session.get(GroupTask, task_id)
    g = await session.get(Group, gid)
    if tk is None or g is None:
        return
    label = await _label(session, tk.ayah_from, tk.ayah_to)
    note = f"\n<i>{escape(tk.note)}</i>" if tk.note else ""
    text = t("task.notify", group=escape(g.name), range=escape(label), due=tk.due_date.strftime("%d.%m"), note=note)
    bot = Bot(get_settings().bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        for s in await repo.group_members(session, gid, "student"):
            try:
                await bot.send_message(s.tg_id, text, reply_markup=ikb.task_card(tk.ayah_from, tk.ayah_to))
            except Exception:
                log.info("student %s unreachable", s.id)
    finally:
        await bot.session.close()


# ── Statik fayllar ──


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok" if "quran" in state else "loading"}


from webapp import features  # noqa: E402  (Session/Me yuqorida aniqlangan)

app.include_router(features.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/fonts", StaticFiles(directory=FONTS), name="fonts")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


# ── Admin ──


async def current_admin(user: Me) -> User:
    aid = get_settings().admin_tg_id
    if not aid or user.tg_id != aid:
        raise HTTPException(403, "not admin")
    return user


Admin = Annotated[User, Depends(current_admin)]


def _admin_row(r: repo.AdminUserRow, today: dt.date | None = None) -> dict[str, Any]:
    u = r.user
    return {
        "id": u.id,
        "tg_id": u.tg_id,
        "name": u.first_name or "",
        "username": u.username,
        "created": u.created_at.date().isoformat() if u.created_at else None,
        "last_active": r.last_active.isoformat() if r.last_active else None,
        "learned": r.learned,
        "recitations": r.recitations,
        "onboarded": u.onboarded,
        "is_active": u.is_active,  # botni bloklamagan
        "is_blocked": u.is_blocked,  # admin bloklagan
        "daily_new_ayahs": u.daily_new_ayahs,
        "reciter": RECITERS.get(u.reciter, u.reciter),
        "timezone": u.timezone,
        "reminder_time": u.reminder_time.strftime("%H:%M"),
    }


@app.get("/api/admin/stats")
async def admin_stats(session: Session, admin: Admin) -> dict[str, Any]:
    day = repo.local_today(admin)
    st = await repo.admin_stats(session, day)
    return {
        "users": st.users,
        "onboarded": st.onboarded,
        "active": st.active,
        "blocked": await repo.blocked_count(session),
        "today_active": st.today_active,
        "recitations_today": st.recitations_today,
        "recitations_total": st.recitations_total,
        "groups": st.groups,
        "series": await repo.admin_series(session, day),
        "services": {"tajweed": await _tajweed_ok(), "database": True},
        "broadcast": state.get("broadcast"),
    }


async def _tajweed_ok() -> bool:
    import asyncio

    try:
        return await asyncio.wait_for(tc.health(), timeout=2)
    except TimeoutError:
        return False


@app.get("/api/admin/users")
async def admin_users(
    session: Session, admin: Admin, q: str = "", sort: str = "recent", offset: int = 0, limit: int = 50
) -> dict[str, Any]:
    rows, total = await repo.admin_users(session, q, sort, max(0, offset), min(max(1, limit), 100))
    return {"total": total, "items": [_admin_row(r) for r in rows]}


@app.get("/api/admin/users/{uid}")
async def admin_user_detail(uid: int, session: Session, admin: Admin) -> dict[str, Any]:
    r = await repo.admin_user(session, uid)
    if r is None:
        raise HTTPException(404, "no user")
    day = repo.local_today(r.user)
    days = await repo.active_days(session, uid)
    groups = [{"name": g.name, "role": role} for g, role in await repo.user_groups(session, uid)]
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    return {
        **_admin_row(r),
        "streak": streaks(days, day)[0],
        "activity": views.activity_series(days, day, 28),
        "groups": groups,
        "errors": [
            {"name": RULE_NAMES.get(k, k), "count": n}
            for k, n in top_errors(await repo.rule_errors_since(session, uid, since), 3)
        ],  # fmt: skip
    }


def _guard_self(admin: User, uid: int) -> None:
    if admin.id == uid:
        raise HTTPException(400, "self")


class BlockIn(BaseModel):
    blocked: bool


@app.post("/api/admin/users/{uid}/block")
async def admin_block(uid: int, body: BlockIn, session: Session, admin: Admin) -> dict[str, Any]:
    _guard_self(admin, uid)
    u = await session.get(User, uid)
    if u is None:
        raise HTTPException(404, "no user")
    u.is_blocked = body.blocked
    log.info("admin %s %s user %s", admin.tg_id, "blocked" if body.blocked else "unblocked", uid)
    return {"is_blocked": u.is_blocked}


@app.post("/api/admin/users/{uid}/reset")
async def admin_reset(uid: int, session: Session, admin: Admin) -> dict[str, Any]:
    u = await session.get(User, uid)
    if u is None:
        raise HTTPException(404, "no user")
    await repo.reset_progress(session, u)
    u.current_ayah_id = quran().sequence(u.direction, u.start_surah)[0]
    log.info("admin %s reset progress of user %s", admin.tg_id, uid)
    return {"ok": True}


@app.delete("/api/admin/users/{uid}")
async def admin_delete(uid: int, session: Session, admin: Admin) -> dict[str, Any]:
    _guard_self(admin, uid)
    u = await session.get(User, uid)
    if u is None:
        raise HTTPException(404, "no user")
    await repo.delete_user(session, u)
    log.info("admin %s deleted user %s", admin.tg_id, uid)
    return {"ok": True}


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=3500)


def _bot() -> Any:
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    return Bot(get_settings().bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def _admin_text(text: str) -> str:
    from html import escape

    return f"📢 <b>Hifz</b>\n\n{escape(text)}"


@app.post("/api/admin/users/{uid}/message")
async def admin_message(uid: int, body: MessageIn, session: Session, admin: Admin) -> dict[str, Any]:
    u = await session.get(User, uid)
    if u is None:
        raise HTTPException(404, "no user")
    bot = _bot()
    try:
        await bot.send_message(u.tg_id, _admin_text(body.text))
    except Exception as e:
        raise HTTPException(502, "send_failed") from e
    finally:
        await bot.session.close()
    log.info("admin %s messaged user %s", admin.tg_id, uid)
    return {"ok": True}


@app.post("/api/admin/broadcast")
async def admin_broadcast(body: MessageIn, session: Session, admin: Admin) -> dict[str, Any]:
    import asyncio

    cur = state.get("broadcast")
    if cur and cur.get("running"):
        raise HTTPException(409, "running")
    targets = await repo.broadcast_targets(session)
    state["broadcast"] = {"running": True, "total": len(targets), "sent": 0, "failed": 0}
    log.info("admin %s broadcast to %d users", admin.tg_id, len(targets))

    async def run() -> None:
        from aiogram.exceptions import TelegramRetryAfter

        bot = _bot()
        st = state["broadcast"]
        delay = 1 / max(1.0, get_settings().broadcast_rate)
        try:
            for tg_id in targets:
                try:
                    await bot.send_message(tg_id, _admin_text(body.text))
                    st["sent"] += 1
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                    st["failed"] += 1
                except Exception:
                    st["failed"] += 1
                await asyncio.sleep(delay)
        finally:
            st["running"] = False
            await bot.session.close()

    state["broadcast_task"] = asyncio.create_task(run())
    return state["broadcast"]
