# TEXNIK TOPSHIRIQ (TZ): "Hifz" — Qur'on yodlash va tajvid tekshirish Telegram boti

Versiya: 1.0 · Sana: 2026-12-02 · Muallif: Anvar Musulmanov (GitHub: 7Stalker)

---

## 1. Loyiha maqsadi

Telegram bot, u foydalanuvchiga Qur'onni bosqichma-bosqich yodlashda **shaxsiy hifz murabbiyi** vazifasini bajaradi:

1. Har kuni belgilangan hajmda **yangi dars** beradi (matn + tarjima + audio).
2. Yodlangan oyatlarni **spaced repetition** (oraliqli takror) asosida o'z vaqtida qayta so'raydi.
3. Foydalanuvchi o'qib yuborgan **ovozli xabarni** tekshiradi: tushib qolgan/adashgan so'zlar va **tajvid xatolari** (madd, g'unna, ixfo, iqlob, idg'om, qalqala va h.k.) bo'yicha so'zma-so'z izoh beradi.
4. Progress, streak va statistika yuritadi.

Bot avvalo muallifning shaxsiy foydalanishi uchun, lekin **boshidan ko'p foydalanuvchili** (multi-user) qilib quriladi — har qanday Telegram foydalanuvchisi `/start` bosib ishlata oladi.

**Muhim tamoyil:** bot — mustaqil mashq uchun yordamchi vosita, ustozning o'rnini bosmaydi. Bu `/start` va `/yordam` da ochiq yoziladi.

---

## 2. Texnologik stek

| Qism | Texnologiya |
|---|---|
| Til | Python 3.12 |
| Bot framework | aiogram 3.x (async) |
| DB | PostgreSQL 16 (SQLAlchemy 2.x async + asyncpg, Alembic migratsiyalari) |
| FSM storage / kesh | Redis 7 |
| Scheduler | APScheduler 3.x (AsyncIOScheduler), foydalanuvchi vaqt zonasini hisobga olgan holda |
| Tajvid servisi | FastAPI + onnxruntime (CPU), HisnLabs Tajweed v2 modeli |
| Audio konvertatsiya | ffmpeg |
| Konfiguratsiya | pydantic-settings, `.env` |
| Deploy | Docker + docker-compose (Proxmox VM yoki AWS EC2, Ubuntu) |
| Test | pytest, pytest-asyncio |
| Lint/format | ruff |

---

## 3. Arxitektura

```
┌──────────────┐   HTTP (multipart audio + ayah_id)   ┌─────────────────────┐
│  bot (aiogram)│ ───────────────────────────────────▶ │ tajweed-service      │
│  + scheduler  │ ◀─────────────────────────────────── │ FastAPI + ONNX model │
└──────┬───────┘        JSON (so'zma-so'z natija)     └─────────────────────┘
       │
   ┌───┴────┐   ┌───────┐
   │Postgres│   │ Redis │
   └────────┘   └───────┘
```

docker-compose servislari: `bot`, `tajweed`, `postgres`, `redis`.
`tajweed` servisi faqat ichki tarmoqda (tashqariga port ochilmaydi).

Repo strukturasi (taxminiy):

