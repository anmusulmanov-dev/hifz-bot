"""DB bilan ishlash. Har funksiya tashqaridan berilgan AsyncSession'da ishlaydi; commit chaqiruvchida."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import (
    AudioCache,
    Ayah,
    DailyLog,
    Group,
    GroupMember,
    GroupTask,
    ImageCache,
    RecitationAttempt,
    Surah,
    User,
    UserAyah,
)
from bot.services import srs
from bot.services.formatting import AyahView
from bot.services.lesson import QuranIndex, new_ayah_sequence

# ── Vaqt ──


def local_now(user: User, now: dt.datetime | None = None) -> dt.datetime:
    now = now or dt.datetime.now(dt.UTC)
    return now.astimezone(ZoneInfo(user.timezone))


def local_today(user: User, now: dt.datetime | None = None) -> dt.date:
    return local_now(user, now).date()


# ── Qur'on meta (xotirada keshlanadi) ──


@dataclass
class QuranCache:
    index: QuranIndex
    surah_names: dict[int, str]
    surah_counts: dict[int, int]
    juz_totals: dict[int, int]
    _sequences: dict[tuple[str, int], list[int]] = field(default_factory=dict)

    def sequence(self, direction: str, start_surah: int) -> list[int]:
        key = (direction, start_surah)
        if key not in self._sequences:
            self._sequences[key] = new_ayah_sequence(self.index, direction, start_surah)
        return self._sequences[key]


async def load_quran(session: AsyncSession) -> QuranCache:
    rows = (await session.execute(select(Ayah.id, Ayah.surah_id, Ayah.juz).order_by(Ayah.id))).all()
    if not rows:
        raise RuntimeError("ayahs table is empty: run scripts/import_quran.py")
    surahs = (await session.execute(select(Surah.id, Surah.name_uz, Surah.ayah_count))).all()
    juz_totals: dict[int, int] = {}
    for r in rows:
        juz_totals[r.juz] = juz_totals.get(r.juz, 0) + 1
    return QuranCache(
        index=QuranIndex(surah=[r.surah_id for r in rows], juz=[r.juz for r in rows], ids=[r.id for r in rows]),
        surah_names={s.id: s.name_uz for s in surahs},
        surah_counts={s.id: s.ayah_count for s in surahs},
        juz_totals=juz_totals,
    )


# ── Foydalanuvchi ──


async def get_user(session: AsyncSession, tg_id: int) -> User | None:
    return await session.scalar(select(User).where(User.tg_id == tg_id))


async def get_or_create_user(
    session: AsyncSession, tg_id: int, first_name: str | None, username: str | None, defaults: dict | None = None
) -> User:
    user = await get_user(session, tg_id)
    if user is None:
        user = User(tg_id=tg_id, first_name=first_name, username=username, **(defaults or {}))
        session.add(user)
        await session.flush()
    else:
        user.first_name, user.username = first_name, username
        if not user.is_active:
            user.is_active = True
    return user


async def delete_user(session: AsyncSession, user: User) -> None:
    await session.delete(user)


async def reset_progress(session: AsyncSession, user: User) -> None:
    for model in (UserAyah, DailyLog, RecitationAttempt):
        await session.execute(delete(model).where(model.user_id == user.id))
    user.current_ayah_id = None


# ── Oyatlar ──


async def ayah_view(session: AsyncSession, quran: QuranCache, user: User, ayah_id: int) -> AyahView:
    a = await session.get(Ayah, ayah_id)
    if a is None:
        raise LookupError(ayah_id)
    translation = None
    if user.show_translation and user.translation != "none":
        translation = a.translation_uz_cyrl if user.translation == "cyrl" else a.translation_uz_latn
    return AyahView(
        id=a.id,
        surah_id=a.surah_id,
        surah_name=quran.surah_names.get(a.surah_id, str(a.surah_id)),
        ayah_number=a.ayah_number,
        text_uthmani=a.text_uthmani,
        words=a.words,
        juz=a.juz,
        page=a.page,
        translation=translation,
        transliteration=a.transliteration if user.show_transliteration else None,
        text_tajweed=a.text_tajweed,
        as_image=user.arabic_mode != "text",
    )


async def ayah_keys(session: AsyncSession, ids: list[int]) -> list[tuple[int, int]]:
    rows = (await session.execute(select(Ayah.id, Ayah.surah_id, Ayah.ayah_number).where(Ayah.id.in_(ids)))).all()
    by_id = {r.id: (r.surah_id, r.ayah_number) for r in rows}
    return [by_id[i] for i in ids if i in by_id]


# ── SRS ──


async def learned_ids(session: AsyncSession, user_id: int) -> set[int]:
    return set((await session.scalars(select(UserAyah.ayah_id).where(UserAyah.user_id == user_id))).all())


async def due_ayah_ids(session: AsyncSession, user_id: int, today: dt.date, limit: int) -> list[int]:
    if limit <= 0:
        return []
    q = (
        select(UserAyah.ayah_id)
        .where(UserAyah.user_id == user_id, UserAyah.due_date <= today)
        .order_by(UserAyah.due_date, UserAyah.ayah_id)
        .limit(limit)
    )
    return list((await session.scalars(q)).all())


async def count_due(session: AsyncSession, user_id: int, today: dt.date) -> int:
    q = select(func.count()).where(UserAyah.user_id == user_id, UserAyah.due_date <= today)
    return int(await session.scalar(q) or 0)


async def next_new_ayah_ids(
    session: AsyncSession, quran: QuranCache, user: User, count: int, skip: set[int] | frozenset[int] = frozenset()
) -> list[int]:
    from bot.services.lesson import next_new_ayahs

    seq = quran.sequence(user.direction, user.start_surah)
    return next_new_ayahs(seq, await learned_ids(session, user.id), count, skip)


async def _bump_log(session: AsyncSession, user_id: int, day: dt.date, column: str) -> None:
    values = {"user_id": user_id, "date": day, "new_count": 0, "review_count": 0, "recite_count": 0, column: 1}
    stmt = (
        insert(DailyLog)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[DailyLog.user_id, DailyLog.date],
            set_={column: getattr(DailyLog, column) + 1},
        )
    )
    await session.execute(stmt)


async def mark_learned(session: AsyncSession, quran: QuranCache, user: User, ayah_id: int, today: dt.date) -> bool:
    """✅ Yodladim. Allaqachon yodlangan bo'lsa False."""
    if await session.get(UserAyah, (user.id, ayah_id)) is not None:
        return False
    card = srs.new_card(today)
    session.add(
        UserAyah(
            user_id=user.id,
            ayah_id=ayah_id,
            status=card.status,
            interval_days=card.interval_days,
            ease=card.ease,
            due_date=card.due_date,
            reps=0,
            lapses=0,
        )
    )
    await _bump_log(session, user.id, today, "new_count")
    learned = await learned_ids(session, user.id) | {ayah_id}
    seq = quran.sequence(user.direction, user.start_surah)
    nxt = next((a for a in seq if a not in learned), None)
    user.current_ayah_id = nxt
    return True


