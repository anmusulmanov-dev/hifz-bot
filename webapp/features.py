"""Mini App: sabqi/manzil, imtihon, o'xshash oyatlar, yutuqlar, ustozga yuborilgan o'qishlar, so'z vaqtlari."""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections import OrderedDict
from html import escape
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from bot.db import repo
from bot.db.models import Ayah, GroupTask, Submission, User
from bot.services import hifz, timings
from bot.services.similar import diff_words

log = logging.getLogger("webapp.features")
router = APIRouter()
MAX_AUDIO = 2 * 1024 * 1024
_timing_cache: OrderedDict[tuple[str, int], dict] = OrderedDict()


def _app():  # type: ignore[no-untyped-def]
    from webapp import app as appmod  # aylana importdan qochish

    return appmod


def deps():  # type: ignore[no-untyped-def]
    a = _app()
    return a.Session, a.Me


Session, Me = deps()


def ayah_json(a: Ayah, user: User, learned: set[int] | None = None) -> dict[str, Any]:
    return _app().ayah_json(a, user, learned)


def quran() -> repo.QuranCache:
    return _app().quran()


async def achievements_json(session: Any, user: User) -> list[dict[str, str]]:
    codes = await repo.check_achievements(session, quran(), user)
    return [_ach(c) for c in codes]


def _ach(code: str) -> dict[str, str]:
    a = hifz.describe(code, quran().surah_names)
    return {"code": a.code, "icon": a.icon, "title": a.title}


async def notify(tg_id: int, text: str) -> None:
    bot = _app()._bot()
    try:
        await bot.send_message(tg_id, text)
    except Exception:
        log.info("cannot notify %s", tg_id)
    finally:
        await bot.session.close()


# ── So'z vaqtlari ──


@router.get("/api/timings/{surah}")
async def get_timings(surah: int, user: Me) -> dict[str, Any]:
    if not 1 <= surah <= 114 or not timings.supported(user.reciter):
        return {"supported": False, "ayahs": {}}
    key = (user.reciter, surah)
    if key not in _timing_cache:
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                _timing_cache[key] = await timings.fetch(c, user.reciter, surah)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("timings %s: %s", key, e)
            return {"supported": False, "ayahs": {}}
        while len(_timing_cache) > 400:
            _timing_cache.popitem(last=False)
    return {"supported": True, "ayahs": _timing_cache[key]}


# ── Sabqi va manzil ──


async def _revision(session: Any, user: User) -> dict[str, Any]:
    day = repo.local_today(user)
    lg = await repo.day_log(session, user.id, day)
    sabqi = hifz.sabqi_ids(await repo.learned_dates(session, user), day, user.sabqi_days)
    pages = hifz.manzil_pages(await repo.learned_per_page(session, user.id), await repo.page_totals(session))
    today_pages, _, _ = hifz.manzil_today(pages, user.manzil_page, user.manzil_pages)
    return {
        "sabqi_days": user.sabqi_days,
        "sabqi": sabqi,
        "sabqi_done": bool(lg and lg.sabqi_done),
        "manzil_pages": user.manzil_pages,
        "manzil_total": len(pages),
        "manzil_today": today_pages,
        "manzil_done": bool(lg and lg.manzil_done),
        "manzil_cycles": user.manzil_cycles,
    }


@router.get("/api/revision")
async def revision(session: Session, user: Me) -> dict[str, Any]:
    r = await _revision(session, user)
    ayahs = await repo.get_ayahs(session, r["sabqi"][:60])
    r["sabqi_ayahs"] = [ayah_json(ayahs[a], user) for a in r["sabqi"][:60] if a in ayahs]
    return r


class RevisionIn(BaseModel):
    kind: Literal["sabqi", "manzil"]


@router.post("/api/revision")
async def revision_done(body: RevisionIn, session: Session, user: Me) -> dict[str, Any]:
    day = repo.local_today(user)
    if body.kind == "sabqi":
        await repo.mark_revision(session, user.id, day, sabqi=True)
    else:
        pages = hifz.manzil_pages(await repo.learned_per_page(session, user.id), await repo.page_totals(session))
        today_pages, cursor, wrapped = hifz.manzil_today(pages, user.manzil_page, user.manzil_pages)
        if not today_pages:
            raise HTTPException(400, "no manzil")
        user.manzil_page = cursor
        if wrapped:
            user.manzil_cycles += 1
        await repo.mark_revision(session, user.id, day, pages=len(today_pages))
    return {"ok": True, "achievements": await achievements_json(session, user)}


