# HisnLabs Tajweed v2 — interfeys bo'yicha eslatmalar

Manbalar: https://github.com/HisnLabs/tajweed (kod) · https://huggingface.co/Hisnlabs/tajweed-v2 (og'irliklar),
Apache-2.0. Hugging Face'dagi repo nomi `Hisnlabs/tajweed-v2` (`HisnLabs/...` unga yo'naltiriladi).
Qattiq belgilangan reviziya: `b3b0503d32b4d9a8a0447880b4564fd3e9d69c15` (2026-11-06), qarang `scripts/download_model.py`.

## Fayllar (HF repo)

| Fayl | Kerakmi | Izoh |
|---|---|---|
| `onnx/model-int8.onnx` | ha | 22.6 MB, faqat fonema boshi (sifat boshlari yo'q) |
| `config.json` | ha | `phonemes` (42 belgi, CTC indeksi = ro'yxat indeksi + 1), `riwayat` = `["hafs", "warsh"]` |
| `imam.py` | ha | rule engine. pip paketi emas, build paytida yuklanadi va `sys.path` ga qo'shiladi |
| `inference.py` | yo'q | `hear()` mantig'i `engine.py` ga ko'chirilgan (sessiya bir marta yuklanadi) |
| `warsh.py`, `modeling.py`, `model.safetensors` | yo'q | Warsh va PyTorch uchun |

## Model (ONNX)

- Kirish `mel`: float32 `[1, 80, frames]` — Whisper 80-bin log-mel (`faster_whisper.feature_extractor.FeatureExtractor(feature_size=80)`,
  `padding=0`), audio haqiqiy uzunlikda, frames juft son va ≤ 3000 (= 30 s).
- Kirish `riwaya`: int64 `[1]`, 0 = Hafs, 1 = Warsh.
- Chiqish `logprobs`: float32 `[1, frames, 43]`, 20 ms kadr; 0 = CTC blank.
- Audio oldidan va keyidan 0.4 s jimlik qo'shiladi (`LEAD`), o'qitish kliplari shunday.
- Dekodlash: argmax → takrorlarni yig'ish → blank'ni tashlash. Har belgi uchun ehtimollik `exp(logprob)` va vaqt
  `(t + 0.5) * step - LEAD`; oxirida oxirgi belgining tugash vaqti qo'shiladi (`times` uzunligi = belgilar + 1).
- Chiqish — "Quran phonetic script" (quran-transcript): cho'ziq unli har harakat uchun bir marta yoziladi
  (`ۦۦ` = 2 harakat), `ں` ixfo, `۾` iqlob, `ڇ` qalqala.

## Rule engine (`imam.py`)

```python
from quran_transcript import Aya
words = Aya(surah, ayah).get().uthmani.split(" ")          # Uthmani matn, vaqf belgilarisiz
ref = imam.recited(words, heard, riwaya="hafs")             # qori qayerda to'xtab, qayerdan boshlaganini topadi
out = imam.listen(ref, heard, heard_probs=probs, heard_times=times,
                  min_prob=0.3, min_prob_jali=0.7, langs=("en",))
```

- `recited()` — `Ref(words, phonemes, spans, units, ..., index, ends, ...)`. Qori to'xtab, bir necha so'z orqadan
  qayta boshlasa (ibtido), so'zlar **takrorlanadi**; `ref.index[k]` — asl so'z indeksi.
- `listen()` har `ref.words` uchun: `{'word', 'index', 'stop', 'ok', 'notes': [...], 'madd': [...]}`.
  - note: `{'rule', 'severity': 'jali'|'khafi', 'expected', 'heard', 'pos', 'msg': {lang: matn}}`.
  - `madd`: har madd (tabiiydan tashqari) qanday eshitilgani: `{'rule', 'heard': 2|4|6, 'name'}`.
- `min_prob` / `min_prob_jali` — model ishonchi past bo'lgan izohlar tashlanadi (repodagi qiymatlar: 0.3 / 0.7).
- `msg` faqat ar/en/fr; o'zbekcha matnlar botda `rule` + `kind` + `expected` + `got` dan yasaladi.

### Qoida nomlari → servis kalitlari (`parse.py`)

| imam.py | servis | severity | kind |
|---|---|---|---|
| `NormalMaddRule` | `madd_tabiiy` | khafi / jali (tushgan) | short · long · missing |
| `MonfaselMaddRule` | `madd_munfasil` | khafi | short · long · missing · uneven |
| `MottaselMaddRule`, `MottaselMaddPauseRule` | `madd_muttasil`, `madd_muttasil_waqf` | khafi | 〃 |
| `LazemMaddRule`, `AaredMaddRule`, `LeenMaddRule` | `madd_lozim`, `madd_oriz`, `madd_lin` | khafi | 〃 |
| `BadalMadd`, `LeenHamzaMadd` | `madd_badal`, `madd_lin_hamza` | khafi | 〃 |
| `<Madd>:uneven` | asosiy madd kaliti | khafi | uneven (bir xil madd turli uzunlikda) |
| `ghunnah` | `gunna` | khafi | short |
| `ikhfa` | `ikhfo` | khafi | izhar · short |
| `iqlab` | `iqlob` | khafi | missed |
| `idgham`, `idgham_ghunnah` | `idgom` | khafi | missed · short |
| `qalqalah` | `qalqala` | khafi | missing |
| `shadda` | `shadda` | jali | missing |
| `vowel` | `harakat` | jali | wrong |
| `letter` | `harf` | jali | wrong |
| `dropped`, `added` | `tushgan_tovush`, `ortiqcha_tovush` | jali | wrong |
| `madd_added` | `ortiqcha_madd` | khafi | wrong |
| `word` | `soz_tushgan` | jali | missing |

So'z holati: `word` → `missing`; jali → `error` (❌); faqat khafi → `warning` (⚠️); izohsiz → `ok` (✅).
Ball: `100 * (ok + 0.5 * warning) / so'zlar` (TZ 7).

## Bizning qo'shimchalar (sinovda topilgan)

1. **Tushib qolgan so'z.** Engine so'zni faqat uning tovushlarining < 1/4 qismi eshitilganda tushgan deydi. Ketma-ket
   ikki so'z tashlanganda qo'shni so'zdan 2–3 tovush "yopishib" qoladi va so'z ✅ ko'rinadi (Alafasy, 1:2+1:4 audiosi,
   1:3 matni: `ٱلرَّحِيمِ` ← `ۦۦن`). `parse.refine()` undoshlar skeletini solishtiradi: o'xshashlik < 0.5 bo'lsa → missing.
   Buning uchun `imam._boundaries()` (ichki funksiya) chaqiriladi — reviziya qattiq belgilangani shu sababli ham muhim.
2. **Qo'shni so'zga o'tgan "tovush tushdi".** Bir necha so'zni qamragan o'chirish birinchi so'zga yoziladi; so'zning
   o'z qismida undosh bo'lmasa yoki so'zning o'zi deyarli to'liq eshitilgan bo'lsa (undoshlar ≥ 0.75) izoh olib
   tashlanadi. (2-bosqich: Telegram'ga xos OGG/Opus ovozda `ٱلْعَـٰلَمِينَ` ning oxirgi ن si ham tushgan 1:3 so'zlari
   bilan bitta izohga tushardi.)
3. **Takror (ibtido).** Bir indeksdagi bir nechta yozuvdan eng yaxshisi olinadi (o'zi tuzatgan so'z xato emas).

## Matn manbai va so'rov parametrlari

Servis so'zlarni `quran_transcript.Aya(s, a).get().uthmani` dan oladi (engine fonetizatori aynan shu imloni kutadi).
Tanzil Uthmani (botdagi matn) bilan so'zlar soni 6236 oyatning barchasida bir xil (2–114 suralar 1-oyatidagi Tanzil
qo'shgan basmala chiqarib tashlansa) — 1-bosqichda import paytida tekshirilgan. Shuning uchun bot so'z *indekslarini*
yuboradi, matnni emas:

- `word_start`, `word_end` — oyat bo'lagi (`[start, end)`, bitta oyat), natijada indekslar butun oyat bo'yicha;
- `ayah_to` — `ayah_id..ayah_to` oyatlarini bitta ovozda tekshirish (bog'lab yodlash, ko'pi bilan 10 oyat);
  har so'zda `ayah_id` va oyat ichidagi `index` qaytadi.

Botda so'zlar ko'rsatilganda Tanzil matni (`ayahs.words`) shu indekslar bo'yicha olinadi.

## Bog'liqliklar

`onnxruntime` ≥ 1.2x kerak: 1.20.1 da `ConvInteger(10)` (int8 conv) yo'q va model yuklanmaydi; 1.31.1 ishlaydi.
`quran-transcript==0.7.1` `levenshtein>=0.27.1` talab qiladi.

## O'lchovlar (0-bosqich, CPU, Docker, 2 thread)

| Qori (everyayah) | Fotiha 1–7 ✅ | 2 so'z tashlab o'qish | Eng sekin javob |
|---|---|---|---|
| Husary_128kbps | 29/29 | ikkalasi ❌ missing | 0.35 s |
| Alafasy_128kbps | 29/29 | ikkalasi ❌ missing | 0.35 s |
| Minshawy_Murattal_128kbps | 28/29 (1:7 `ٱلْمَغْضُوبِ`: soxta "ortiqcha ر") | ikkalasi ❌ missing | 0.33 s |
| Abdul_Basit_Murattal_192kbps | 29/29 | ikkalasi ❌ missing | 0.32 s |

Qayta ishga tushirish: `docker compose exec tajweed python scripts/stage0_check.py --reciter Husary_128kbps`.

## Cheklovlar (UX'da hisobga olinadi)

- To'g'ri o'qilgan so'zlarning ~4–9% iga izoh chiqishi mumkin → tajvid izohlari "ehtimol" ohangida.
- Asosan katta yoshli erkak professional qorilar ovozi; ayol/bola ovozlari kam. Shovqin, musiqa — doiradan tashqari.
- Madd 4 va 6 farqi vaqt bo'yicha o'lchanadi; notekis sur'at (to'xtash, nafas) xato berishi mumkin.
- Faqat Hafs (`riwaya=0`); Warsh uchun Warsh mushaf matni kerak — servis 400 `riwaya_unsupported` qaytaradi.