async def grade(
    session: AsyncSession, user: User, ayah_id: int, result: srs.Result, today: dt.date, now: dt.datetime | None = None
) -> UserAyah | None:
    row = await session.get(UserAyah, (user.id, ayah_id))
    if row is None:
        return None
    card = srs.Card(
        interval_days=row.interval_days,
        ease=row.ease,
        reps=row.reps,
        lapses=row.lapses,
        status=row.status,
        due_date=row.due_date,
    )
    new = srs.review(card, result, today)
    row.interval_days, row.ease, row.reps, row.lapses = new.interval_days, new.ease, new.reps, new.lapses
    row.status, row.due_date, row.last_result = new.status, new.due_date, result
    row.last_reviewed_at = now or dt.datetime.now(dt.UTC)
    await _bump_log(session, user.id, today, "review_count")
    return row


async def day_log(session: AsyncSession, user_id: int, day: dt.date) -> DailyLog | None:
    return await session.get(DailyLog, (user_id, day))


async def active_days(session: AsyncSession, user_id: int) -> list[dt.date]:
    q = select(DailyLog.date).where(
        DailyLog.user_id == user_id,
        (DailyLog.new_count + DailyLog.review_count + DailyLog.recite_count) > 0,
    )
    return list((await session.scalars(q)).all())


# ── Progress ──