# ── O'xshash oyatlar ──


@router.get("/api/similar/{aid}")
async def similar(aid: int, session: Session, user: Me) -> dict[str, Any]:
    a = await session.get(Ayah, aid)
    if a is None:
        raise HTTPException(404, "no ayah")
    out = []
    for other, sc in await repo.similar_for(session, aid):
        da, db = diff_words(a.words, other.words)
        out.append({"ayah": ayah_json(other, user), "score": sc, "diff_self": da, "diff_other": db})
    return {"ayah": ayah_json(a, user), "similar": out}


@router.post("/api/similar_counts")
async def similar_counts(body: dict, session: Session, user: Me) -> dict[str, int]:
    ids = [int(x) for x in (body.get("ids") or [])][:400]
    return {str(k): v for k, v in (await repo.similar_counts(session, ids)).items()}


# ── Imtihon ──


async def _scope_pool(session: Any, user: User, scope: str) -> tuple[list[int], int | None]:
    learned = await repo.learned_ids(session, user.id)
    q = quran()
    kind, _, val = scope.partition(":")
    task_id = None
    if kind == "task" and val.isdigit():
        tk = await session.get(GroupTask, int(val))
        if tk is None or await repo.membership(session, tk.group_id, user.id) is None:
            raise HTTPException(404, "no task")
        task_id = tk.id
        return list(range(tk.ayah_from, tk.ayah_to + 1)), task_id
    ids = q.index.ids or list(range(1, q.index.total + 1))
    if kind == "surah" and val.isdigit():
        pool = [a for a, s in zip(ids, q.index.surah, strict=True) if s == int(val) and a in learned]
    elif kind == "juz" and val.isdigit():
        pool = [a for a, j in zip(ids, q.index.juz, strict=True) if j == int(val) and a in learned]
    else:
        pool = sorted(learned)
    return pool, task_id


@router.get("/api/exam")
async def exam(session: Session, user: Me, scope: str = "learned", n: int = 5) -> dict[str, Any]:
    pool, task_id = await _scope_pool(session, user, scope)
    qs = hifz.exam_questions(pool, max(1, min(n, 20)))
    prev_ids = [a - 1 for a in qs if a > 1]
    ayahs = await repo.get_ayahs(session, qs + prev_ids)
    out = []
    for aid in qs:
        a = ayahs.get(aid)
        if a is None:
            continue
        prev = ayahs.get(aid - 1)
        cue = None
        if prev is not None and prev.surah_id == a.surah_id:
            cue = " ".join(prev.words[-4:])
        out.append({**ayah_json(a, user), "cue": cue, "hint": " ".join(a.words[:1])})
    return {"scope": scope, "task_id": task_id, "questions": out, "pool": len(pool)}


class ExamIn(BaseModel):
    scope: str = Field(max_length=32)
    task_id: int | None = None
    details: list[dict[str, int]] = Field(max_length=20)


@router.post("/api/exam")
async def exam_save(body: ExamIn, session: Session, user: Me) -> dict[str, Any]:
    details = [{"ayah_id": int(d.get("ayah_id", 0)), "score": max(0, min(100, int(d.get("score", 0))))}
               for d in body.details]  # fmt: skip
    if not details:
        raise HTTPException(400, "empty")
    avg = await repo.save_exam(session, user, body.scope, details, body.task_id)
    if body.task_id:
        tk = await session.get(GroupTask, body.task_id)
        if tk is not None:
            for t in await repo.group_members(session, tk.group_id, "teacher"):
                name = escape(user.first_name or f"#{user.id}")
                await notify(t.tg_id, f"🎓 {name} imtihon topshirdi: <b>{avg}/100</b> ({len(details)} savol)")
    return {"score": avg, "achievements": await achievements_json(session, user)}


# ── Yutuqlar ──


@router.get("/api/achievements")
async def achievements(session: Session, user: Me) -> dict[str, Any]:
    new = await achievements_json(session, user)
    have = await repo.achievement_codes(session, user.id)
    earned = [{**_ach(c), "at": t.date().isoformat()} for c, t in sorted(have.items(), key=lambda x: x[1])]
    locked = [{"code": a.code, "icon": a.icon, "title": a.title} for a in hifz.STATIC if a.code not in have]
    exams = [{"scope": e.scope, "score": e.score, "questions": e.questions, "date": e.created_at.date().isoformat()}
             for e in await repo.recent_exams(session, user.id)]  # fmt: skip
    return {"new": new, "earned": earned, "locked": locked, "exams": exams, "manzil_cycles": user.manzil_cycles}


