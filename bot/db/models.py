from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    Time,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    first_name: Mapped[str | None] = mapped_column(String(128))
    username: Mapped[str | None] = mapped_column(String(64))
    lang: Mapped[str] = mapped_column(String(8), default="uz")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Tashkent")
    reciter: Mapped[str] = mapped_column(String(64), default="Alafasy_128kbps")
    daily_new_ayahs: Mapped[int] = mapped_column(SmallInteger, default=3)
    reminder_time: Mapped[dt.time] = mapped_column(Time, default=dt.time(6, 0))
    start_surah: Mapped[int] = mapped_column(SmallInteger, default=78)
    direction: Mapped[str] = mapped_column(String(16), default="backward")  # backward | forward
    translation: Mapped[str] = mapped_column(String(8), default="latn")  # latn | cyrl | none
    show_translation: Mapped[bool] = mapped_column(Boolean, default=True)
    show_transliteration: Mapped[bool] = mapped_column(Boolean, default=False)
    arabic_mode: Mapped[str] = mapped_column(String(8), default="image", server_default="image")  # image | text
    repeat_count: Mapped[int] = mapped_column(SmallInteger, default=5)
    review_limit: Mapped[int] = mapped_column(SmallInteger, default=50)
    current_ayah_id: Mapped[int | None] = mapped_column(ForeignKey("ayahs.id"))
    onboarded: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # admin bloklagan
    # sabaq–sabqi–manzil: sabqi — oxirgi N kunda yodlanganlar har kuni; manzil — kuniga N sahifa eski yod aylanib
    sabqi_days: Mapped[int] = mapped_column(SmallInteger, default=7, server_default="7")
    manzil_pages: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")  # 0 — o'chiq
    manzil_page: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")  # navbatdagi sahifa
    manzil_cycles: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # to'liq aylanishlar
    last_reminder_date: Mapped[dt.date | None] = mapped_column(Date)
    last_evening_date: Mapped[dt.date | None] = mapped_column(Date)
    last_weekly_date: Mapped[dt.date | None] = mapped_column(Date)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Surah(Base):
    __tablename__ = "surahs"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    name_ar: Mapped[str] = mapped_column(String(64))
    name_uz: Mapped[str] = mapped_column(String(64))
    ayah_count: Mapped[int] = mapped_column(SmallInteger)
    revelation_place: Mapped[str] = mapped_column(String(16))  # meccan | medinan


class Ayah(Base):
    __tablename__ = "ayahs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)  # global 1..6236
    surah_id: Mapped[int] = mapped_column(ForeignKey("surahs.id"), index=True)
    ayah_number: Mapped[int] = mapped_column(SmallInteger)
    text_uthmani: Mapped[str] = mapped_column(Text)  # Tanzil, o'zgartirilmagan
    text_simple: Mapped[str] = mapped_column(Text)  # diakritiksiz, qidiruv uchun
    words: Mapped[list[str]] = mapped_column(JSONB)  # basmala va vaqf belgilarisiz so'zlar
    translation_uz_latn: Mapped[str | None] = mapped_column(Text)  # M. Sodiq M. Yusuf (lotin)
    translation_uz_cyrl: Mapped[str | None] = mapped_column(Text)  # Alouddin Mansur (kirill)
    transliteration: Mapped[str | None] = mapped_column(Text)
    text_tajweed: Mapped[str | None] = mapped_column(Text)  # quran.com text_uthmani_tajweed (rasm uchun)
    juz: Mapped[int] = mapped_column(SmallInteger, index=True)
    hizb: Mapped[int] = mapped_column(SmallInteger)
    page: Mapped[int] = mapped_column(SmallInteger)
    parts: Mapped[list[list[int]] | None] = mapped_column(JSONB)  # [[start, end), ...] so'z indekslari

    __table_args__ = (Index("ix_ayahs_surah_ayah", "surah_id", "ayah_number", unique=True),)


class AudioCache(Base):
    __tablename__ = "audio_cache"

    reciter: Mapped[str] = mapped_column(String(64), primary_key=True)
    ayah_id: Mapped[int] = mapped_column(ForeignKey("ayahs.id"), primary_key=True)
    repeat: Mapped[int] = mapped_column(SmallInteger, primary_key=True)  # 1 = oddiy
    tg_file_id: Mapped[str] = mapped_column(String(256))


