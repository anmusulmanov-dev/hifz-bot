# Hifz — Qur'on yodlash va tajvid tekshirish Telegram boti

Telegram bot shaxsiy hifz murabbiyi vazifasini bajaradi:

- har kuni belgilangan hajmda **yangi dars** beradi: Uthmani matn, o'zbekcha tarjima, transliteratsiya va qori audiosi;
- yodlangan oyatlarni **oraliqli takror** (spaced repetition) bilan o'z vaqtida qayta so'raydi;
- foydalanuvchi yuborgan **ovozli xabarni** tekshiradi: tushib qolgan yoki adashgan so'zlar va tajvid xatolarini
  (madd, g'unna, ixfo, iqlob, idg'om, qalqala va h.k.) so'zma-so'z ko'rsatadi;
- progress, streak, tajvid statistikasi va haftalik hisobot yuritadi;
- **ustoz–shogird** guruhlari: shogirdlar holati, vazifa berish, o'qishni ustozga yuborish.

> ⚠️ Bot — mustaqil mashq uchun yordamchi vosita, **ustozning o'rnini bosmaydi**. Avtomatik tekshiruv xato qilishi
> mumkin: to'g'ri o'qilgan so'zlarning taxminan 4–9 foiziga ham izoh chiqishi mumkin.

## Mundarija