@dataclass(frozen=True)
class ProgressData:
    learned: int
    per_surah: dict[int, int]
    per_juz: dict[int, int]
    due_today: int
    overdue: int
    mastered: int


async def progress(session: AsyncSession, user_id: int, today: dt.date) -> ProgressData:
    rows = (
        await session.execute(
            select(Ayah.surah_id, Ayah.juz, UserAyah.due_date, UserAyah.status)
            .join(Ayah, Ayah.id == UserAyah.ayah_id)
            .where(UserAyah.user_id == user_id)
        )
    ).all()
    per_surah: dict[int, int] = {}
    per_juz: dict[int, int] = {}
    due = overdue = mastered = 0
    for r in rows:
        per_surah[r.surah_id] = per_surah.get(r.surah_id, 0) + 1
        per_juz[r.juz] = per_juz.get(r.juz, 0) + 1
        if r.due_date == today:
            due += 1
        elif r.due_date < today:
            overdue += 1
        if r.status == "mastered":
            mastered += 1
    return ProgressData(len(rows), per_surah, per_juz, due, overdue, mastered)


# ── Audio kesh ──


async def cached_file_id(session: AsyncSession, reciter: str, ayah_id: int, repeat: int) -> str | None:
    row = await session.get(AudioCache, (reciter, ayah_id, repeat))
    return row.tg_file_id if row else None


async def save_file_id(session: AsyncSession, reciter: str, ayah_id: int, repeat: int, file_id: str) -> None:
    stmt = insert(AudioCache).values(reciter=reciter, ayah_id=ayah_id, repeat=repeat, tg_file_id=file_id)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[AudioCache.reciter, AudioCache.ayah_id, AudioCache.repeat], set_={"tg_file_id": file_id}
        )
    )


# ── Eslatmalar ──


async def reminder_candidates(session: AsyncSession) -> list[User]:
    q = select(User).where(User.is_active.is_(True), User.onboarded.is_(True), User.is_blocked.is_(False))
    return list((await session.scalars(q)).all())


# ── Ovozli tekshiruv ──


async def get_ayahs(session: AsyncSession, ids: list[int]) -> dict[int, Ayah]:
    rows = (await session.scalars(select(Ayah).where(Ayah.id.in_(ids)))).all()
    return {a.id: a for a in rows}


async def ayah_id_of(session: AsyncSession, surah: int, ayah: int) -> int | None:
    return await session.scalar(select(Ayah.id).where(Ayah.surah_id == surah, Ayah.ayah_number == ayah))


async def save_attempt(session: AsyncSession, user: User, result: dict, part_index: int | None, today: dt.date) -> None:
    """Natija JSON saqlanadi; ovozning o'zi hech qachon saqlanmaydi."""
    words = result.get("words", [])
    by_ayah: dict[int, list[dict]] = {}
    for w in words:
        by_ayah.setdefault(int(w.get("ayah_id", result["ayah_id"])), []).append(w)
    for aid, ws in by_ayah.items():
        rules: dict[str, int] = {}
        for w in ws:
            for r in w.get("remarks") or []:
                rules[r["rule"]] = rules.get(r["rule"], 0) + 1
        session.add(
            RecitationAttempt(
                user_id=user.id,
                ayah_id=aid,
                part_index=part_index,
                duration_sec=float(result.get("duration_sec", 0)),
                score=_score(ws),
                words=ws,
                rule_errors=rules,
            )
        )
    await _bump_log(session, user.id, today, "recite_count")


def _score(words: list[dict]) -> int:
    w = {"ok": 1.0, "warning": 0.5}
    return round(100 * sum(w.get(x.get("status"), 0.0) for x in words) / len(words)) if words else 0


async def is_due(session: AsyncSession, user_id: int, ayah_id: int, today: dt.date) -> bool:
    row = await session.get(UserAyah, (user_id, ayah_id))
    return row is not None and row.due_date <= today


# ── 3-bosqich: statistika, guruhlar, admin ──


async def rule_errors_since(session: AsyncSession, user_id: int, since: dt.datetime) -> list[dict]:
    q = select(RecitationAttempt.rule_errors).where(
        RecitationAttempt.user_id == user_id, RecitationAttempt.created_at >= since
    )
    return list((await session.scalars(q)).all())