class ImageCache(Base):
    """Chizilgan oyat rasmlarining Telegram file_id si (kalit: "ayah:<id>:<variant>:<sahifa>")."""

    __tablename__ = "image_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    tg_file_id: Mapped[str] = mapped_column(String(256))


class UserAyah(Base):
    __tablename__ = "user_ayah"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    ayah_id: Mapped[int] = mapped_column(ForeignKey("ayahs.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="learning")  # learning | review | mastered
    interval_days: Mapped[int] = mapped_column(Integer, default=1)
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    due_date: Mapped[dt.date] = mapped_column(Date)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    last_result: Mapped[str | None] = mapped_column(String(8))  # good | hard | fail
    last_reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    first_learned_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_user_ayah_due", "user_id", "due_date"),)


class RecitationAttempt(Base):
    __tablename__ = "recitation_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    ayah_id: Mapped[int] = mapped_column(ForeignKey("ayahs.id"))
    part_index: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    duration_sec: Mapped[float] = mapped_column(Float)
    score: Mapped[int] = mapped_column(SmallInteger)
    words: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    rule_errors: Mapped[dict[str, int]] = mapped_column(JSONB)
    # ovoz faylining o'zi SAQLANMAYDI


class DailyLog(Base):
    __tablename__ = "daily_log"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    new_count: Mapped[int] = mapped_column(Integer, default=0)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    recite_count: Mapped[int] = mapped_column(Integer, default=0)
    sabqi_done: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    manzil_done: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")  # bugun o'qilgan sahifalar


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    invite_code: Mapped[str] = mapped_column(String(32), unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GroupMember(Base):
    __tablename__ = "group_members"

    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))  # teacher | student
    joined_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GroupTask(Base):
    """Ustoz vazifasi: masalan "ertaga Mulk 1–10"."""

    __tablename__ = "group_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    ayah_from: Mapped[int] = mapped_column(ForeignKey("ayahs.id"))
    ayah_to: Mapped[int] = mapped_column(ForeignKey("ayahs.id"))
    due_date: Mapped[dt.date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(16), default="memorize", server_default="memorize")  # memorize | exam
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SimilarAyah(Base):
    """O'xshash oyatlar (mutashobihot): scripts/build_similar.py hisoblaydi."""

    __tablename__ = "similar_ayahs"

    ayah_id: Mapped[int] = mapped_column(ForeignKey("ayahs.id"), primary_key=True)
    other_id: Mapped[int] = mapped_column(ForeignKey("ayahs.id"), primary_key=True)
    score: Mapped[float] = mapped_column(Float)  # 0..1, 1 — aynan bir xil


class UserAchievement(Base):
    __tablename__ = "user_achievements"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    earned_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExamResult(Base):
    __tablename__ = "exam_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("group_tasks.id", ondelete="SET NULL"))
    scope: Mapped[str] = mapped_column(String(32))  # "surah:67" | "juz:30" | "task:5" | "learned"
    questions: Mapped[int] = mapped_column(SmallInteger)
    score: Mapped[int] = mapped_column(SmallInteger)  # o'rtacha ball
    details: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # [{ayah_id, score}]
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Submission(Base):
    """Shogird o'z roziligi bilan ustozga yuborgan o'qish. Ovoz SUBMISSION_DAYS kundan keyin o'chiriladi."""

    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    ayah_id: Mapped[int] = mapped_column(ForeignKey("ayahs.id"))
    ayah_to: Mapped[int | None] = mapped_column(Integer)
    score: Mapped[int] = mapped_column(SmallInteger)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)  # {"words": [...], "missing": n, ...}
    audio: Mapped[bytes | None] = mapped_column(LargeBinary)  # Mini App yozuvi
    mime: Mapped[str | None] = mapped_column(String(64))
    tg_file_ids: Mapped[list[str] | None] = mapped_column(JSONB)  # bot orqali yuborilgan ovozli xabarlar
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    grade: Mapped[str | None] = mapped_column(String(8))  # good | hard | fail
    comment: Mapped[str | None] = mapped_column(String(500))