1. [Arxitektura](#arxitektura)
2. [Ubuntu serverga noldan o'rnatish](#ubuntu-serverga-noldan-ornatish) (Proxmox VM yoki AWS EC2)
3. [Qur'on ma'lumotlari va tajvid modeli](#quron-malumotlari-va-tajvid-modeli)
4. [Botni yangilash](#botni-yangilash)
5. [Backup va tiklash](#backup-va-tiklash)
6. [Bot buyruqlari](#bot-buyruqlari)
7. [Dasturchilar uchun](#dasturchilar-uchun)
8. [Manbalar va litsenziyalar](#manbalar-va-litsenziyalar)

## Arxitektura

```
┌───────────────┐  HTTP (ovoz + ayah_id)  ┌──────────────────────┐
│ bot (aiogram) │ ──────────────────────▶ │ tajweed (FastAPI +   │
│ + scheduler   │ ◀────────────────────── │ ONNX, HisnLabs v2)   │
└──────┬────────┘   JSON (so'zma-so'z)    └──────────────────────┘
       │
  ┌────┴─────┐  ┌───────┐  ┌─────────────────────┐
  │ Postgres │  │ Redis │  │ backup (pg_dump/kun)│
  └──────────┘  └───────┘  └─────────────────────┘
```

| Servis | Vazifasi |
|---|---|
| `bot` | aiogram 3, SQLAlchemy 2 (async) + Alembic, APScheduler (eslatmalar, haftalik hisobot) |
| `tajweed` | FastAPI + onnxruntime (CPU), HisnLabs Tajweed v2 int8 modeli (~23 MB). Tafsilotlar: [`tajweed_service/NOTES.md`](tajweed_service/NOTES.md) |
| `postgres` | PostgreSQL 16 |
| `redis` | Redis 7 (FSM holati) |
| `backup` | har kuni `pg_dump`, 7 kun saqlanadi |
| `webapp` | Telegram Mini App: FastAPI + statik frontend, faqat `127.0.0.1:8020` (Cloudflare Tunnel orqali) |

Hech bir servis tashqariga port ochmaydi: bot Telegram'ga o'zi ulanadi (long polling), qolganlari faqat ichki
`backend` tarmog'ida ishlaydi. Ovozli xabarlar faqat xotirada ishlanadi, diskka yozilmaydi; bazaga faqat natija
(JSON) saqlanadi.

## Ubuntu serverga noldan o'rnatish

### 1. Server

Ubuntu 22.04 yoki 24.04 LTS, kamida **2 vCPU, 4 GB RAM, 20 GB disk**. Ovozli tekshiruv bitta CPU yadrosida 30 soniyalik
audio uchun 1 soniyadan kam vaqt oladi.

**Proxmox VE (VM):**
1. Ubuntu Server ISO yuklab oling: Datacenter → Storage → ISO Images → Upload.
2. *Create VM*: OS — Ubuntu ISO; System — `q35`, *Qemu Agent* yoqilgan; Disk — 20+ GB (VirtIO SCSI);
   CPU — 2 yadro, type `host`; Memory — 4096 MB; Network — `vmbr0` (VirtIO).
3. O'rnatishda *OpenSSH server* ni belgilang. O'rnatgandan keyin: `sudo apt install -y qemu-guest-agent`.

**AWS EC2:**
1. *Launch instance*: AMI — Ubuntu Server 24.04 LTS; turi — `t3.medium` (2 vCPU, 4 GB) yoki `t3.small` + swap.
2. Storage — 20 GB gp3. Key pair yarating yoki tanlang.
3. Security group: kiruvchi faqat **SSH (22)**, imkon bo'lsa faqat o'z IP manzilingizdan. Boshqa port kerak emas.

### 2. Tizimni tayyorlash

```bash
ssh ubuntu@SERVER_IP
sudo apt update && sudo apt -y upgrade
sudo timedatectl set-timezone Asia/Tashkent
sudo ufw allow OpenSSH && sudo ufw --force enable    # kiruvchi faqat SSH
```

### 3. Docker

```bash
sudo apt install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
  https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update && sudo apt install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker $USER && newgrp docker
docker compose version
```

### 4. Loyiha va sozlamalar

```bash
git clone https://github.com/anmusulmanov-dev/hifz-bot.git ~/hifz-bot
cd ~/hifz-bot
cp .env.example .env
nano .env
```

`.env` da kamida quyidagilarni o'zgartiring:

| O'zgaruvchi | Qiymat |
|---|---|
| `BOT_TOKEN` | @BotFather dan olingan token |
| `ADMIN_TG_ID` | sizning Telegram ID'ingiz (xatolar shu yerga keladi, `/admin_stats`). @userinfobot orqali bilish mumkin |
| `POSTGRES_PASSWORD` | kuchli parol; `DATABASE_URL` dagi parolni ham shunga almashtiring |

Sirlar faqat `.env` da saqlanadi va git'ga tushmaydi (`.gitignore` da bor).

### 5. Ishga tushirish

```bash
docker compose up -d --build          # bot, tajweed, postgres, redis, backup
docker compose run --rm bot python -m scripts.import_quran   # Qur'on ma'lumotlari, bir marta (~2 daqiqa)
docker compose restart bot            # bot Qur'on keshini qayta yuklasin
docker compose ps                     # hammasi "Up", tajweed va postgres "healthy"
docker compose logs -f bot            # "Run polling for bot @..." chiqishi kerak
```

Birinchi `--build` da tajvid modeli Hugging Face'dan avtomatik yuklanadi. Migratsiyalar (`alembic upgrade head`)
bot har ishga tushganda o'zi qo'llanadi. Barcha servislarda `restart: unless-stopped` bor, shuning uchun server
qayta yuklanganda Docker ularni o'zi ko'taradi.

Telegram'da botga `/start` yozing — 6 ta savoldan keyin birinchi dars boshlanadi.

## Qur'on ma'lumotlari va tajvid modeli

**Qur'on importi** (`scripts/import_quran.py`) — bir marta bajariladi. Qayta ishga tushirish xavfsiz (upsert):

```bash
docker compose run --rm bot python -m scripts.import_quran
docker compose run --rm bot python -m scripts.import_quran --no-translit   # transliteratsiyasiz, tezroq
```

Skript nimalarni yuklaydi:
- **Tanzil.net:** Uthmani matni (vaqf belgilari bilan, o'zgartirilmasdan), simple-clean matni va `quran-data.xml`
  (suralar, pora, hizb, sahifa).
- **quran.com API v4:** o'zbekcha tarjimalar. ID'lar kodga yozilmagan, `/resources/translations` dan `uzbek` tili
  bo'yicha topiladi: lotin — Muhammad Sodiq Muhammad Yusuf, kirill — Alouddin Mansur. `api.quran.com` ochilmasa,
  rasmiy CDN nusxasi `api.qurancdn.com` ishlatiladi.
- **Transliteratsiya:** `quran-transcript` fonetik skriptidan o'zbek lotin yozuviga o'giriladi.
- Uzun oyatlar vaqf belgilari bo'yicha bo'laklarga ajratiladi (30 soniyadan uzun ovoz uchun).

Bot ishlash paytida tashqi Qur'on API'lariga bog'liq emas. Audio har safar everyayah.com'dan olinadi, Telegram
`file_id` si esa keshlanadi.

**Tajvid modeli** tajweed image yig'ilayotganda avtomatik yuklanadi. Revision `scripts/download_model.py` da qattiq
belgilangan. Qo'lda yuklash (masalan konteynersiz ishlatish uchun):

```bash
pip install huggingface_hub
python scripts/download_model.py --dest tajweed_service/models
```

Modelni tekshirish (professional qori audiosi bilan, natija ~1 daqiqada):

```bash
docker compose exec tajweed python scripts/stage0_check.py --reciter Husary_128kbps
docker compose run --rm bot python -m scripts.stage2_check
```

## Telegram Mini App

`webapp` servisi (FastAPI + oddiy JS) bot bilan bir xil bazadan foydalanadi: musʼhaf (604 sahifa, tajvid ranglari,
shrift oʻlchami), bugungi dars, oyat/sahifa/butun surani tinglash, brauzerda yozib tekshirish, progress grafiklari,
ustoz paneli va sozlamalar. Har soʻrov Telegram `initData` imzosi bilan tekshiriladi (`webapp/auth.py`).

Servis faqat serverning oʻzida (`127.0.0.1:8020`) tinglaydi; tashqariga **Cloudflare Tunnel** orqali chiqadi:

1. Domenni Cloudflare'ga qoʻshing (Add a site) va registratorda NS yozuvlarini Cloudflare bergan ikkita serverga
   almashtiring. Cloudflare mavjud DNS yozuvlarini (sayt, pochta MX/SPF) oʻzi koʻchiradi — tekshirib chiqing.
2. Zero Trust → Networks → Tunnels → serverdagi tunnel → **Public Hostname** qoʻshing:
   `hifz.<domen>` → `HTTP` → `localhost:8020`.
3. `.env` ga `WEBAPP_URL=https://hifz.<domen>` yozing va `docker compose up -d bot webapp`.
   Bot chat pastidagi menyu tugmasini («📱 Ilova») oʻzi qoʻyadi.
4. Ixtiyoriy: @BotFather → `/newapp` bilan `t.me/<bot>/app` koʻrinishidagi havola.

## Hifz usullari va qoʻshimcha funksiyalar

- **Sabaq – sabqi – manzil.** Sabaq — kunlik yangi dars. Sabqi — oxirgi N kunda yodlanganlar har kuni bir marta
  (Sozlamalar → Sabqi, standart 7 kun). Manzil — eski yod kuniga M sahifadan aylanib turadi (standart oʻchiq).
- **Imtihon** (`/imtihon`, Mini App → Progress → 🎓): tasodifiy oyat, oldingi oyat oxiri koʻrsatiladi, javob ovoz bilan
  tekshiriladi. Ustoz «Imtihon» turidagi vazifa bera oladi — natijalar guruh panelida.
- **Oʻxshash oyatlar (mutashobihot).** Qurʼon importidan keyin bir marta hisoblanadi:
  `docker compose run --rm bot python -m scripts.build_similar` (≈1 soniya).
- **Ustozga yuborilgan oʻqishlar.** Shogird oʻzi bosgandagina yuboriladi; ustoz Mini App'da tinglab, baho va izoh
  qoldiradi. Ovoz 30 kundan keyin avtomatik oʻchiriladi (natija qoladi).
- **Yutuqlar, manzil aylanishlari, guruh ichidagi haftalik reyting.**
- **Soʻzma-soʻz yoritish** (Mini App): quran.com soʻz vaqtlari mavjud 10 ta qori uchun.
- **Monitoring.** Bot har daqiqada tajvid servisi va Mini App'ni tekshiradi; Mini App esa botni (Redis'dagi yurak
  urishi orqali). 3 daqiqa javob boʻlmasa yoki tiklansa — `ADMIN_TG_ID` ga xabar.

## Botni yangilash

```bash
cd ~/hifz-bot
docker compose exec backup sh /scripts/backup.sh   # yangilashdan oldin qo'shimcha backup
git pull
docker compose up -d --build                       # o'zgargan image'lar qayta yig'iladi, migratsiyalar avtomatik
docker compose logs --tail 50 bot
docker image prune -f                              # eski image'larni tozalash
```

Tajvid modelini yangilash: `scripts/download_model.py` dagi `REVISION` ni o'zgartiring, `tajweed_service/NOTES.md`
dagi interfeysni yangi versiya bilan solishtiring, so'ng `docker compose build --no-cache tajweed && docker compose up -d tajweed`.
Keyin modelni tekshirish buyrug'ini ishga tushiring.

## Backup va tiklash

`backup` konteyneri har kuni soat **03:30** da (`DEFAULT_TIMEZONE` bo'yicha) `pg_dump` qiladi. Fayllar
`./backups/hifz_YYYYmmdd_HHMMSS.dump` ga yoziladi va `BACKUP_KEEP_DAYS` (standart 7) kundan eskilari o'chiriladi.

```bash
docker compose exec backup sh /scripts/backup.sh   # qo'lda backup
ls -lh backups/
docker compose logs backup                         # kunlik backup jurnali
```

**Serverdan tashqariga nusxa** — bir xil diskdagi backup diskning o'zini himoya qilmaydi:

```bash
# o'z kompyuteringizdan:
rsync -avz ubuntu@SERVER_IP:~/hifz-bot/backups/ ./hifz-backups/
# yoki serverdan S3 ga (aws cli sozlangan bo'lsa), crontab orqali har kuni:
aws s3 sync ~/hifz-bot/backups s3://MENING-BUCKETIM/hifz-backups --storage-class STANDARD_IA
```

Proxmox'da bunga qo'shimcha ravishda VM'ning o'zini *Datacenter → Backup* orqali muntazam zaxiralash tavsiya etiladi.

**Tiklash:**

```bash
docker compose stop bot
docker compose exec -T backup sh -c 'pg_restore -h postgres -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --clean --if-exists --no-owner /backups/hifz_20261202_033000.dump'
docker compose start bot
```

## Bot buyruqlari

| Buyruq | Vazifasi |
|---|---|
| `/start` | sozlash (boshlash joyi, kunlik hajm, qori, eslatma vaqti, vaqt zonasi, tarjima) |
| `/bugun` | bugungi dars: avval takror, keyin yangi oyatlar, oxirida bog'lab yodlash |
| `/takror` | faqat takrorlar (oyat boshi ko'rsatiladi; 🎙 ovozli baho yoki qo'lda baho) |
| `/tekshir 2:255` | istalgan oyatni o'qib tekshirish (takrorga ta'sir qilmaydi) |
| `/sura` | sura va oyatni ochish, eshitish, tekshirish |
| `/progress` | yodlanganlar, streak, takror holati, tajvid statistikasi, 🎯 Mashq |
| `/sozlamalar` | barcha sozlamalar, progressni nolga tushirish |
| `/guruh_yarat`, `/guruhlarim` | ustoz: guruh, taklif havolasi, shogirdlar holati, vazifa berish |
| `/vazifalar` | shogird: ustoz bergan vazifalar |
| `/yordam` | yordam va manbalar |
| `/malumotlarimni_ochir` | foydalanuvchining barcha ma'lumotlarini o'chirish |
| `/admin_stats` | faqat `ADMIN_TG_ID`: foydalanuvchilar, faollik, tekshiruvlar, servis holati |

Eslatmalar: har kuni tanlangan vaqtda ertalabki xabar keladi. Kun davomida mashq bo'lmasa, 21:00 da yumshoq eslatma
yuboriladi. Har yakshanba 20:00 da haftalik hisobot keladi. Botni bloklagan foydalanuvchiga eslatma yuborilmaydi.

## Dasturchilar uchun

```
bot/                 aiogram bot: handlers/, services/ (sof funksiyalar), db/, scheduler/, locales/uz.json, texts/
tajweed_service/     FastAPI + ONNX tajvid servisi, NOTES.md — model va imam.py interfeysi
scripts/             import_quran.py, download_model.py, backup.sh, stage0/2_check.py (qabul tekshiruvlari)
migrations/          Alembic
tests/               pytest (unit + PostgreSQL integratsion + aiogram end-to-end)
```

Testlar va lint (Python 3.12 konteynerida, PostgreSQL ishlab turgan bo'lishi kerak):

```bash
docker compose exec postgres psql -U hifz -c "create database hifz_test"   # bir marta
docker compose run --rm --no-deps -u root -v "$PWD:/app" \
  -e TEST_DATABASE_URL=postgresql+asyncpg://hifz:hifz@postgres:5432/hifz_test \
  bot sh -c "pip install -q -r requirements-dev.txt && ruff check . && pytest -q"
```

`TEST_DATABASE_URL` berilmasa, integratsion testlar o'tkazib yuboriladi. Test bazasi har testda qayta yaratiladi —
uni asosiy bazaga yo'naltirmang.

Barcha matnlar `bot/locales/uz.json` da, tajvid qoidalari esa `bot/texts/tajweed_uz.py` da. Yangi til qo'shish uchun
`bot/locales/ru.json` yarating va `users.lang` ga qarab `t(key, lang)` chaqiring.

## Manbalar va litsenziyalar

| Manba | Foydalanish | Litsenziya / shartlar |
|---|---|---|
| [Tanzil.net](https://tanzil.net) — Qur'on matni (Uthmani, simple-clean), metadata | matn **o'zgartirilmasdan** saqlanadi va ko'rsatiladi; `/yordam` da manba va havola keltirilgan | Creative Commons Attribution 3.0; o'zgartirish taqiqlanadi, manba ko'rsatilishi shart |
| [quran.com API v4](https://api-docs.quran.com) — o'zbekcha tarjimalar: Muhammad Sodiq Muhammad Yusuf (lotin), Alouddin Mansur (kirill) | import paytida bir marta yuklanadi; izoh belgilari (`<sup>`) olib tashlanadi | quran.com foydalanish shartlari; tarjimalar mualliflariga tegishli |
| [everyayah.com](https://everyayah.com) — qorilar audiosi (Alafasy, Husariy, Minshoviy, Abdulbosit) | har oyat mp3; Telegram `file_id` keshlanadi | everyayah.com shartlari; audio qorilarga tegishli |
| [HisnLabs Tajweed v2](https://huggingface.co/Hisnlabs/tajweed-v2) ([kod](https://github.com/HisnLabs/tajweed)) — model va `imam.py` rule engine | tajvid servisi | Apache-2.0 |
| [tarteel-ai/whisper-base-ar-quran](https://huggingface.co/tarteel-ai/whisper-base-ar-quran) — modelning asosi | HisnLabs orqali | Apache-2.0 |
| [obadx/muaalem-model-v3_2](https://huggingface.co/obadx/muaalem-model-v3_2) — o'qituvchi model (distillyatsiya) | HisnLabs orqali | MIT |
| [quran.com](https://quran.com) — soʻz vaqtlari (segments) va tajvid belgilari | Mini App | quran.com foydalanish shartlari |
| [quran-transcript](https://github.com/obadx/quran-transcript) — fonetizator | tajvid servisi, transliteratsiya | MIT |
| aiogram, SQLAlchemy, Alembic, FastAPI, onnxruntime, APScheduler, httpx, pydantic | kutubxonalar | MIT / Apache-2.0 / BSD |

Ushbu repodagi kod — [Apache License 2.0](LICENSE).

Amiri Quran shrifti — SIL Open Font License 1.1 (`bot/assets/fonts/OFL.txt`). To'liq sura audiosi — mp3quran.net.