async def practice_ayahs(session: AsyncSession, user_id: int, rule: str, limit: int = 5) -> list[int]:
    """Shu qoida bo'yicha xato uchragan, foydalanuvchi yodlagan oyatlar (eng ko'p xatolisi birinchi)."""
    rows = (
        await session.execute(
            select(RecitationAttempt.ayah_id, RecitationAttempt.rule_errors)
            .join(
                UserAyah,
                (UserAyah.user_id == RecitationAttempt.user_id) & (UserAyah.ayah_id == RecitationAttempt.ayah_id),
            )
            .where(RecitationAttempt.user_id == user_id, RecitationAttempt.rule_errors.has_key(rule))
        )
    ).all()
    counts: dict[int, int] = {}
    for aid, rules in rows:
        counts[aid] = counts.get(aid, 0) + int((rules or {}).get(rule, 0))
    return [a for a, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:limit]]


async def logs_between(session: AsyncSession, user_id: int, start: dt.date, end: dt.date) -> list[DailyLog]:
    q = select(DailyLog).where(DailyLog.user_id == user_id, DailyLog.date >= start, DailyLog.date <= end)
    return list((await session.scalars(q)).all())


async def scores_since(session: AsyncSession, user_id: int, since: dt.datetime) -> list[int]:
    q = select(RecitationAttempt.score).where(
        RecitationAttempt.user_id == user_id, RecitationAttempt.created_at >= since
    )
    return list((await session.scalars(q)).all())


async def learned_count(session: AsyncSession, user_id: int) -> int:
    return int(await session.scalar(select(func.count()).where(UserAyah.user_id == user_id)) or 0)


# guruhlar


async def create_group(session: AsyncSession, owner: User, name: str, code: str) -> Group:
    g = Group(name=name, owner_user_id=owner.id, invite_code=code)
    session.add(g)
    await session.flush()
    session.add(GroupMember(group_id=g.id, user_id=owner.id, role="teacher"))
    await session.flush()
    return g


async def group_by_code(session: AsyncSession, code: str) -> Group | None:
    return await session.scalar(select(Group).where(Group.invite_code == code))


async def join_group(session: AsyncSession, group: Group, user: User) -> bool:
    """False — allaqachon a'zo."""
    if await session.get(GroupMember, (group.id, user.id)) is not None:
        return False
    session.add(GroupMember(group_id=group.id, user_id=user.id, role="student"))
    await session.flush()
    return True


async def membership(session: AsyncSession, group_id: int, user_id: int) -> GroupMember | None:
    return await session.get(GroupMember, (group_id, user_id))


async def user_groups(session: AsyncSession, user_id: int) -> list[tuple[Group, str]]:
    rows = (
        await session.execute(
            select(Group, GroupMember.role)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(GroupMember.user_id == user_id)
            .order_by(Group.id)
        )
    ).all()
    return [(g, role) for g, role in rows]


async def group_members(session: AsyncSession, group_id: int, role: str | None = None) -> list[User]:
    q = select(User).join(GroupMember, GroupMember.user_id == User.id).where(GroupMember.group_id == group_id)
    if role:
        q = q.where(GroupMember.role == role)
    return list((await session.scalars(q.order_by(User.id))).all())


async def teachers_of(session: AsyncSession, student_id: int) -> list[User]:
    """Shogird a'zo bo'lgan guruhlarning ustozlari."""
    sub = select(GroupMember.group_id).where(GroupMember.user_id == student_id, GroupMember.role == "student")
    q = (
        select(User)
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id.in_(sub), GroupMember.role == "teacher", User.id != student_id)
        .distinct()
    )
    return list((await session.scalars(q)).all())


async def leave_group(session: AsyncSession, group_id: int, user_id: int) -> None:
    await session.execute(delete(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id))


async def delete_group(session: AsyncSession, group_id: int) -> None:
    await session.execute(delete(Group).where(Group.id == group_id))


async def add_task(
    session: AsyncSession, group_id: int, ayah_from: int, ayah_to: int, due: dt.date, note: str | None
) -> GroupTask:
    task = GroupTask(group_id=group_id, ayah_from=ayah_from, ayah_to=ayah_to, due_date=due, note=note)
    session.add(task)
    await session.flush()
    return task