# ── Ustozga yuborish ──


@router.post("/api/submissions")
async def submit(
    session: Session,
    user: Me,
    audio: Annotated[UploadFile, File()],
    ayah_id: Annotated[int, Form()],
    score: Annotated[int, Form()],
    summary: Annotated[str, Form()] = "{}",
) -> dict[str, Any]:
    teachers = await repo.teachers_of(session, user.id)
    if not teachers:
        raise HTTPException(400, "no teacher")
    data = await audio.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(400, "too large")
    try:
        summ = json.loads(summary)
    except ValueError:
        summ = {}
    a = await session.get(Ayah, ayah_id)
    if a is None:
        raise HTTPException(404, "no ayah")
    sid = await repo.add_submission(session, user, ayah_id, None, max(0, min(100, score)), summ, data,
                                    audio.content_type or "audio/webm")  # fmt: skip
    title = f"{quran().surah_names.get(a.surah_id, a.surah_id)}, {a.ayah_number}"
    for t in teachers:
        await notify(t.tg_id, f"🎙 {escape(user.first_name or '')}: {escape(title)} · {score}/100 — "
                              f"Mini App → Guruh → «Yuborilgan oʻqishlar»")  # fmt: skip
    return {"id": sid, "teachers": len(teachers)}


def _sub_json(s: Submission, student: User | None = None) -> dict[str, Any]:
    return {
        "id": s.id,
        "student": (student.first_name or f"#{student.id}") if student else None,
        "ayah_id": s.ayah_id,
        "title": "",
        "score": s.score,
        "summary": s.summary,
        "has_audio": bool(s.audio or s.tg_file_ids),
        "date": s.created_at.isoformat() if s.created_at else None,
        "grade": s.grade,
        "comment": s.comment,
    }


async def _titles(session: Any, subs: list[Submission]) -> dict[int, str]:
    ayahs = await repo.get_ayahs(session, list({s.ayah_id for s in subs}))
    names = quran().surah_names
    return {aid: f"{names.get(a.surah_id, a.surah_id)}, {a.ayah_number}" for aid, a in ayahs.items()}


@router.get("/api/submissions")
async def submissions(session: Session, user: Me) -> dict[str, Any]:
    teach = await repo.submissions_for_teacher(session, user.id)
    mine = await repo.submissions_of_student(session, user.id)
    titles = await _titles(session, [s for s, _ in teach] + mine)
    return {
        "incoming": [{**_sub_json(s, st), "title": titles.get(s.ayah_id, "")} for s, st in teach],
        "mine": [{**_sub_json(s), "title": titles.get(s.ayah_id, "")} for s in mine],
    }


async def _can_see(session: Any, user: User, sub: Submission) -> bool:
    return sub.student_id == user.id or sub.student_id in await repo.teacher_student_ids(session, user.id)


@router.get("/api/submissions/{sid}/audio")
async def submission_audio(sid: int, session: Session, user: Me) -> Response:
    sub = await session.get(Submission, sid)
    if sub is None or not await _can_see(session, user, sub):
        raise HTTPException(404, "no submission")
    if sub.audio:
        return Response(sub.audio, media_type=sub.mime or "audio/webm", headers={"Cache-Control": "private"})
    if sub.tg_file_ids:
        import io

        bot = _app()._bot()
        try:
            buf = io.BytesIO()
            await bot.download(sub.tg_file_ids[0], destination=buf)
            return Response(buf.getvalue(), media_type="audio/ogg", headers={"Cache-Control": "private"})
        except Exception as e:
            raise HTTPException(410, "expired") from e
        finally:
            await bot.session.close()
    raise HTTPException(410, "expired")


class ReviewIn(BaseModel):
    grade: Literal["good", "hard", "fail"]
    comment: str = Field(default="", max_length=500)


@router.post("/api/submissions/{sid}/review")
async def review_submission(sid: int, body: ReviewIn, session: Session, user: Me) -> dict[str, Any]:
    sub = await session.get(Submission, sid)
    if sub is None or sub.student_id not in await repo.teacher_student_ids(session, user.id):
        raise HTTPException(404, "no submission")
    sub.grade, sub.comment = body.grade, body.comment.strip() or None
    sub.reviewed_at, sub.reviewer_id = dt.datetime.now(dt.UTC), user.id
    student = await session.get(User, sub.student_id)
    titles = await _titles(session, [sub])
    icon = {"good": "✅ Yaxshi", "hard": "🤏 Yana mashq qiling", "fail": "❌ Qayta yodlang"}[body.grade]
    if student is not None:
        text = f"👨‍🏫 Ustoz bahosi: <b>{escape(titles.get(sub.ayah_id, ''))}</b> — {icon}"
        if sub.comment:
            text += f"\n<i>{escape(sub.comment)}</i>"
        await notify(student.tg_id, text)
    return {"ok": True}