```
hifz-bot/
├── bot/
│   ├── main.py
│   ├── config.py
│   ├── handlers/        # start, today, review, recite, progress, settings, groups
│   ├── keyboards/
│   ├── services/        # srs.py, lesson.py, audio.py, tajweed_client.py, stats.py
│   ├── scheduler/
│   ├── db/              # models.py, repo.py, session.py
│   ├── locales/         # uz.json (keyin ru.json)
│   └── texts/tajweed_uz.py   # qoida nomlari va izoh shablonlari (o'zbekcha)
├── tajweed_service/
│   ├── app.py
│   ├── engine.py        # HisnLabs model wrapper
│   ├── Dockerfile
│   └── models/          # .onnx (git'ga qo'yilmaydi, build paytida yuklanadi)
├── scripts/
│   ├── import_quran.py  # matn + tarjima + juz/sahifa → DB
│   └── download_model.py
├── migrations/
├── tests/
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## 4. Ma'lumot manbalari

### 4.1 Qur'on matni
- **Tanzil.net** Uthmani matni (Hafs). Bir marta yuklab, `scripts/import_quran.py` orqali DB'ga import qilinadi.
- Tanzil litsenziyasi: matn **o'zgartirilmasdan** ishlatiladi va manba ko'rsatiladi (`/yordam` da "Matn manbasi: Tanzil.net").
- Juz, sahifa, hizb ma'lumotlari: Tanzil metadata yoki quran.com API.

### 4.2 Tarjima
- quran.com API v4 orqali **o'zbekcha tarjima** (Alouddin Mansur). Tarjima ID'sini kodga qattiq yozmaslik — `GET /resources/translations` dan `language_name=uzbek` bo'yicha topish.
- Import paytida bir marta yuklab, DB'da saqlanadi. Bot ishlash paytida tashqi API'ga bog'liq bo'lmasligi kerak.

### 4.3 Audio (qorilar)
- everyayah.com, har oyat alohida mp3: `https://everyayah.com/data/<Papka>/<SSS><AAA>.mp3` (masalan `Alafasy_128kbps/001001.mp3`).
- Boshlang'ich qorilar ro'yxati (papka nomlarini ishlatishdan oldin tekshirish kerak): Mishary Alafasy, Mahmud Xalil Husariy, Muhammad Siddiq Minshoviy (murattal), Abdulbosit (murattal).
- Kesh: birinchi yuborishda Telegram qaytargan `file_id` `audio_cache` jadvaliga yoziladi, keyingi safar fayl qayta yuklanmaydi.
- "Takror" audiosi (bir oyat ×N): ffmpeg bilan oyat N marta ketma-ket birlashtiriladi (oyatlar orasida 1 soniya pauza), natija ham `file_id` bilan keshlanadi (kalit: qori + oyat + N).