async def active_tasks(session: AsyncSession, user_id: int, today: dt.date) -> list[tuple[GroupTask, Group]]:
    q = (
        select(GroupTask, Group)
        .join(Group, Group.id == GroupTask.group_id)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.user_id == user_id, GroupMember.role == "student", GroupTask.due_date >= today)
        .order_by(GroupTask.due_date, GroupTask.id)
    )
    return [(tk, g) for tk, g in (await session.execute(q)).all()]


# admin


@dataclass(frozen=True)
class AdminStats:
    users: int
    onboarded: int
    active: int
    today_active: int
    recitations_today: int
    recitations_total: int
    groups: int


async def admin_stats(session: AsyncSession, today: dt.date) -> AdminStats:
    async def count(q) -> int:  # type: ignore[no-untyped-def]
        return int(await session.scalar(q) or 0)

    day_start = dt.datetime.combine(today, dt.time(0), tzinfo=dt.UTC) - dt.timedelta(hours=14)
    return AdminStats(
        users=await count(select(func.count()).select_from(User)),
        onboarded=await count(select(func.count()).select_from(User).where(User.onboarded.is_(True))),
        active=await count(select(func.count()).select_from(User).where(User.is_active.is_(True))),
        today_active=await count(select(func.count(func.distinct(DailyLog.user_id))).where(DailyLog.date == today)),
        recitations_today=await count(
            select(func.count()).select_from(RecitationAttempt).where(RecitationAttempt.created_at >= day_start)
        ),
        recitations_total=await count(select(func.count()).select_from(RecitationAttempt)),
        groups=await count(select(func.count()).select_from(Group)),
    )


# ── Rasm keshi ──


async def cached_images(session: AsyncSession, prefix: str) -> list[str]:
    """prefix:0, prefix:1, ... ketma-ket saqlangan file_id lar."""
    rows = (
        await session.execute(select(ImageCache.key, ImageCache.tg_file_id).where(ImageCache.key.like(f"{prefix}:%")))
    ).all()
    by_page = {}
    for key, fid in rows:
        tail = key.rsplit(":", 1)[-1]
        if tail.isdigit():
            by_page[int(tail)] = fid
    out = []
    while len(out) in by_page:
        out.append(by_page[len(out)])
    return out


async def save_image(session: AsyncSession, key: str, file_id: str) -> None:
    stmt = insert(ImageCache).values(key=key, tg_file_id=file_id)
    await session.execute(stmt.on_conflict_do_update(index_elements=[ImageCache.key], set_={"tg_file_id": file_id}))


# ── Mini App va vazifalar ──


async def page_ayahs(session: AsyncSession, page: int) -> list[Ayah]:
    return list((await session.scalars(select(Ayah).where(Ayah.page == page).order_by(Ayah.id))).all())


async def surah_first_page(session: AsyncSession, surah: int) -> int | None:
    return await session.scalar(select(func.min(Ayah.page)).where(Ayah.surah_id == surah))


async def learned_per_surah(session: AsyncSession, user_id: int) -> dict[int, int]:
    rows = (
        await session.execute(
            select(Ayah.surah_id, func.count())
            .join(UserAyah, UserAyah.ayah_id == Ayah.id)
            .where(UserAyah.user_id == user_id)
            .group_by(Ayah.surah_id)
        )
    ).all()
    return {s: n for s, n in rows}


async def group_tasks(session: AsyncSession, group_id: int, limit: int = 20) -> list[GroupTask]:
    q = select(GroupTask).where(GroupTask.group_id == group_id).order_by(GroupTask.due_date.desc(), GroupTask.id.desc())
    return list((await session.scalars(q.limit(limit))).all())


async def task_done_ayahs(session: AsyncSession, user_id: int, task: GroupTask) -> set[int]:
    """Vazifa oralig'idagi oyatlardan shogird yodlaganlari yoki vazifa berilgandan keyin o'qib tekshirganlari."""
    learned = (
        await session.scalars(
            select(UserAyah.ayah_id).where(
                UserAyah.user_id == user_id, UserAyah.ayah_id >= task.ayah_from, UserAyah.ayah_id <= task.ayah_to
            )
        )
    ).all()
    recited = (
        await session.scalars(
            select(RecitationAttempt.ayah_id).where(
                RecitationAttempt.user_id == user_id,
                RecitationAttempt.ayah_id >= task.ayah_from,
                RecitationAttempt.ayah_id <= task.ayah_to,
                RecitationAttempt.created_at >= task.created_at,
            )
        )
    ).all()
    return set(learned) | set(recited)