# ── Guruh reytingi ──


@router.get("/api/leaderboard/{gid}")
async def leaderboard(gid: int, session: Session, user: Me) -> dict[str, Any]:
    if await repo.membership(session, gid, user.id) is None:
        raise HTTPException(403, "not member")
    rows = await repo.group_week_rows(session, gid, repo.local_today(user))
    return {"points": hifz.POINTS, "rows": hifz.leaderboard(rows)}


# ── Manzilga o'tish: "2:255", "Baqara 255", "50-sahifa", "30-pora" ──


@router.get("/api/goto")
async def goto(q: str, session: Session, user: Me) -> dict[str, Any]:
    from sqlalchemy import func, select

    from bot.services.navigate import parse_goto

    r = parse_goto(q)
    if r is None:
        raise HTTPException(400, "not_understood")
    kind, a, b = r
    if kind == "page":
        return {"page": a, "ayah_id": None}
    if kind == "juz":
        page = await session.scalar(select(func.min(Ayah.page)).where(Ayah.juz == a))
        return {"page": page, "ayah_id": None}
    aid = await repo.ayah_id_of(session, a, b)
    if aid is None:
        raise HTTPException(404, "no_ayah")
    ayah = await session.get(Ayah, aid)
    return {"page": ayah.page if ayah else None, "ayah_id": aid}


# ── Ovoz bilan qidirish va jonli kuzatish ──


async def _audio(audio: UploadFile, limit: int = MAX_AUDIO) -> bytes:
    data = await audio.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(400, "audio_too_long")
    return data


@router.post("/api/voice/search")
async def voice_search(session: Session, user: Me, audio: Annotated[UploadFile, File()]) -> dict[str, Any]:
    from bot.services import tajweed_client as tc

    data = await _audio(audio)
    try:
        res = await tc.search(data, 5, audio.filename or "rec.webm")
    except tc.TajweedRejected as e:
        raise HTTPException(400, e.code) from e
    except tc.TajweedUnavailable as e:
        raise HTTPException(503, "unavailable") from e
    ids = [m["ayah_id"] for m in res["matches"]]
    ayahs = await repo.get_ayahs(session, ids)
    names = quran().surah_names
    out = [{"ayah_id": m["ayah_id"], "score": m["score"], "page": ayahs[m["ayah_id"]].page,
            "title": f"{names.get(ayahs[m['ayah_id']].surah_id)}, {ayahs[m['ayah_id']].ayah_number}"}
           for m in res["matches"] if m["ayah_id"] in ayahs]  # fmt: skip
    return {"matches": out, "confident": tc.confident(res["matches"]), "duration_sec": res["duration_sec"]}


@router.post("/api/voice/follow")
async def voice_follow(
    session: Session,
    user: Me,
    audio: Annotated[UploadFile, File()],
    ayah_from: Annotated[int, Form()],
    n: Annotated[int, Form()] = 4,
) -> dict[str, Any]:
    """Jonli kuzatish: ayah_from'dan boshlab o'qilgan ovoz → har so'z holati va qayergacha yetilgani."""
    from bot.services import recite as rc
    from bot.services import tajweed_client as tc

    first = await session.get(Ayah, ayah_from)
    if first is None:
        raise HTTPException(404, "no ayah")
    last = min(ayah_from + max(1, min(n, 10)) - 1, ayah_from + quran().surah_counts.get(first.surah_id, 1)
               - first.ayah_number)  # fmt: skip
    data = await _audio(audio)
    try:
        res = await tc.analyze(data, rc.Segment(ayah_from, ayah_to=last if last > ayah_from else None),
                               filename=audio.filename or "rec.webm")  # fmt: skip
    except tc.TajweedRejected as e:
        raise HTTPException(400, e.code) from e
    except tc.TajweedUnavailable as e:
        raise HTTPException(503, "unavailable") from e
    words = rc.merge_results([res])
    k = rc.frontier(words)
    reached = {"ayah_id": words[k]["ayah_id"], "index": words[k]["index"]} if k is not None else None
    return {
        "from": ayah_from,
        "to": last,
        "reached": reached,
        "words": [{"ayah_id": w["ayah_id"], "index": w["index"], "status": w.get("status")} for w in words],
    }
