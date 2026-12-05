"""Mini App: initData tekshiruvi, tajvidli HTML va API (haqiqiy PostgreSQL bilan)."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from typing import ClassVar

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from webapp import auth, views

TOKEN = "123456:TEST-TOKEN"
URL = os.environ.get("TEST_DATABASE_URL")


def init_data(uid: int = 42, name: str = "Anvar", age: int = 0, token: str = TOKEN) -> str:
    user = json.dumps({"id": uid, "first_name": name, "language_code": "uz"}, separators=(",", ":"))
    return auth.sign({"auth_date": str(int(time.time()) - age), "query_id": "AAH", "user": user}, token)


# ── auth ──


def test_verify_ok():
    u = auth.verify(init_data(), TOKEN)
    assert (u.id, u.first_name, u.language_code) == (42, "Anvar", "uz")


@pytest.mark.parametrize(
    "data,token",
    [
        (init_data(), "999:OTHER"),  # boshqa bot tokeni
        (init_data(age=2 * 86400), TOKEN),  # eskirgan
        ("", TOKEN),
        ("user=%7B%22id%22%3A1%7D&auth_date=1", TOKEN),  # hash yo'q
    ],
)
def test_verify_rejects(data, token):
    with pytest.raises(auth.AuthError):
        auth.verify(data, token)


def test_verify_rejects_tampered_user():
    data = init_data().replace("Anvar", "Boshqa")
    with pytest.raises(auth.AuthError):
        auth.verify(data, TOKEN)


# ── views ──


def test_tajweed_html_escapes_and_classes():
    html = views.tajweed_html("ل<tajweed class=madda_obligatory>َآ</tajweed> <b>x</b> <tajweed class=evil>ن</tajweed>")
    assert html.count('<span class="w">') == 3
    assert '<span class="tj-madda_obligatory">َآ</span>' in html
    assert "<b>" not in html and "tj-evil" not in html  # noma'lum klass va teglar HTML'ga o'tmaydi


def test_plain_html_and_task_completion():
    assert views.plain_html("a <b>") == '<span class="w">a</span> <span class="w">&lt;b&gt;</span>'
    assert views.task_completion(range(10, 15), {10, 12, 99}) == (2, 5)


def test_activity_series():
    today = dt.date(2026, 12, 4)
    s = views.activity_series([today, today - dt.timedelta(days=2)], today, 4)
    assert s == [0, 1, 0, 1]


# ── API ──

api = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def client(monkeypatch):
    from bot.config import get_settings
    from bot.db.models import Ayah, Base, Surah
    from bot.db.session import make_sessionmaker

    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        s.add(Surah(id=78, name_ar="النبإ", name_uz="Nabaʼ", ayah_count=3, revelation_place="meccan"))
        s.add(Surah(id=112, name_ar="الإخلاص", name_uz="Ixlos", ayah_count=1, revelation_place="meccan"))
        await s.flush()
        for aid, su, n in [(5673, 78, 1), (5674, 78, 2), (5675, 78, 3), (6222, 112, 1)]:
            s.add(Ayah(id=aid, surah_id=su, ayah_number=n, text_uthmani="عَمَّ يَتَسَآءَلُونَ", text_simple="x",
                       words=["عَمَّ", "يَتَسَآءَلُونَ"], translation_uz_latn=f"T{n}", translation_uz_cyrl=None,
                       transliteration=None, juz=30, hizb=59, page=582,
                       text_tajweed="عَ<tajweed class=ghunnah>مَّ</tajweed> يَتَسَآءَلُونَ", parts=None))  # fmt: skip
        await s.commit()
    await engine.dispose()

    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    get_settings.cache_clear()
    from webapp import app as appmod

    async def no_name(_token):
        return "hifzuzbot"

    monkeypatch.setattr(appmod, "_bot_username", no_name)
    async with appmod.lifespan(appmod.app):
        transport = httpx.ASGITransport(app=appmod.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            c.headers["X-Telegram-Init-Data"] = init_data()
            yield c
    get_settings.cache_clear()


@api
async def test_requires_auth(client):
    r = await client.get("/api/me", headers={"X-Telegram-Init-Data": init_data(token="1:X")})
    assert r.status_code == 401


@api
async def test_onboarding_today_learn_and_progress(client):
    me = (await client.get("/api/me")).json()
    assert me["onboarded"] is False and me["first_name"] == "Anvar"
    r = await client.post("/api/settings", json={"start_surah": 78, "direction": "backward", "daily_new_ayahs": 2,
                                                  "reminder_time": "05:30", "onboarded": True})  # fmt: skip
    assert r.json()["onboarded"] and r.json()["reminder_time"] == "05:30"

    today = (await client.get("/api/today")).json()
    assert [a["number"] for a in today["new"]] == [1, 2] and today["reviews"] == []
    a = today["new"][0]
    assert '<span class="tj-ghunnah">' in a["html"] and a["translation"] == "T1"
    assert a["audio"].endswith("/078001.mp3")

    assert (await client.post("/api/learned", json={"ayah_id": 5673})).json()["added"] is True
    more = (await client.get("/api/today?extra=1")).json()
    assert [x["number"] for x in more["new"]] == [2, 3]  # "yana bir oyat"

    page = (await client.get("/api/page/582")).json()
    assert [x["learned"] for x in page["ayahs"]] == [True, False, False, False]

    p = (await client.get("/api/progress")).json()
    assert p["learned"] == 1 and p["streak"] == 1 and p["per_surah"][77]["done"] == 1
    assert len(p["activity"]) == 119 and p["activity"][-1] == 1

    assert (await client.post("/api/grade", json={"ayah_id": 5674, "result": "good"})).status_code == 404


@api
async def test_settings_validation(client):
    assert (await client.post("/api/settings", json={"reciter": "Nobody"})).status_code == 400
    assert (await client.post("/api/settings", json={"daily_new_ayahs": 0})).status_code == 422
    assert (await client.post("/api/settings", json={"reminder_time": "25:00"})).status_code == 400


@api
async def test_surahs_and_page_bounds(client):
    s = (await client.get("/api/surahs")).json()
    assert len(s) == 114 and s[77]["name"] == "Nabaʼ" and s[77]["page"] == 582
    assert s[77]["full_audio"].endswith("/078.mp3")
    assert (await client.get("/api/page/0")).status_code == 404


@api
async def test_recite_with_mocked_service(client):
    from bot.services import tajweed_client as tc

    def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ayah_id": 5673, "duration_sec": 3, "score": 75, "words": [
            {"index": 0, "ayah_id": 5673, "text": "x", "status": "ok", "remarks": []},
            {"index": 1, "ayah_id": 5673, "text": "y", "status": "warning",
             "remarks": [{"rule": "gunna", "kind": "short", "severity": "khafi", "expected": 2, "got": 1, "raw": ""}]},
        ], "rule_errors": {"gunna": 1}})  # fmt: skip

    tc.set_client(httpx.AsyncClient(base_url="http://tajweed:8000", transport=httpx.MockTransport(handle)))
    try:
        r = await client.post("/api/recite", data={"ayah_id": "5673"}, files={"audio": ("r.webm", b"x", "audio/webm")})
    finally:
        tc.set_client(None)
    res = r.json()
    assert r.status_code == 200 and res["score"] == 75 and res["warnings"] == 1
    assert res["words"][1]["text"] == "يَتَسَآءَلُونَ" and "Gʻunna" in res["words"][1]["remarks"][0]
    assert res["rules"][0]["rule"] == "gunna"


@api
async def test_groups_and_tasks(client):
    gid = (await client.post("/api/groups", json={"name": "Halqa"})).json()["id"]
    g = (await client.get("/api/groups")).json()
    assert g["teaching"][0]["name"] == "Halqa" and g["teaching"][0]["invite"].startswith(
        "https://t.me/hifzuzbot?start=g_"
    )
    assert (await client.post(f"/api/groups/{gid}/tasks", json={"spec": "78:1-3 yoddan"})).status_code == 200
    g = (await client.get("/api/groups")).json()
    assert g["teaching"][0]["tasks"][0]["range"] == "Nabaʼ 1–3"
    other = init_data(uid=77, name="Shogird")
    r = await client.post(f"/api/groups/{gid}/tasks", json={"spec": "78:1"}, headers={"X-Telegram-Init-Data": other})
    assert r.status_code == 403


# ── Admin ──


class _FakeBot:
    sent: ClassVar[list] = []

    def __init__(self, fail_for: set | None = None) -> None:
        self.fail_for = fail_for or set()

    async def send_message(self, chat_id, text, **kw):
        if chat_id in self.fail_for:
            raise RuntimeError("blocked")
        _FakeBot.sent.append((chat_id, text))

    @property
    def session(self):
        class S:
            async def close(self_inner):
                pass

        return S()


@pytest.fixture
async def admin_client(client, monkeypatch):
    from bot.config import get_settings
    from webapp import app as appmod

    monkeypatch.setenv("ADMIN_TG_ID", "42")
    get_settings.cache_clear()
    _FakeBot.sent = []
    monkeypatch.setattr(appmod, "_bot", lambda: _FakeBot(fail_for={78}))
    # boshqa foydalanuvchilar
    for uid, name in [(77, "Shogird"), (78, "Blokchi")]:
        r = await client.get("/api/me", headers={"X-Telegram-Init-Data": init_data(uid=uid, name=name)})
        assert r.status_code == 200
    me = (await client.get("/api/me")).json()
    assert me["is_admin"] is True
    yield client


@api
async def test_admin_forbidden_for_others(admin_client):
    other = {"X-Telegram-Init-Data": init_data(uid=77, name="Shogird")}
    assert (await admin_client.get("/api/admin/stats", headers=other)).status_code == 403
    assert (await admin_client.get("/api/admin/users", headers=other)).status_code == 403


@api
async def test_admin_stats_and_users(admin_client):
    s = (await admin_client.get("/api/admin/stats")).json()
    assert s["users"] == 3 and len(s["series"]) == 30 and s["series"][-1]["new"] == 3
    users = (await admin_client.get("/api/admin/users")).json()
    assert users["total"] == 3
    found = (await admin_client.get("/api/admin/users?q=shog")).json()
    assert [u["name"] for u in found["items"]] == ["Shogird"]
    by_tg = (await admin_client.get("/api/admin/users?q=78")).json()
    assert [u["name"] for u in by_tg["items"]] == ["Blokchi"]
    uid = found["items"][0]["id"]
    d = (await admin_client.get(f"/api/admin/users/{uid}")).json()
    assert d["tg_id"] == 77 and len(d["activity"]) == 28 and d["groups"] == []


@api
async def test_admin_block_reset_delete(admin_client):
    items = (await admin_client.get("/api/admin/users")).json()["items"]
    ids = {u["tg_id"]: u["id"] for u in items}
    other = {"X-Telegram-Init-Data": init_data(uid=77, name="Shogird")}
    # bloklash: ilova 403 qaytaradi
    assert (await admin_client.post(f"/api/admin/users/{ids[77]}/block", json={"blocked": True})).json()["is_blocked"]
    assert (await admin_client.get("/api/me", headers=other)).status_code == 403
    assert (await admin_client.post(f"/api/admin/users/{ids[77]}/block", json={"blocked": False})).status_code == 200
    assert (await admin_client.get("/api/me", headers=other)).status_code == 200
    # o'zini bloklash/o'chirish mumkin emas
    assert (await admin_client.post(f"/api/admin/users/{ids[42]}/block", json={"blocked": True})).status_code == 400
    assert (await admin_client.delete(f"/api/admin/users/{ids[42]}")).status_code == 400
    # progressni nolga tushirish
    await admin_client.post("/api/settings", json={"onboarded": True}, headers=other)
    await admin_client.post("/api/learned", json={"ayah_id": 5673}, headers=other)
    assert (await admin_client.get(f"/api/admin/users/{ids[77]}")).json()["learned"] == 1
    assert (await admin_client.post(f"/api/admin/users/{ids[77]}/reset", json={})).status_code == 200
    assert (await admin_client.get(f"/api/admin/users/{ids[77]}")).json()["learned"] == 0
    # o'chirish
    assert (await admin_client.delete(f"/api/admin/users/{ids[77]}")).status_code == 200
    assert (await admin_client.get(f"/api/admin/users/{ids[77]}")).status_code == 404


@api
async def test_admin_message_and_broadcast(admin_client):
    import asyncio

    from webapp import app as appmod

    items = (await admin_client.get("/api/admin/users")).json()["items"]
    ids = {u["tg_id"]: u["id"] for u in items}
    assert (
        await admin_client.post(f"/api/admin/users/{ids[77]}/message", json={"text": "Salom <b>"})
    ).status_code == 200
    assert _FakeBot.sent[-1] == (77, "📢 <b>Hifz</b>\n\nSalom &lt;b&gt;")
    assert (await admin_client.post(f"/api/admin/users/{ids[78]}/message", json={"text": "x"})).status_code == 502
    r = (await admin_client.post("/api/admin/broadcast", json={"text": "Hammaga"})).json()
    assert r["total"] == 3 and r["running"] is True
    await appmod.state["broadcast_task"]
    st = (await admin_client.get("/api/admin/stats")).json()["broadcast"]
    assert (st["sent"], st["failed"], st["running"]) == (2, 1, False)
    await asyncio.sleep(0)


# ── Hifz funksiyalari: sabqi/manzil, o'xshash, imtihon, yutuqlar, yuborilgan o'qishlar, reyting, so'z vaqtlari ──


@api
async def test_revision_manzil_cycle_and_achievements(client):
    await client.post("/api/settings", json={"onboarded": True, "manzil_pages": 1, "sabqi_days": 7})
    for aid in (5673, 5674, 5675, 6222):
        r = (await client.post("/api/learned", json={"ayah_id": aid})).json()
    codes = {a["code"] for a in r["achievements"]} | set()
    rev = (await client.get("/api/revision")).json()
    assert rev["manzil_total"] == 1 and rev["manzil_today"] == [582] and rev["sabqi"] == []  # bugun yodlangan
    r = (await client.post("/api/revision", json={"kind": "manzil"})).json()
    assert {a["code"] for a in r["achievements"]} >= {"manzil_1"}  # bitta sahifa — bir aylanish
    rev = (await client.get("/api/revision")).json()
    assert rev["manzil_done"] and rev["manzil_cycles"] == 1
    ach = (await client.get("/api/achievements")).json()
    earned = {a["code"] for a in ach["earned"]}
    assert {"first_ayah", "manzil_1", "surah:112"} <= earned and codes is not None
    assert all(a["code"] not in earned for a in ach["locked"])


@api
async def test_similar_endpoint(client):
    from bot.db.models import SimilarAyah
    from webapp import app as appmod

    async with appmod.state["sm"]() as s:
        s.add(SimilarAyah(ayah_id=5673, other_id=5674, score=0.8))
        await s.commit()
    d = (await client.get("/api/similar/5673")).json()
    assert d["similar"][0]["ayah"]["id"] == 5674 and len(d["similar"][0]["diff_self"]) == 2
    assert (await client.get("/api/similar/5675")).json()["similar"] == []


@api
async def test_exam_flow(client):
    await client.post("/api/settings", json={"onboarded": True})
    for aid in (5673, 5674):
        await client.post("/api/learned", json={"ayah_id": aid})
    ex = (await client.get("/api/exam?scope=surah:78&n=5")).json()
    assert sorted(q["id"] for q in ex["questions"]) == [5673, 5674]
    q2 = next(q for q in ex["questions"] if q["id"] == 5674)
    assert q2["cue"] == "عَمَّ يَتَسَآءَلُونَ"  # oldingi oyat oxiri
    r = (await client.post("/api/exam", json={"scope": "surah:78", "details": [
        {"ayah_id": 5673, "score": 100}, {"ayah_id": 5674, "score": 90}]})).json()  # fmt: skip
    assert r["score"] == 95 and "exam_90" in {a["code"] for a in r["achievements"]}
    assert (await client.post("/api/exam", json={"scope": "x", "details": []})).status_code == 400


@api
async def test_submissions_and_review(client, monkeypatch):
    from webapp import app as appmod

    sent = []

    class B:
        async def send_message(self, chat_id, text, **kw):
            sent.append((chat_id, text))

        @property
        def session(self):
            class S:
                async def close(self_inner):
                    pass

            return S()

    monkeypatch.setattr(appmod, "_bot", lambda: B())
    student = {"X-Telegram-Init-Data": init_data(uid=77, name="Shogird")}
    gid = (await client.post("/api/groups", json={"name": "Halqa"})).json()["id"]
    assert (await client.get("/api/me", headers=student)).status_code == 200
    # shogird ustozsiz — yuborib bo'lmaydi
    files = {"audio": ("r.webm", b"WEBM", "audio/webm")}
    r = await client.post("/api/submissions", data={"ayah_id": "5673", "score": "80"}, files=files, headers=student)
    assert r.status_code == 400
    async with appmod.state["sm"]() as s:
        from bot.db import repo
        from bot.db.models import Group

        g = await s.get(Group, gid)
        await repo.join_group(s, g, await repo.get_user(s, 77))
        await s.commit()
    r = await client.post("/api/submissions", data={"ayah_id": "5673", "score": "80"}, files=files, headers=student)
    assert r.status_code == 200 and r.json()["teachers"] == 1 and sent[-1][0] == 42
    sid = r.json()["id"]
    inc = (await client.get("/api/submissions")).json()["incoming"]
    assert inc[0]["student"] == "Shogird" and inc[0]["title"] == "Nabaʼ, 1" and inc[0]["has_audio"]
    audio = await client.get(f"/api/submissions/{sid}/audio")
    assert audio.status_code == 200 and audio.content == b"WEBM"
    stranger = {"X-Telegram-Init-Data": init_data(uid=99, name="Begona")}
    assert (await client.get(f"/api/submissions/{sid}/audio", headers=stranger)).status_code == 404
    r = await client.post(f"/api/submissions/{sid}/review", json={"grade": "hard", "comment": "madd"})
    assert r.status_code == 200 and sent[-1][0] == 77 and "Yana mashq" in sent[-1][1]
    assert (
        await client.post(f"/api/submissions/{sid}/review", json={"grade": "good"}, headers=student)
    ).status_code == 404
    mine = (await client.get("/api/submissions", headers=student)).json()["mine"]
    assert mine[0]["grade"] == "hard" and mine[0]["comment"] == "madd"
    lb = (await client.get(f"/api/leaderboard/{gid}")).json()
    assert {r["name"] for r in lb["rows"]} == {"Anvar", "Shogird"}
    assert (await client.get(f"/api/leaderboard/{gid}", headers=stranger)).status_code == 403


@api
async def test_timings_endpoint(client, monkeypatch):
    from bot.services import timings

    async def fake_fetch(c, reciter, surah):
        return {1: {"audio": "https://audio.qurancdn.com/Alafasy/mp3/078001.mp3", "segments": [[1, 0, 500]]}}

    monkeypatch.setattr(timings, "fetch", fake_fetch)
    r = (await client.get("/api/timings/78")).json()  # standart qori — Alafasy
    assert r["supported"] and r["ayahs"]["1"]["segments"] == [[1, 0, 500]]
    await client.post("/api/settings", json={"reciter": "Ghamadi_40kbps"})
    assert (await client.get("/api/timings/78")).json()["supported"] is False


def test_timings_parse():
    from bot.services import timings

    files = [
        {"verse_key": "1:2", "url": "Alafasy/mp3/001002.mp3", "segments": [[0, 1, 80, 960], [1, 2, 970, 1800]]},
        {"verse_key": "2:1", "url": "x"},
    ]
    out = timings.parse("Alafasy_128kbps", 1, files)
    assert out == {
        2: {"audio": "https://audio.qurancdn.com/Alafasy/mp3/001002.mp3", "segments": [[1, 80, 960], [2, 970, 1800]]}
    }
    hus = timings.parse("Husary_128kbps", 1, [{"verse_key": "1:1", "url": "//mirrors.x/y.mp3", "segments": []}])
    assert hus[1]["audio"] == "https://everyayah.com/data/Husary_128kbps/001001.mp3"


@api
async def test_goto(client):
    assert (await client.get("/api/goto?q=78:2")).json() == {"page": 582, "ayah_id": 5674}
    assert (await client.get("/api/goto?q=Naba 3")).json()["ayah_id"] == 5675
    assert (await client.get("/api/goto?q=50-sahifa")).json() == {"page": 50, "ayah_id": None}
    assert (await client.get("/api/goto?q=30-pora")).json()["page"] == 582
    assert (await client.get("/api/goto?q=78:99")).status_code == 404
    assert (await client.get("/api/goto?q=salom dunyo")).status_code == 400


@api
async def test_voice_search_and_follow(client):
    from bot.services import tajweed_client as tc

    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/search":
            return httpx.Response(200, json={"duration_sec": 5, "phonetic": "x", "matches": [
                {"ayah_id": 5674, "score": 96.0}, {"ayah_id": 5673, "score": 70.0}]})  # fmt: skip
        words = [{"index": 0, "ayah_id": 5674, "status": "ok", "remarks": []},
                 {"index": 1, "ayah_id": 5674, "status": "ok", "remarks": []},
                 {"index": 0, "ayah_id": 5675, "status": "missing", "remarks": []},
                 {"index": 1, "ayah_id": 5675, "status": "missing", "remarks": []}]  # fmt: skip
        return httpx.Response(200, json={"ayah_id": 5674, "duration_sec": 5, "score": 50, "words": words})

    tc.set_client(httpx.AsyncClient(base_url="http://tajweed:8000", transport=httpx.MockTransport(handle)))
    try:
        files = {"audio": ("l.webm", b"x", "audio/webm")}
        s = (await client.post("/api/voice/search", files=files)).json()
        assert s["confident"] is True and s["matches"][0] == {"ayah_id": 5674, "score": 96.0, "page": 582,
                                                               "title": "Nabaʼ, 2"}  # fmt: skip
        f = (await client.post("/api/voice/follow", files=files, data={"ayah_from": "5674", "n": "4"})).json()
        assert f["reached"] == {"ayah_id": 5674, "index": 1} and f["to"] == 5675  # sura oxiridan oshmaydi
    finally:
        tc.set_client(None)


async def test_recite_long_whole_surah(client):
    from bot.services import tajweed_client as tc

    seen = {}

    def handle(req: httpx.Request) -> httpx.Response:
        body = req.content.decode(errors="ignore")
        seen["path"] = req.url.path
        seen["fields"] = dict(re.findall(r'name="(\w+)"\r\n\r\n([^\r]*)\r\n', body))
        a, b = int(seen["fields"]["ayah_id"]), int(seen["fields"]["ayah_to"])
        words = [{"index": i, "ayah_id": x, "status": "missing" if x == 5674 else "ok", "remarks": []}
                 for x in range(a, b + 1) for i in range(2)]  # fmt: skip
        return httpx.Response(200, json={"ayah_id": a, "duration_sec": 70.0, "score": 66, "chunks": 3, "words": words})

    tc.set_client(httpx.AsyncClient(base_url="http://tajweed:8000", transport=httpx.MockTransport(handle)))
    try:
        files = {"audio": ("l.webm", b"x", "audio/webm")}
        r = (await client.post("/api/recite_long", files=files, data={"ayah_id": "5674", "whole": "true"})).json()
        assert seen["path"] == "/analyze_long"
        assert (seen["fields"]["ayah_id"], seen["fields"]["ayah_to"]) == ("5673", "5675")
        assert [(x["number"], x["score"]) for x in r["ayahs"]] == [(1, 100), (2, 0), (3, 100)]
        assert r["missing"] == 2 and r["surah_name"] == "Nabaʼ" and r["duration_sec"] == 70.0
        # shu oyatdan N-oyatgacha (sura oxiridan oshmaydi)
        r = (await client.post("/api/recite_long", files=files, data={"ayah_id": "5674", "to_number": "9"})).json()
        assert (seen["fields"]["ayah_id"], seen["fields"]["ayah_to"]) == ("5674", "5675")
        assert [x["number"] for x in r["ayahs"]] == [2, 3]
    finally:
        tc.set_client(None)