async def tasks_due_soon(session: AsyncSession, user_id: int, today: dt.date) -> list[tuple[GroupTask, Group]]:
    """Bugun yoki ertaga muddati tugaydigan vazifalar (ertalabki eslatma uchun)."""
    return [
        (tk, g) for tk, g in await active_tasks(session, user_id, today) if tk.due_date <= today + dt.timedelta(days=1)
    ]


# ── Admin: foydalanuvchilarni boshqarish ──


@dataclass(frozen=True)
class AdminUserRow:
    user: User
    learned: int
    recitations: int
    last_active: dt.date | None


def _admin_user_query():  # type: ignore[no-untyped-def]
    learned = select(func.count()).where(UserAyah.user_id == User.id).correlate(User).scalar_subquery().label("learned")
    recs = (
        select(func.count()).where(RecitationAttempt.user_id == User.id).correlate(User).scalar_subquery().label("recs")
    )
    last = select(func.max(DailyLog.date)).where(DailyLog.user_id == User.id).correlate(User).scalar_subquery()
    return select(User, learned, recs, last.label("last_active"))


async def admin_users(
    session: AsyncSession, q: str = "", sort: str = "recent", offset: int = 0, limit: int = 50
) -> tuple[list[AdminUserRow], int]:
    base = _admin_user_query()
    cond = []
    q = q.strip().lstrip("@")
    if q:
        like = f"%{q.lower()}%"
        c = func.lower(func.coalesce(User.first_name, "")).like(like) | func.lower(
            func.coalesce(User.username, "")
        ).like(like)
        if q.isdigit():
            c = c | (User.tg_id == int(q)) | (User.id == int(q))
        cond.append(c)
    if cond:
        base = base.where(*cond)
    order = {
        "new": [User.created_at.desc()],
        "learned": [base.selected_columns.learned.desc(), User.id],
        "recent": [base.selected_columns.last_active.desc().nulls_last(), User.id.desc()],
    }.get(sort, [User.id.desc()])
    total_q = select(func.count()).select_from(User)
    if cond:
        total_q = total_q.where(*cond)
    total = int(await session.scalar(total_q) or 0)
    rows = (await session.execute(base.order_by(*order).offset(offset).limit(limit))).all()
    return [AdminUserRow(r[0], int(r[1] or 0), int(r[2] or 0), r[3]) for r in rows], total


async def admin_user(session: AsyncSession, user_id: int) -> AdminUserRow | None:
    r = (await session.execute(_admin_user_query().where(User.id == user_id))).first()
    return AdminUserRow(r[0], int(r[1] or 0), int(r[2] or 0), r[3]) if r else None


async def admin_series(session: AsyncSession, today: dt.date, days: int = 30) -> list[dict]:
    """Kunlik faol foydalanuvchilar, yangi foydalanuvchilar va ovozli tekshiruvlar (oxirgi `days` kun)."""
    start = today - dt.timedelta(days=days - 1)
    dau = dict(
        (
            await session.execute(
                select(DailyLog.date, func.count(func.distinct(DailyLog.user_id)))
                .where(DailyLog.date >= start)
                .group_by(DailyLog.date)
            )
        ).all()
    )
    recs = dict(
        (
            await session.execute(
                select(DailyLog.date, func.sum(DailyLog.recite_count))
                .where(DailyLog.date >= start)
                .group_by(DailyLog.date)
            )
        ).all()
    )
    new = dict(
        (
            await session.execute(
                select(func.date(User.created_at), func.count())
                .where(func.date(User.created_at) >= start)
                .group_by(func.date(User.created_at))
            )
        ).all()
    )
    out = []
    for k in range(days):
        d = start + dt.timedelta(days=k)
        out.append({"date": d.isoformat(), "active": int(dau.get(d, 0)), "new": int(new.get(d, 0)),
                    "recitations": int(recs.get(d, 0) or 0)})  # fmt: skip
    return out


async def blocked_count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(User).where(User.is_blocked.is_(True))) or 0)