### 4.4 Tajvid modeli
- **HisnLabs Tajweed v2** — https://huggingface.co/HisnLabs/tajweed-v2 , kod: https://github.com/HisnLabs/tajweed (Apache-2.0).
- int8 ONNX (~23 MB), CPU'da ishlaydi.
- Kirish: 16 kHz mono audio, bitta oyat yoki ibora, **≤30 soniya**; `riwaya=0` (Hafs).
- Model qaysi oyat o'qilganini aniqlamaydi — **to'g'ri oyat matni beriladi** (bot qaysi oyat so'ralganini biladi).
- Natijani so'zma-so'z izohga aylantirish uchun repodagi rule engine (`imam.py`) ishlatiladi.
- Aniqlaydi: madd turlari va uzunligi (2/4/6 harakat), notekis madd, g'unna, ixfo, iqlob, idg'om, shadda, qalqala (ق ط ب ج د), noto'g'ri harf/harakat, tushib qolgan/qo'shilgan tovush, tashlab ketilgan so'z, vaqf shakllari.
- Cheklovlar (UX'da hisobga olinadi): to'g'ri o'qilgan so'zlarning ~4–9% iga ham izoh chiqishi mumkin; asosan katta yoshli erkak professional qorilar ovozida o'qitilgan; shovqin/musiqa doirasidan tashqari.

> ⚠️ Claude Code uchun: model API'si va `imam.py` interfeysini **kod yozishdan oldin repodan o'qib aniqlash** shart. Bu TZ'dagi tavsif umumiy, aniq funksiya nomlari repodan olinadi.

---

## 5. Ma'lumotlar bazasi sxemasi

```
users
  id (PK), tg_id (unique, bigint), first_name, username,
  lang ('uz'), timezone ('Asia/Tashkent'),
  reciter (str), daily_new_ayahs (int, default 3),
  reminder_time (time, default 06:00), start_surah (int),
  direction ('backward' = 114→1 / 'forward' = 1→114),
  show_translation (bool), show_transliteration (bool),
  repeat_count (int, default 5),       -- takror audiosi necha marta
  current_ayah_id (FK ayahs, keyingi yangi oyat),
  is_active (bool), created_at

surahs
  id (1..114), name_ar, name_uz, ayah_count, revelation_place

ayahs
  id (global 1..6236), surah_id, ayah_number,
  text_uthmani, text_simple (diakritiksiz, qidiruv uchun),
  translation_uz, juz, hizb, page,
  parts (jsonb, uzun oyatlar uchun vaqf belgilaridagi bo'laklar ro'yxati)

audio_cache
  reciter, ayah_id, repeat (int, 1 = oddiy), tg_file_id
  PK(reciter, ayah_id, repeat)

user_ayah                    -- SRS holati
  user_id, ayah_id, status ('learning' | 'review' | 'mastered'),
  interval_days, ease (float, default 2.5), due_date,
  reps, lapses, last_result ('good' | 'hard' | 'fail'),
  last_reviewed_at, first_learned_at
  PK(user_id, ayah_id), INDEX(user_id, due_date)

recitation_attempts
  id, user_id, ayah_id, part_index (null = butun oyat),
  created_at, duration_sec, score (0..100),
  words (jsonb: [{word, status, remarks:[{rule, msg_uz}]}]),
  rule_errors (jsonb: {rule: count}),     -- statistika uchun
  -- ovoz faylining o'zi SAQLANMAYDI

daily_log
  user_id, date, new_count, review_count, recite_count
  PK(user_id, date)

groups                         -- 3-bosqich
  id, name, owner_user_id, invite_code, created_at
group_members
  group_id, user_id, role ('teacher' | 'student'), joined_at
```

---

## 6. Funksional talablar

### 6.1 Onboarding (`/start`)
1. Salomlashish + qisqa tushuntirish + "bot ustoz o'rnini bosmaydi" eslatmasi.
2. Qaysi joydan boshlash: "30-pora (Naba'dan, orqadan oldinga)" / "Fotihadan" / "Sura tanlash".
3. Kunlik hajm: 1 / 3 / 5 / 10 oyat yoki "o'zim yozaman".
4. Qori tanlash (har birining 1 oyatlik namunasi bilan).
5. Eslatma vaqti (06:00 default) va vaqt zonasi (Asia/Tashkent default).
6. Tarjima / transliteratsiya ko'rsatilsinmi.
7. Yakun: "Birinchi darsni hozir boshlaymizmi?" tugmasi.

Barcha sozlamalar keyin `/sozlamalar` orqali o'zgartiriladi.

### 6.2 Kunlik dars (`/bugun`)
- Har kuni eslatma vaqtida bitta xabar: "Bugun: 3 ta yangi oyat + 12 ta takror. [Boshlash]".
- Tartib: **avval takror** (due bo'lganlar), keyin yangi dars.
- Yangi oyat kartasi:
  - arabcha matn (Uthmani), sura:oyat, sahifa/juz
  - tarjima (yoqilgan bo'lsa)
  - audio (tanlangan qori)
  - tugmalar: `🔁 Takror ×N` · `🎙 O'qib tekshirish` · `✅ Yodladim` · `➡️ Keyingisi`
- **Bog'lab yodlash**: kunlik yangi oyatlar tugagach, bot ularni birga eshittiradi (1–3 oyat birga audio) va "hammasini birga o'qib yuboring" deydi (har oyat alohida tekshiriladi yoki ≤30s bo'lsa bitta).
- `✅ Yodladim` → oyat `user_ayah` ga `learning` holatida, `due_date = ertaga` bilan qo'shiladi.
- Kunlik hajm bajarilmasa ham ertaga yangi dars **ustiga qo'shilmaydi** — kecha qolgan joydan davom etadi.

### 6.3 Takror — spaced repetition (`/takror`)
- Kartochka: oyat **boshi** (birinchi 2–3 so'z) ko'rsatiladi, qolgani yashirin.
- Foydalanuvchi yoddan aytadi, keyin:
  - `🎙 O'qib yuboring` (tavsiya etiladi) — natija avtomatik baholanadi, yoki
  - `👁 Ko'rsatish` → to'liq matn ochiladi → `✅ Bildim` / `🤏 Qiynaldim` / `❌ Adashdim`.
- Algoritm (soddalashtirilgan SM-2):
  - `good`: `interval = max(1, round(interval * ease))`, `ease += 0.05` (max 3.0)
  - `hard`: `interval = max(1, round(interval * 1.2))`, `ease -= 0.15` (min 1.3)
  - `fail`: `interval = 1`, `lapses += 1`, `ease -= 0.2` (min 1.3)
  - birinchi intervallar: 1 → 3 → 7 kun, keyin formula bo'yicha
  - `interval ≥ 60` bo'lsa status `mastered` (lekin takrordan chiqmaydi)
- Ovozli tekshiruvdan baho: `score ≥ 90` va tushib qolgan so'z yo'q → `good`; `70–89` → `hard`; `< 70` yoki so'z tushib qolgan → `fail`.
- Kunlik takror limiti (default 50); ortiqchasi ertaga suriladi, eng kechikkanlar birinchi.
- Algoritm `services/srs.py` da sof funksiya sifatida, to'liq unit-testlar bilan.

### 6.4 Ovozli tekshiruv — hifz + tajvid (`🎙` tugmasi yoki `/tekshir 2:255`)
Oqim:
1. Bot kutilayotgan oyatni (yoki oyat bo'lagini) FSM'da saqlaydi va "🎙 Ovozli xabar yuboring" deydi.
2. Foydalanuvchi voice (OGG/Opus) yuboradi. Davomiyligi > 30s bo'lsa → "Oyat uzun, bo'laklab o'qing" va oyat `parts` bo'yicha bo'laklarga bo'lib so'raladi.
3. Bot audioni yuklab oladi, `tajweed-service` ga `POST /analyze` (audio + `ayah_id` + `part_index`) yuboradi. Kutish paytida `typing`/"🔎 Tekshirilmoqda..." ko'rsatiladi.
4. Servis: ffmpeg → 16 kHz mono WAV → model → rule engine → JSON.
5. Bot natijani formatlaydi:

```
📖 Al-Baqara, 255 · Natija: 86/100

✅ ٱللَّهُ  ✅ لَآ  ✅ إِلَٰهَ  ⚠️ إِلَّا
   └ Madd: 2 harakat cho'zildi, 4–5 kerak edi (munfasil)
✅ هُوَ  ❌ ٱلْحَىُّ
   └ So'z tushib qoldi

Tajvid: 1 ta ehtimoliy xato · Hifz: 1 ta so'z tushib qolgan
[🔁 Qayta o'qish] [🔊 Qorini eshitish] [➡️ Keyingisi]
```

- Belgilar: ✅ to'g'ri · ⚠️ ehtimoliy tajvid xatosi · ❌ aniq xato (noto'g'ri harf/so'z, tushib qolgan so'z).
- Model yolg'on izoh berishi mumkinligi sababli tajvid izohlari **"ehtimol"** ohangida yoziladi; har natija ostida kichik eslatma: "Avtomatik tekshiruv xato qilishi mumkin, shubhali joyni qori audiosi bilan solishtiring."
- Qoida nomlari va izohlar **o'zbekcha** (`texts/tajweed_uz.py`): madd tabiiy/muttasil/munfasil/lozim/oriz/lin/badal, g'unna, ixfo, iqlob, idg'om, qalqala, shadda, vaqf va h.k. Har qoida uchun qisqa izoh + `ℹ️` tugmasi orqali 2–3 jumlali tushuntirish.
- Natija `recitation_attempts` ga yoziladi; ovoz fayli diskda **saqlanmaydi** (vaqtinchalik fayl qayta ishlangach o'chiriladi).
- Navbat: bir foydalanuvchidan bir vaqtda faqat 1 ta tahlil; servisda `asyncio.Semaphore` bilan parallel tahlillar soni cheklanadi (default 2).
- Servis ishlamasa: "Tekshiruv vaqtincha ishlamayapti" + qo'lda `Bildim/Adashdim` rejimiga o'tish.

### 6.5 Progress (`/progress`)
- Yodlangan oyatlar soni, foiz (joriy pora va butun Qur'on bo'yicha), suralar ro'yxati (✅ tugagan / 🟡 jarayonda).
- Streak (ketma-ket kunlar), eng uzun streak.
- Takror sog'lig'i: bugun due / kechikkan / mastered soni.
- **Tajvid statistikasi**: oxirgi 30 kunda eng ko'p uchragan 3 xato turi ("G'unnada ko'p adashyapsiz — 14 marta"), har biri uchun `🎯 Mashq` tugmasi (shu qoida uchragan, foydalanuvchi yodlagan oyatlardan 5 tasini beradi).
- Haftalik hisobot: har yakshanba kechqurun avtomatik xabar.

### 6.6 Sozlamalar (`/sozlamalar`)
Kunlik hajm, qori, eslatma vaqti, vaqt zonasi, tarjima/transliteratsiya, takror soni (×N), kunlik takror limiti, yo'nalish/boshlash joyi, "progressni nolga tushirish" (tasdiq bilan).

### 6.7 Erkin rejim
- `/sura` — sura tanlab ixtiyoriy oyatni ochish, eshitish, tekshirish.
- `/tekshir <sura>:<oyat>` — istalgan oyatni o'qib tekshirish (SRS'ga ta'sir qilmaydi).

### 6.8 Ustoz–shogird / guruh rejimi (3-bosqich)
- `/guruh_yarat` → invite link (`t.me/<bot>?start=g_<code>`).
- Ustoz ko'radi: har shogirdning streaki, yodlagan oyatlari, oxirgi 7 kun faolligi, ko'p uchraydigan tajvid xatolari.
- Ustoz shogirdga vazifa berishi mumkin ("ertaga Mulk 1–10").
- Shogird ustozga o'z o'qishini (voice) yuborishi mumkin — bot uni ustozga forward qiladi (ixtiyoriy, shogird roziligi bilan).

### 6.9 Eslatmalar
- Har foydalanuvchiga uning `reminder_time` + `timezone` bo'yicha kunlik xabar.
- Agar kun davomida hech narsa qilinmagan bo'lsa, kechki 21:00 da yumshoq eslatma ("Streak'ingiz 12 kun — bugun 1 ta takror ham yetadi").
- Botni bloklagan foydalanuvchi (`TelegramForbiddenError`) → `is_active = false`, eslatma yuborilmaydi.
- Telegram rate limitlariga rioya: ommaviy yuborish ~25 xabar/soniya.

---

## 7. Tajvid servisi API

```
POST /analyze
  multipart: audio (ogg/mp3/wav), ayah_id (int), part_index (int, optional), riwaya (int, default 0)
  200: {
    "ayah_id": 262, "part_index": null, "duration_sec": 14.2, "score": 86,
    "words": [
      {"index": 0, "text": "ٱللَّهُ", "status": "ok", "remarks": []},
      {"index": 3, "text": "إِلَّا", "status": "warning",
       "remarks": [{"rule": "madd_munfasil", "expected": 4, "got": 2, "raw": "<engine xabari>"}]},
      {"index": 5, "text": "ٱلْحَىُّ", "status": "missing", "remarks": []}
    ],
    "rule_errors": {"madd_munfasil": 1},
    "phonetic": "<modelning fonetik chiqishi, debug uchun>"
  }
  400: audio > 30s, bo'sh audio, noma'lum ayah_id
GET /health → {"status": "ok", "model": "tajweed-v2-int8"}
```

- Servis oyat matnini o'zining DB nusxasidan yoki bot yuborgan matndan oladi (ikkinchisi oddiyroq: bot `text` ham yuboradi).
- `score` formulasi: `100 * ok_words / total_words`, tajvid ogohlantirishi so'zga 0.5 hisoblanadi.
- Model `.onnx` fayli Docker build yoki birinchi ishga tushishda `scripts/download_model.py` orqali Hugging Face'dan yuklanadi.

---

## 8. Nofunksional talablar

- **Tezlik**: oddiy xabarlar < 1 s; ovozli tekshiruv ≤ 30s audio uchun < 5 s (CPU).
- **Ishonchlilik**: bot qayta ishga tushganda scheduler ishlari DB'dan tiklanadi; docker `restart: unless-stopped`.
- **Maxfiylik**: ovoz fayllari saqlanmaydi; faqat natija JSON. `/malumotlarimni_ochir` buyrug'i foydalanuvchining barcha ma'lumotlarini o'chiradi.
- **Loglar**: structured logging (JSON), xatolar admin'ga (`ADMIN_TG_ID`) Telegram orqali yuboriladi.
- **Admin**: `/admin_stats` (faqat ADMIN_TG_ID) — foydalanuvchilar soni, kunlik faol, tekshiruvlar soni, servis holati.
- **Backup**: Postgres uchun kunlik `pg_dump` (cron yoki alohida konteyner), 7 kunlik saqlash.
- **Lokalizatsiya**: barcha matnlar `locales/uz.json` da (lotin yozuvi); keyin `ru` qo'shish oson bo'lsin.
- **Kod sifati**: type hints, ruff toza, asosiy servislar (srs, lesson, formatlash, tajweed natijasini parse qilish) unit-testlar bilan.

---

## 9. Bosqichlar va qabul mezonlari

### 0-bosqich — Tajvid servisi sinovi (prototip)
- `tajweed_service` alohida ishga tushadi, `/analyze` ishlaydi.
- **Qabul**: everyayah'dan professional qori audiosi (masalan Fotiha 1–7, Husariy) berilganda deyarli barcha so'zlar ✅; ataylab so'z tashlab o'qilgan audio'da ❌ chiqadi; javob < 5 s.

### 1-bosqich — Yodlash yadrosi (MVP)
- Onboarding, kunlik dars, audio + takror ×N, `Yodladim`, SRS takror (qo'lda baholash), eslatmalar, `/progress` (asosiy), `/sozlamalar`.
- Qur'on import skripti (6236 oyat, 114 sura, o'zbekcha tarjima).
- **Qabul**: yangi foydalanuvchi 2 daqiqada sozlab birinchi darsni oladi; ertasi kuni eslatma keladi va kechagi oyatlar takrorga chiqadi; SRS unit-testlari o'tadi.

### 2-bosqich — Ovozli tekshiruv integratsiyasi
- `🎙` oqimi yangi dars, takror va `/tekshir` da; uzun oyatlarni bo'laklash; natija formatlash; ovozli baho → SRS; o'zbekcha qoida izohlari.
- **Qabul**: 6.4-banddagi namuna formatdagi javob; servis o'chiq bo'lsa bot qulamaydi.

### 3-bosqich — Statistika, mashqlar, guruhlar
- Tajvid statistikasi, `🎯 Mashq`, haftalik hisobot, ustoz–shogird rejimi, admin panel, backup.

---

## 10. Konfiguratsiya (`.env.example`)

```
BOT_TOKEN=
ADMIN_TG_ID=
DATABASE_URL=postgresql+asyncpg://hifz:hifz@postgres:5432/hifz
REDIS_URL=redis://redis:6379/0
TAJWEED_SERVICE_URL=http://tajweed:8000
TAJWEED_MAX_CONCURRENCY=2
DEFAULT_TIMEZONE=Asia/Tashkent
DEFAULT_RECITER=Alafasy_128kbps
LOG_LEVEL=INFO
```

---

## 11. Tashqi manbalar va litsenziyalar
- Qur'on matni: Tanzil.net (o'zgartirmasdan, manba ko'rsatiladi)
- Tarjima: quran.com API (Alouddin Mansur, o'zbekcha)
- Audio: everyayah.com
- Tajvid modeli: HisnLabs Tajweed v2, Apache-2.0
- README va `/yordam` da barcha manbalar ko'rsatiladi.
