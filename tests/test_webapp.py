"""Mini App: initData tekshiruvi, tajvidli HTML va API (haqiqiy PostgreSQL bilan)."""

from __future__ import annotations

import datetime as dt
import json
import os
import time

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