async def broadcast_targets(session: AsyncSession) -> list[int]:
    q = select(User.tg_id).where(User.is_active.is_(True), User.is_blocked.is_(False))
    return list((await session.scalars(q)).all())


# ── Sabqi / manzil ──


async def learned_dates(session: AsyncSession, user: User) -> dict[int, dt.date]:
    tz = ZoneInfo(user.timezone)
    rows = (
        await session.execute(select(UserAyah.ayah_id, UserAyah.first_learned_at).where(UserAyah.user_id == user.id))
    ).all()
    return {a: (t.astimezone(tz).date() if t else dt.date.min) for a, t in rows}


async def learned_per_page(session: AsyncSession, user_id: int) -> dict[int, int]:
    rows = (
        await session.execute(
            select(Ayah.page, func.count())
            .join(UserAyah, UserAyah.ayah_id == Ayah.id)
            .where(UserAyah.user_id == user_id)
            .group_by(Ayah.page)
        )
    ).all()
    return {p: n for p, n in rows}


async def page_totals(session: AsyncSession) -> dict[int, int]:
    return {p: n for p, n in (await session.execute(select(Ayah.page, func.count()).group_by(Ayah.page))).all()}


async def mark_revision(session: AsyncSession, user_id: int, day: dt.date, sabqi: bool = False, pages: int = 0) -> None:
    lg = await session.get(DailyLog, (user_id, day))
    if lg is None:
        lg = DailyLog(user_id=user_id, date=day, new_count=0, review_count=0, recite_count=0, sabqi_done=False,
                      manzil_done=0)  # fmt: skip
        session.add(lg)
    if sabqi:
        lg.sabqi_done = True
    lg.manzil_done = (lg.manzil_done or 0) + pages
    await session.flush()


# ── O'xshash oyatlar ──


async def similar_for(session: AsyncSession, ayah_id: int) -> list[tuple[Ayah, float]]:
    from bot.db.models import SimilarAyah

    rows = (
        await session.execute(
            select(Ayah, SimilarAyah.score)
            .join(SimilarAyah, SimilarAyah.other_id == Ayah.id)
            .where(SimilarAyah.ayah_id == ayah_id)
            .order_by(SimilarAyah.score.desc(), Ayah.id)
        )
    ).all()
    return [(a, float(sc)) for a, sc in rows]


async def similar_counts(session: AsyncSession, ids: list[int]) -> dict[int, int]:
    from bot.db.models import SimilarAyah

    if not ids:
        return {}
    q = select(SimilarAyah.ayah_id, func.count()).where(SimilarAyah.ayah_id.in_(ids)).group_by(SimilarAyah.ayah_id)
    return {a: n for a, n in (await session.execute(q)).all()}


# ── Yutuqlar ──


async def achievement_codes(session: AsyncSession, user_id: int) -> dict[str, dt.datetime]:
    from bot.db.models import UserAchievement

    rows = (await session.execute(select(UserAchievement.code, UserAchievement.earned_at).where(
        UserAchievement.user_id == user_id))).all()  # fmt: skip
    return {c: t for c, t in rows}


async def check_achievements(session: AsyncSession, quran: QuranCache, user: User) -> list[str]:
    """Yangi qo'lga kiritilgan yutuqlar kodlari (bazaga yoziladi)."""
    from bot.db.models import ExamResult, UserAchievement
    from bot.services import hifz
    from bot.services.formatting import streaks

    today = local_today(user)
    p = await progress(session, user.id, today)
    recs = int(await session.scalar(select(func.count()).where(RecitationAttempt.user_id == user.id)) or 0)
    perfect = int(
        await session.scalar(
            select(func.count()).where(RecitationAttempt.user_id == user.id, RecitationAttempt.score >= 100)
        )
        or 0
    )
    best_exam = int(await session.scalar(select(func.max(ExamResult.score)).where(ExamResult.user_id == user.id)) or 0)
    st = hifz.Stats(
        learned=p.learned,
        total_ayahs=quran.index.total,
        streak=streaks(await active_days(session, user.id), today)[0],
        recitations=recs,
        perfect=perfect,
        manzil_cycles=user.manzil_cycles,
        best_exam=best_exam,
        surahs_done=[s for s, n in p.per_surah.items() if n >= quran.surah_counts.get(s, 10**9)],
        juz_done=[j for j, n in p.per_juz.items() if n >= quran.juz_totals.get(j, 10**9)],
    )
    have = await achievement_codes(session, user.id)
    new = sorted(hifz.earned(st) - set(have))
    for code in new:
        session.add(UserAchievement(user_id=user.id, code=code))
    if new:
        await session.flush()
    return new


# ── Imtihon ──


async def save_exam(session: AsyncSession, user: User, scope: str, details: list[dict], task_id: int | None) -> int:
    from bot.db.models import ExamResult

    scores = [int(d.get("score", 0)) for d in details]
    avg = round(sum(scores) / len(scores)) if scores else 0
    session.add(ExamResult(user_id=user.id, task_id=task_id, scope=scope, questions=len(details), score=avg,
                           details=details))  # fmt: skip
    await session.flush()
    return avg


async def exam_results_for_task(session: AsyncSession, task_id: int) -> dict[int, int]:
    """task_id → {user_id: eng yaxshi ball}."""
    from bot.db.models import ExamResult

    q = select(ExamResult.user_id, func.max(ExamResult.score)).where(ExamResult.task_id == task_id).group_by(
        ExamResult.user_id)  # fmt: skip
    return {u: s for u, s in (await session.execute(q)).all()}


async def recent_exams(session: AsyncSession, user_id: int, limit: int = 5) -> list:
    from bot.db.models import ExamResult

    q = select(ExamResult).where(ExamResult.user_id == user_id).order_by(ExamResult.created_at.desc()).limit(limit)
    return list((await session.scalars(q)).all())


# ── Ustozga yuborilgan o'qishlar ──


async def add_submission(session: AsyncSession, student: User, ayah_id: int, ayah_to: int | None, score: int,
                         summary: dict, audio: bytes | None = None, mime: str | None = None,
                         tg_file_ids: list[str] | None = None) -> int:  # fmt: skip
    from bot.db.models import Submission

    sub = Submission(student_id=student.id, ayah_id=ayah_id, ayah_to=ayah_to, score=score, summary=summary,
                     audio=audio, mime=mime, tg_file_ids=tg_file_ids)  # fmt: skip
    session.add(sub)
    await session.flush()
    return sub.id


async def teacher_student_ids(session: AsyncSession, teacher_id: int) -> set[int]:
    """Ustoz bo'lgan guruhlardagi shogirdlar."""
    sub = select(GroupMember.group_id).where(GroupMember.user_id == teacher_id, GroupMember.role == "teacher")
    q = select(GroupMember.user_id).where(GroupMember.group_id.in_(sub), GroupMember.role == "student")
    return set((await session.scalars(q)).all())


async def submissions_for_teacher(session: AsyncSession, teacher_id: int, limit: int = 50) -> list:
    from bot.db.models import Submission

    ids = await teacher_student_ids(session, teacher_id)
    if not ids:
        return []
    q = (select(Submission, User).join(User, User.id == Submission.student_id)
         .where(Submission.student_id.in_(ids)).order_by(Submission.created_at.desc()).limit(limit))  # fmt: skip
    return list((await session.execute(q)).all())


async def submissions_of_student(session: AsyncSession, student_id: int, limit: int = 20) -> list:
    from bot.db.models import Submission

    q = select(Submission).where(Submission.student_id == student_id).order_by(Submission.created_at.desc())
    return list((await session.scalars(q.limit(limit))).all())


# ── Guruh reytingi ──


async def group_week_rows(session: AsyncSession, group_id: int, today: dt.date) -> list[tuple[str, int, int, int]]:
    start = today - dt.timedelta(days=6)
    members = await group_members(session, group_id)
    rows = []
    for u in members:
        lg = (await session.execute(
            select(func.coalesce(func.sum(DailyLog.new_count), 0), func.coalesce(func.sum(DailyLog.review_count), 0),
                   func.coalesce(func.sum(DailyLog.recite_count), 0))
            .where(DailyLog.user_id == u.id, DailyLog.date >= start, DailyLog.date <= today))).one()  # fmt: skip
        rows.append((u.first_name or (f"@{u.username}" if u.username else f"#{u.id}"), int(lg[0]), int(lg[1]),
                     int(lg[2])))  # fmt: skip
    return rows
