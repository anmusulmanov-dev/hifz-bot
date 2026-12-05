/* Hifz — Telegram Mini App (build bosqichisiz, oddiy JS). */
"use strict";

const tg = window.Telegram && window.Telegram.WebApp;
const $ = (sel, el = document) => el.querySelector(sel);
const view = $("#view");
const player = $("#player");
const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩";
const arNum = (n) => String(n).replace(/\d/g, (d) => AR_DIGITS[d]);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const BISMILLAH = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ";
const RULE_LEGEND = [
  ["--tj-lozim", "6 harakat choʻzish lozim"], ["--tj-joiz", "2, 4, 6 harakat choʻzish joiz"],
  ["--tj-vojib", "4–5 harakat choʻzish vojib"], ["--tj-tabiiy", "2 harakat choʻziladi"],
  ["--tj-gunna", "Ixfo va gʻunna oʻrinlari (2 harakat)"], ["--tj-grey", "Idgʻom oʻrinlari va oʻqilmaydigan harflar"],
  ["--tj-tafxim", "Tafxim — yoʻgʻon oʻqiladigan harflar"], ["--tj-qalqala", "Qalqala — tebratib oʻqiladigan harflar"],
];
const legendHTML = () => `<div class="legend">${RULE_LEGEND.map(([v, n]) => `<span><i style="background:var(${v})"></i>${n}</span>`).join("")}</div>`;

let ME = null;
const prefs = Object.assign({ size: 30, colors: true, rate: 1 }, JSON.parse(localStorage.getItem("hifz.prefs") || "{}"));
function savePrefs() { localStorage.setItem("hifz.prefs", JSON.stringify(prefs)); applyPrefs(); }
function applyPrefs() {
  document.documentElement.style.setProperty("--ar-size", prefs.size + "px");
  document.documentElement.classList.toggle("plain", !prefs.colors);
}

// ── API ──
let routeSeq = 0; // sahifa almashganda eski sahifaning kechikkan javobi yangisini bosib ketmasin
async function api(path, opts = {}) {
  const seq = routeSeq;
  const headers = Object.assign({ "X-Telegram-Init-Data": tg ? tg.initData : "" }, opts.headers || {});
  let body = opts.body;
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const r = await fetch(path, { method: opts.method || (body ? "POST" : "GET"), headers, body });
  if (seq !== routeSeq && !opts.method && !body) { const e = new Error("stale"); e.stale = true; throw e; }
  if (!r.ok) {
    let detail = r.status;
    try { detail = (await r.json()).detail; } catch (_) { /* */ }
    const err = new Error(String(detail)); err.status = r.status; err.detail = detail; throw err;
  }
  return r.json();
}

function toast(msg, ms = 2400) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
function haptic(kind = "light") { try { tg && tg.HapticFeedback.impactOccurred(kind); } catch (_) { /* */ } }
function sheet(html) {
  const s = $("#sheet");
  if (!html) { s.hidden = true; s.innerHTML = ""; return s; }
  s.innerHTML = `<button class="close" data-act="close">×</button>${html}`; s.hidden = false; return s;
}
document.addEventListener("click", (e) => { if (e.target.closest("[data-act=close]")) sheet(null); });

// ── Oyat ko'rinishi ──
function ayahHTML(a, opts = {}) {
  const extra = [];
  if (opts.details !== false) {
    if (a.translit) extra.push(`<div class="translit muted">${esc(a.translit)}</div>`);
    if (a.translation) extra.push(`<div class="translation">${esc(a.translation)}</div>`);
  }
  return `<div class="ar"><span class="ayah${a.learned ? " learned" : ""}" data-ayah="${a.id}">${a.html} <span class="end">﴿${arNum(a.number)}﴾</span></span></div>${extra.join("")}`;
}
const title = (a) => `${esc(a.surah_name)}, ${a.number}`;

// ── Audio (so'zma-so'z yoritish bilan) ──
const audio = { queue: [], i: 0, repeat: 1, left: 0, onAyah: null, segs: null, words: [] };
const TIMINGS = {};
async function timingsFor(surah) {
  if (!ME || !ME.word_timings) return null;
  const k = `${ME.reciter}:${surah}`;
  if (!(k in TIMINGS)) {
    try { const r = await api(`/api/timings/${surah}`); TIMINGS[k] = r.supported ? r.ayahs : null; }
    catch (_) { return null; }
  }
  return TIMINGS[k];
}
async function playList(items, { repeat = 1, onAyah = null } = {}) {
  stopAudio();
  const maps = {};
  for (const s of new Set(items.map((a) => a.surah))) maps[s] = await timingsFor(s);
  audio.queue = items.map((a) => {
    const tm = maps[a.surah] && maps[a.surah][a.number];
    return tm ? Object.assign({}, a, { audio: tm.audio, segments: tm.segments }) : a;
  });
  audio.i = 0; audio.repeat = repeat; audio.left = repeat; audio.onAyah = onAyah; playCurrent();
}
function clearHl() { document.querySelectorAll(".w.hl").forEach((w) => w.classList.remove("hl")); }
function playCurrent() {
  document.querySelectorAll(".ayah.playing").forEach((el) => el.classList.remove("playing"));
  clearHl();
  const it = audio.queue[audio.i];
  if (!it) { stopAudio(); return; }
  const els = document.querySelectorAll(`.ayah[data-ayah="${it.id}"]`);
  els.forEach((el) => el.classList.add("playing"));
  if (els[0]) els[0].scrollIntoView({ block: "center", behavior: "smooth" });
  audio.segs = it.segments || null;
  audio.words = [...els].map((el) => el.querySelectorAll(".w"));
  if (audio.onAyah) audio.onAyah(it);
  player.src = it.audio; applyRate(); player.play().catch(() => toast("Audio ochilmadi"));
}
player.addEventListener("timeupdate", () => {
  if (!audio.segs || !audio.words.length) return;
  const t = player.currentTime * 1000;
  const seg = audio.segs.find((g) => g[1] <= t && t < g[2]);
  const pos = seg ? seg[0] : 0;
  audio.words.forEach((ws) => ws.forEach((w, k) => w.classList.toggle("hl", k === pos - 1)));
});
player.addEventListener("ended", () => {
  if (!audio.queue.length) return;
  clearHl();
  audio.left -= 1;
  if (audio.left > 0) { setTimeout(() => player.play(), 700); return; }
  audio.left = audio.repeat; audio.i += 1;
  if (audio.i < audio.queue.length) setTimeout(playCurrent, 300); else stopAudio();
});
function stopAudio() {
  player.pause(); audio.queue = []; audio.segs = null; audio.words = [];
  document.querySelectorAll(".ayah.playing").forEach((el) => el.classList.remove("playing"));
  clearHl();
}
function showAch(list) {
  (list || []).forEach((a, k) => setTimeout(() => { toast(`🏅 ${a.icon} ${a.title}`, 3500); haptic("medium"); }, k * 3600));
}
function playUrl(url) { stopAudio(); player.src = url; applyRate(); player.play().catch(() => toast("Audio ochilmadi")); }
const RATES = [0.5, 0.75, 1, 1.25, 1.5];
function applyRate() { player.preservesPitch = true; player.playbackRate = prefs.rate || 1; }
player.addEventListener("loadedmetadata", applyRate);
function rateChip() {
  const b = document.createElement("span"); b.className = "chip"; b.textContent = `${prefs.rate}×`; b.title = "Eshitish tezligi";
  b.onclick = () => { prefs.rate = RATES[(RATES.indexOf(prefs.rate) + 1) % RATES.length]; savePrefs(); applyRate(); b.textContent = `${prefs.rate}×`; toast(`Tezlik: ${prefs.rate}×`); };
  return b;
}

// ── Ovoz yozish va tekshirish ──
const REC_MAX = 30;
const REC_MAX_LONG = 15 * 60; // bir necha oyat / butun sura
function canRecord() { return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder); }

function mmss(sec) { return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`; }

async function recordAndCheck(container, a, { part = null, review = false, onDone = null, long = null } = {}) {
  if (!canRecord()) {
    container.innerHTML = `<div class="card small">Bu qurilmada ilova ichida ovoz yozib boʻlmaydi. Botga oyatni <b>ovozli xabar</b> qilib yuboring: <code>/tekshir ${a.surah}:${a.number}</code></div>`;
    return;
  }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (_) {
    container.innerHTML = `<div class="card small">Mikrofonga ruxsat berilmadi. Telegram sozlamalarida ruxsat bering yoki botga ovozli xabar yuboring.</div>`;
    return;
  }
  const rec = new MediaRecorder(stream);
  const chunks = [];
  let sec = 0;
  rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  const max = long ? REC_MAX_LONG : REC_MAX;
  const fmt = long ? mmss : (x) => x;
  container.innerHTML = `<div class="card rec"><span class="dot"></span><span>Oʻqing… <b class="t">${fmt(0)}</b> / ${long ? mmss(max) : max + " s"}</span><button class="btn" data-stop>⏹ Tugatish</button></div>`;
  const timer = setInterval(() => { sec += 1; $(".t", container).textContent = fmt(sec); if (sec >= max) rec.stop(); }, 1000);
  $("[data-stop]", container).onclick = () => rec.state === "recording" && rec.stop();
  rec.onstop = async () => {
    clearInterval(timer); stream.getTracks().forEach((t) => t.stop());
    if (sec < 1) { container.innerHTML = ""; toast("Juda qisqa"); return; }
    container.innerHTML = long
      ? `<div class="card muted">🔎 Tekshirilmoqda… ${sec > 90 ? "uzun oʻqish — bir-ikki daqiqa kuting" : ""}</div>`
      : `<div class="card muted">🔎 Tekshirilmoqda…</div>`;
    const type = rec.mimeType || "audio/webm";
    const blob = new Blob(chunks, { type });
    const fname = type.includes("mp4") ? "rec.m4a" : "rec.webm";
    const fd = new FormData();
    fd.append("audio", blob, fname);
    fd.append("ayah_id", a.id);
    if (part) { fd.append("word_start", part[0]); fd.append("word_end", part[1]); fd.append("part_index", part[2]); }
    if (review) fd.append("review", "true");
    if (long) { fd.append("to_number", long.to || 0); if (long.whole) fd.append("whole", "true"); }
    try {
      if (long) {
        const res = await api("/api/recite_long", { body: fd });
        container.innerHTML = longResultHTML(res);
        showAch(res.achievements);
        haptic(res.score >= 90 ? "light" : "medium");
        if (onDone) onDone(res);
        return;
      }
      const res = await api("/api/recite", { body: fd });
      container.innerHTML = resultHTML(a, res, part);
      showAch(res.achievements);
      if (res.can_share) {
        const b = document.createElement("button"); b.className = "btn ghost wide"; b.textContent = "📤 Ustozga yuborish";
        b.onclick = async () => {
          b.disabled = true;
          const f = new FormData(); f.append("audio", blob, fname); f.append("ayah_id", a.id); f.append("score", res.score);
          f.append("summary", JSON.stringify({ words: res.words.map((w) => ({ i: w.index, s: w.status })), missing: res.missing }));
          try { const r = await api("/api/submissions", { body: f }); toast(`📤 Ustozga yuborildi (${r.teachers})`); b.remove(); }
          catch (_) { b.disabled = false; toast("Yuborib boʻlmadi"); }
        };
        container.append(b);
      }
      haptic(res.score >= 90 ? "light" : "medium");
      if (onDone) onDone(res);
    } catch (e) {
      const msg = {
        audio_empty: "🔇 Ovoz eshitilmadi. Jimroq joyda, telefonni yaqinroq tutib qayta urinib koʻring.",
        audio_too_long: long ? "⏱ Yozuv juda uzun (15 daqiqagacha)." : "⏱ 30 soniyadan uzun. Boʻlaklab oʻqing yoki «Bir necha oyat» rejimini tanlang.",
        audio_invalid: "Audioni oʻqib boʻlmadi.",
        unavailable: "⚠️ Tekshiruv vaqtincha ishlamayapti.",
        busy: "⏳ Oldingi tekshiruv tugamadi.",
      }[e.detail] || "Xatolik: " + e.detail;
      container.innerHTML = `<div class="card">${msg}</div>`;
    }
  };
  rec.start();
}

function resultHTML(a, res, part) {
  const shown = new Map(res.words.map((w) => [w.index, w]));
  const [from, to] = part ? [part[0], part[1]] : [0, a.words.length];
  const words = [];
  for (let k = from; k < to; k += 1) {
    const w = shown.get(k) || { status: "missing", text: a.words[k], remarks: [] };
    words.push(`<span class="w s-${w.status}">${esc(a.words[k] || w.text)}</span>`);
  }
  const notes = res.words.filter((w) => w.remarks.length && w.status !== "ok")
    .map((w) => `<li><span class="ar" style="font-size:1.1em">${esc(a.words[w.index] || w.text)}</span> — ${w.remarks.map(esc).join("; ")}</li>`);
  const rules = res.rules.map((r) => `<span class="chip" data-explain="${esc(r.explain)}">ℹ️ ${esc(r.name)}</span>`).join("");
  const hifz = [res.missing && `${res.missing} ta soʻz tushib qolgan`, res.errors && `${res.errors} ta aniq xato`].filter(Boolean).join(", ") || "xato yoʻq";
  const graded = res.graded ? `<div class="small">Baho: <b>${{ good: "✅ Bildim", hard: "🤏 Qiynaldim", fail: "❌ Adashdim" }[res.graded.result]}</b> · keyingi takror ${res.graded.interval_days} kundan keyin</div>` : "";
  return `<div class="card res">
    <div class="row spread"><span class="score">${res.score}/100</span><span class="small muted">Tajvid: ${res.warnings} · Hifz: ${hifz}</span></div>
    <div class="ar">${words.join(" ")}</div>
    ${notes.length ? `<ul class="remarks small">${notes.join("")}</ul>` : ""}
    ${rules ? `<div>${rules}</div>` : ""}${graded}
    <div class="small muted">Avtomatik tekshiruv xato qilishi mumkin — shubhali joyni qori audiosi bilan solishtiring.</div>
  </div>`;
}
function longResultHTML(res) {
  const rows = res.ayahs.map((ay) => {
    const by = new Map(ay.words.map((w) => [w.index, w]));
    const n = Math.max(ay.words.length, ...ay.words.map((w) => w.index + 1));
    const ws = [];
    for (let k = 0; k < n; k += 1) { const w = by.get(k) || { status: "missing", text: "" }; ws.push(`<span class="w s-${w.status}">${esc(w.text)}</span>`); }
    const notes = ay.words.filter((w) => w.remarks.length && w.status !== "ok")
      .map((w) => `<li><span class="ar" style="font-size:1.1em">${esc(w.text)}</span> — ${w.remarks.map(esc).join("; ")}</li>`);
    const allMissing = ay.words.every((w) => w.status === "missing");
    const tag = allMissing ? `<span class="chip">▫️ oʻqilmadi</span>` : `<span class="small muted">${ay.score}/100</span>`;
    return `<details class="ayres"${allMissing || ay.score < 90 ? " open" : ""}><summary><b>${ay.number}</b>-oyat ${tag}</summary>
      <div class="ar">${ws.join(" ")}</div>${notes.length ? `<ul class="remarks small">${notes.join("")}</ul>` : ""}</details>`;
  });
  const skipped = res.ayahs.filter((ay) => ay.words.every((w) => w.status === "missing")).map((ay) => ay.number);
  const rules = res.rules.map((r) => `<span class="chip" data-explain="${esc(r.explain)}">ℹ️ ${esc(r.name)}</span>`).join("");
  const hifz = [res.missing && `${res.missing} ta soʻz tushib qolgan`, res.errors && `${res.errors} ta aniq xato`].filter(Boolean).join(", ") || "xato yoʻq";
  const first = res.ayahs[0], last = res.ayahs[res.ayahs.length - 1];
  return `<div class="card res">
    <div class="small muted">${esc(res.surah_name)}, ${first.number}–${last.number} · ${mmss(Math.round(res.duration_sec))}</div>
    <div class="row spread"><span class="score">${res.score}/100</span><span class="small muted">Tajvid: ${res.warnings} · Hifz: ${hifz}</span></div>
    ${skipped.length ? `<div class="small">⚠️ Oʻqilmagan oyatlar: <b>${skipped.join(", ")}</b></div>` : ""}
    ${rows.join("")}
    ${rules ? `<div>${rules}</div>` : ""}
    <div class="small muted">Avtomatik tekshiruv xato qilishi mumkin — shubhali joyni qori audiosi bilan solishtiring.</div>
  </div>`;
}
document.addEventListener("click", (e) => { const c = e.target.closest("[data-explain]"); if (c) toast(c.dataset.explain, 6000); });

function checkBlock(a, opts = {}) {
  const parts = a.parts && a.parts.length > 1 ? a.parts : null;
  const chips = parts ? `<div data-parts><div class="small muted">Uzun oyat — boʻlaklab oʻqing:</div><div>${parts.map((p, i) => `<span class="chip" data-part="${i}">${i + 1}-boʻlak</span>`).join("")}</div></div>` : "";
  // tekshiruv hajmi: bitta oyat / shu oyatdan N-oyatgacha / butun sura (takror va imtihonda — faqat bitta oyat)
  const modes = !opts.review && !opts.onDone;
  const modeHTML = modes ? `<div class="seg" data-modes><span class="chip on" data-mode="one">1 oyat</span><span class="chip" data-mode="range">Bir necha oyat</span><span class="chip" data-mode="surah">Butun sura</span></div>
    <div class="row small" data-range hidden>${a.number}-oyatdan <input type="number" inputmode="numeric" min="${a.number}" value="${a.number + 4}" style="width:5em"> -oyatgacha</div>` : "";
  const wrap = document.createElement("div");
  wrap.innerHTML = `${modeHTML}${chips}<button class="btn wide" data-rec>🎙 Oʻqib tekshirish</button><div data-out></div>`;
  let part = null, mode = "one";
  wrap.querySelectorAll("[data-mode]").forEach((c) => (c.onclick = () => {
    wrap.querySelectorAll("[data-mode]").forEach((x) => x.classList.remove("on")); c.classList.add("on");
    mode = c.dataset.mode;
    $("[data-range]", wrap).hidden = mode !== "range";
    const ps = $("[data-parts]", wrap); if (ps) ps.hidden = mode !== "one";
    $("[data-rec]", wrap).textContent = { one: "🎙 Oʻqib tekshirish", range: "🎙 Oyatlarni oʻqib tekshirish", surah: "🎙 Surani oʻqib tekshirish" }[mode];
  }));
  wrap.querySelectorAll("[data-part]").forEach((c) => (c.onclick = () => {
    wrap.querySelectorAll("[data-part]").forEach((x) => x.classList.remove("on")); c.classList.add("on");
    const i = +c.dataset.part; part = [parts[i][0], parts[i][1], i];
  }));
  $("[data-rec]", wrap).onclick = () => {
    let long = null;
    if (mode === "range") long = { to: Math.max(a.number, +$("[data-range] input", wrap).value || a.number) };
    else if (mode === "surah") long = { whole: true };
    recordAndCheck($("[data-out]", wrap), a, Object.assign({ part: long ? null : part, long }, opts));
  };
  return wrap;
}

// ── Bugun ──
let extra = 0;
async function pageToday() {
  const d = await api(`/api/today?extra=${extra}`);
  const total = d.reviews.length + d.new.length;
  if (!total) {
    view.innerHTML = `<h1>📅 Bugun</h1><div class="card center">🎉 Bugungi reja bajarildi!<br><span class="muted small">Yangi: ${d.done_new} · takror: ${d.done_reviews}</span></div>
      <div data-rev></div><button class="btn wide" data-more>➕ Yana bir oyat</button>`;
    $("[data-more]").onclick = () => { extra += 1; route(); };
    revisionLinks($("[data-rev]"));
    return;
  }
  view.innerHTML = `<h1>📅 Bugun</h1><div class="small muted">Takror: ${d.reviews.length} · yangi: ${d.new.length}</div><div id="card"></div><div data-rev></div>`;
  revisionLinks($("[data-rev]"));
  const items = [...d.reviews.map((a) => ({ a, kind: "review" })), ...d.new.map((a) => ({ a, kind: "new" }))];
  let i = 0;
  const next = () => { stopAudio(); i += 1; if (i < items.length) show(); else route(); };
  function show() {
    const { a, kind } = items[i];
    const box = $("#card");
    const head = `<div class="row spread small muted"><span>${kind === "review" ? "🔁 Takror" : "📖 Yangi oyat"} ${i + 1}/${items.length}</span><span>${title(a)} · ${a.page}-sahifa</span></div>`;
    if (kind === "review") {
      box.innerHTML = `<div class="card">${head}<div class="ar hint-ar">${esc(a.hint)} …</div>
        <div class="small muted">Davomini yoddan ayting yoki oʻqib yuboring.</div></div><div data-check></div>
        <button class="btn wide ghost" data-show>👁 Koʻrsatish</button>`;
      $("[data-check]", box).append(checkBlock(a, { review: true, onDone: (r) => r.graded && setTimeout(() => addNext(box, next), 300) }));
      $("[data-show]", box).onclick = () => {
        box.innerHTML = `<div class="card">${head}${ayahHTML(a)}</div>
          <div class="row"><button class="btn" data-play>🔊</button><button class="btn ok" data-g="good">✅ Bildim</button>
          <button class="btn warn" data-g="hard">🤏 Qiynaldim</button><button class="btn err" data-g="fail">❌ Adashdim</button></div>`;
        $("[data-play]", box).onclick = () => playList([a]);
        box.querySelectorAll("[data-g]").forEach((b) => (b.onclick = async () => {
          const r = await api("/api/grade", { body: { ayah_id: a.id, result: b.dataset.g } });
          toast(`Keyingi takror: ${r.interval_days} kundan keyin`); haptic(); showAch(r.achievements); next();
        }));
      };
    } else {
      box.innerHTML = `<div class="card">${head}${ayahHTML(a)}</div>
        <div class="row"><button class="btn" data-play>🔊 Eshitish</button><button class="btn" data-rep>🔁 ×${d.repeat_count}</button></div>
        <div data-check></div>
        <div class="row" style="margin-top:8px"><button class="btn ok" data-learned>✅ Yodladim</button><button class="btn ghost" data-skip>➡️ Keyingisi</button></div>`;
      $("[data-play]", box).onclick = () => playList([a]);
      $("[data-rep]", box).onclick = () => playList([a], { repeat: d.repeat_count });
      $("[data-check]", box).append(checkBlock(a));
      similarButton(a, $("[data-check]", box));
      $("[data-learned]", box).onclick = async () => {
        const r = await api("/api/learned", { body: { ayah_id: a.id } }); haptic(); toast("✅ Yodlanganlarga qoʻshildi"); showAch(r.achievements); next();
      };
      $("[data-skip]", box).onclick = next;
    }
  }
  function addNext(box, fn) {
    if ($("[data-next]", box)) return;
    const b = document.createElement("button"); b.className = "btn wide"; b.dataset.next = "1"; b.textContent = "➡️ Keyingisi"; b.onclick = fn; box.append(b);
  }
  show();
}

// ── Musʼhaf ──
let mushafPage = +(localStorage.getItem("hifz.page") || 0);
async function pageMushaf(arg) {
  let focus = null;
  if (arg && /^\d+:\d+$/.test(arg)) { const [p, a] = arg.split(":").map(Number); arg = String(p); focus = a; }
  if (arg && arg.startsWith("s")) {
    const s = (await getSurahs()).find((x) => x.id === +arg.slice(1));
    if (s) mushafPage = s.page;
  } else if (arg) mushafPage = +arg;
  if (!mushafPage) mushafPage = 582;
  localStorage.setItem("hifz.page", mushafPage);
  const d = await api(`/api/page/${mushafPage}`);
  const surahs = await getSurahs();
  let html = "";
  let open = false;
  for (const a of d.ayahs) {
    if (a.number === 1) {
      if (open) { html += "</div>"; open = false; }
      const s = surahs.find((x) => x.id === a.surah);
      html += `<div class="surah-head"><b>${esc(s ? s.name : a.surah_name)}</b> <span class="small muted">· ${s ? s.count : ""} oyat</span>
        ${s && s.full_audio ? ` <span class="chip" data-full="${a.surah}">🎧 Butun sura</span>` : ""}</div>`;
      if (a.surah !== 1 && a.surah !== 9) html += `<div class="ar bism">${BISMILLAH}</div>`;
    }
    if (!open) { html += `<div class="ar">`; open = true; }
    html += `<span class="ayah${a.learned ? " learned" : ""}" data-ayah="${a.id}">${a.html} <span class="end">﴿${arNum(a.number)}﴾</span></span> `;
  }
  if (open) html += "</div>";
  view.innerHTML = `<div class="pager row spread">
      <button class="btn ghost" data-nav="1">◀</button>
      <span class="chip" data-surahs>${mushafPage}-sahifa · ${d.juz}-pora ▾</span>
      <button class="btn ghost" data-live2 title="Oʻqing — topaman">🎙</button>
      <button class="btn ghost" data-nav="-1">▶</button></div>
    ${prefs.colors ? `<details class="small" style="margin:4px 0"><summary>Tajvid ranglari</summary>${legendHTML()}</details>` : ""}
    <div id="page">${html}</div>
    <div class="row" style="margin-top:12px"><button class="btn" data-playpage>▶ Sahifani eshitish</button><button class="btn ghost" data-stop>⏹</button><span data-rate></span><button class="btn" data-live title="Ovoz bilan topish va kuzatish">${live.on ? "⏹" : "🎙"}</button></div>`;
  $("[data-live]").onclick = () => (live.on ? liveStop() : liveStart());
  $("[data-live2]").onclick = () => (live.on ? liveStop() : liveStart());
  $("[data-rate]").append(rateChip());
  if (focus) {
    const el = document.querySelector(`.ayah[data-ayah="${focus}"]`);
    if (el) { el.scrollIntoView({ block: "center" }); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 2500); }
  }
  view.querySelectorAll("[data-nav]").forEach((b) => (b.onclick = () => go(mushafPage + +b.dataset.nav)));
  $("[data-surahs]").onclick = surahPicker;
  $("[data-playpage]").onclick = () => playList(d.ayahs);
  $("[data-stop]").onclick = stopAudio;
  view.querySelectorAll("[data-full]").forEach((c) => (c.onclick = (e) => {
    e.stopPropagation(); const s = surahs.find((x) => x.id === +c.dataset.full); playUrl(s.full_audio); toast(`🎧 ${s.name}`);
  }));
  view.querySelectorAll(".ayah").forEach((el) => (el.onclick = () => ayahSheet(d.ayahs.find((a) => a.id === +el.dataset.ayah), d.ayahs)));
  swipe($("#page"), (dir) => go(mushafPage + dir));
  function go(p) { if (p >= 1 && p <= 604) { stopAudio(); location.hash = `#/mushaf/${p}`; } }
}

function swipe(el, cb) {
  let x0 = null;
  el.addEventListener("touchstart", (e) => (x0 = e.touches[0].clientX), { passive: true });
  el.addEventListener("touchend", (e) => {
    if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 70) cb(dx > 0 ? 1 : -1); // arabcha kitob: o'ngga surish — keyingi sahifa
  });
}

function ayahSheet(a, all) {
  const s = sheet(`<div class="small muted">${title(a)} · ${a.page}-sahifa · ${a.juz}-pora</div>${ayahHTML(a)}
    <div class="row" style="margin-top:8px"><button class="btn" data-p1>🔊 Eshitish</button><button class="btn" data-from>▶ Shu yerdan</button></div>
    <div data-check></div>`);
  $("[data-p1]", s).onclick = () => playList([a]);
  $("[data-from]", s).onclick = () => { sheet(null); playList(all.slice(all.findIndex((x) => x.id === a.id))); };
  $("[data-check]", s).append(checkBlock(a));
  similarButton(a, $("[data-check]", s));
}

let SURAHS = null;
async function getSurahs() { if (!SURAHS) SURAHS = await api("/api/surahs"); return SURAHS; }
async function surahPicker() {
  const list = await getSurahs();
  const s = sheet(`<h2>Oʻtish</h2>
    <form data-goto class="row"><input placeholder="2:255 · Baqara 255 · 50-sahifa · 30-pora" data-gq enterkeyhint="go"><button class="btn">➜</button></form>
    <h2>Suralar</h2><input placeholder="Sura nomi…" data-q><div class="list" data-l></div>
    <label class="f"><span>Sahifa raqami (1–604)</span><input type="number" min="1" max="604" data-page value="${mushafPage}"></label>`);
  const render = (q) => {
    $("[data-l]", s).innerHTML = list.filter((x) => !q || x.name.toLowerCase().includes(q) || String(x.id) === q)
      .map((x) => `<a href="#/mushaf/s${x.id}"><span>${x.id}. ${esc(x.name)}</span><span class="muted small">${x.learned}/${x.count}</span></a>`).join("");
  };
  render("");
  $("[data-q]", s).oninput = (e) => render(e.target.value.trim().toLowerCase());
  $("[data-goto]", s).onsubmit = async (e) => {
    e.preventDefault();
    const q = $("[data-gq]", s).value.trim(); if (!q) return;
    try { const r = await api(`/api/goto?q=${encodeURIComponent(q)}`); sheet(null); location.hash = r.ayah_id ? `#/mushaf/${r.page}:${r.ayah_id}` : `#/mushaf/${r.page}`; }
    catch (_) { toast("Tushunmadim. Masalan: 2:255, Baqara 255, 50-sahifa"); }
  };
  setTimeout(() => $("[data-gq]", s).focus(), 50);
  $("[data-page]", s).onchange = (e) => { sheet(null); location.hash = `#/mushaf/${e.target.value}`; };
  s.onclick = (e) => { if (e.target.closest("a")) sheet(null); };
}

// ── Progress ──
async function pageProgress() {
  const p = await api("/api/progress");
  const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
  const juz = p.per_juz.filter((j) => j.done).map((j) => `<div class="juz"><span>${j.juz}-pora</span><div class="bar"><i style="width:${pct(j.done, j.total)}%"></i></div><span class="muted">${j.done}/${j.total}</span></div>`).join("") || `<div class="muted small">Hali yodlangan oyat yoʻq.</div>`;
  const cells = p.per_surah.map((s) => {
    const r = s.total ? s.done / s.total : 0;
    const style = r ? `style="background:color-mix(in srgb, var(--ok) ${Math.max(18, Math.round(r * 100))}%, transparent);color:${r > .5 ? "#fff" : "inherit"}"` : "";
    return `<div title="${esc(s.name)}: ${s.done}/${s.total}" ${style}>${s.id}</div>`;
  }).join("");
  const heat = p.activity.map((v) => `<i class="${v ? "on" : ""}"></i>`).join("");
  const errs = p.errors.map((e) => `<div class="row spread card"><span><b>${esc(e.name)}</b> — ${e.count} marta</span><button class="btn" data-practice="${esc(e.rule)}">🎯 Mashq</button></div>`).join("")
    || `<div class="muted small">Tajvid xatolari hali yoʻq — 🎙 bilan oʻqib tekshiring.</div>`;
  view.innerHTML = `<h1>📊 Progress</h1>
    <div class="stats"><div class="stat"><b>${p.learned}</b><span class="small muted">oyat (${(100 * p.learned / p.total).toFixed(1)}%)</span></div>
      <div class="stat"><b>🔥 ${p.streak}</b><span class="small muted">kun (eng uzun ${p.best_streak})</span></div>
      <div class="stat"><b>${p.due_today + p.overdue}</b><span class="small muted">takror kutmoqda</span></div></div>
    <div class="row" style="margin-top:10px"><a class="btn" href="#/exam">🎓 Imtihon</a><a class="btn ghost" href="#/revision">🔄 Sabqi va manzil</a></div>
    <h2>Yutuqlar</h2><div data-ach class="small muted">…</div>
    <h2>Faollik</h2><div class="heat">${heat}</div>
    <h2>Tajvid (30 kun)</h2>${errs}
    <h2>Poralar</h2>${juz}
    <h2>Suralar</h2><div class="grid114">${cells}</div>
    <div class="small muted" style="margin-top:8px">Mustahkam (60+ kun): ${p.mastered} · kechikkan: ${p.overdue}</div>`;
  view.querySelectorAll("[data-practice]").forEach((b) => (b.onclick = () => practice(b.dataset.practice, b.closest(".card").querySelector("b").textContent)));
  const ach = await api("/api/achievements");
  showAch(ach.new);
  const badge = (x, on) => `<span class="badge${on ? " on" : ""}" title="${esc(x.title)}"><span>${x.icon}</span>${esc(x.title)}</span>`;
  $("[data-ach]").innerHTML = `<div class="badges">${ach.earned.map((x) => badge(x, true)).join("")}${ach.locked.map((x) => badge(x, false)).join("")}</div>
    <div class="small muted" style="margin-top:6px">Manzil aylanishlari: ${ach.manzil_cycles}${ach.exams.length ? " · oxirgi imtihonlar: " + ach.exams.map((e) => `${e.score}/100`).join(", ") : ""}</div>`;
}

async function practice(rule, name) {
  const list = await api(`/api/practice/${encodeURIComponent(rule)}`);
  if (!list.length) { toast("Bu qoida boʻyicha yodlagan oyatlaringizda xato topilmadi"); return; }
  view.innerHTML = `<h1>🎯 ${esc(name)} mashqi</h1><div class="small muted">${list.length} ta oyat. Avval qorini eshiting, keyin oʻqib tekshiring.</div><div id="pl"></div>`;
  for (const a of list) {
    const c = document.createElement("div"); c.className = "card";
    c.innerHTML = `<div class="small muted">${title(a)}</div>${ayahHTML(a, { details: false })}<button class="btn ghost" data-play>🔊 Eshitish</button>`;
    $("[data-play]", c).onclick = () => playList([a]);
    c.append(checkBlock(a)); $("#pl").append(c);
  }
}

// ── Guruhlar ──
async function pageGroups() {
  const g = await api("/api/groups");
  const tasks = g.tasks.map((t) => `<div class="card"><div class="row spread"><b>${esc(t.range)}</b><span class="small muted">muddat ${t.due.slice(8, 10)}.${t.due.slice(5, 7)}</span></div>
    <div class="small muted">«${esc(t.group)}»${t.note ? " · " + esc(t.note) : ""}</div>
    <div class="bar" style="margin:8px 0"><i style="width:${Math.round(100 * t.done / t.total)}%"></i></div>
    <div class="row"><span class="small">${t.done}/${t.total} oyat</span>${t.kind === "exam" ? `<a class="btn" href="#/exam/task:${t.id}">🎓 Imtihon</a>` : `<button class="btn" data-task="${t.first}-${t.last}">📖 Ochish</button>`}</div></div>`).join("");
  const teach = g.teaching.map((gr) => {
    const rows = gr.students.map((s) => `<tr><td><b>${esc(s.name)}</b><div class="week">${s.activity.map((v) => `<i class="${v ? "on" : ""}"></i>`).join("")}</div></td>
      <td>🔥 ${s.streak}</td><td>${s.learned}</td><td class="small">${s.errors.map((e) => `${esc(e.name)} (${e.count})`).join(", ") || "—"}</td></tr>`).join("");
    const tk = gr.tasks.map((t) => `<div class="card"><div class="row spread"><b>${t.kind === "exam" ? "🎓 " : ""}${esc(t.range)}</b><span class="small muted">${t.due.slice(8, 10)}.${t.due.slice(5, 7)}</span></div>
      ${t.note ? `<div class="small muted">${esc(t.note)}</div>` : ""}
      ${t.students.map((s) => `<div class="juz"><span class="small">${esc(s.name)}</span><div class="bar"><i style="width:${Math.round(100 * s.done / s.total)}%"></i></div><span class="muted">${t.kind === "exam" ? (s.exam == null ? "—" : s.exam + "/100") : `${s.done}/${s.total}`}</span></div>`).join("") || `<div class="small muted">Shogird yoʻq</div>`}</div>`).join("");
    return `<div class="card"><div class="row spread"><h2 style="margin:0">«${esc(gr.name)}»</h2><span class="small muted">${gr.students.length} shogird</span></div>
      ${gr.invite ? `<div class="row"><input readonly value="${esc(gr.invite)}"><button class="btn" data-copy="${esc(gr.invite)}">📋</button></div>` : ""}
      ${rows ? `<table><tr><th>Shogird</th><th>Streak</th><th>Oyat</th><th>Xatolar</th></tr>${rows}</table>` : `<div class="small muted">Hali shogird yoʻq — taklif havolasini yuboring.</div>`}
      <h2>Vazifalar</h2>${tk || `<div class="small muted">Vazifa yoʻq</div>`}
      <div class="row"><input placeholder="67:1-10 05.12 izoh" data-spec="${gr.id}"><select data-kind="${gr.id}" style="width:auto"><option value="memorize">Yodlash</option><option value="exam">Imtihon</option></select><button class="btn" data-addtask="${gr.id}">📝 Berish</button></div>
      <h2>Haftalik reyting</h2><div data-lb="${gr.id}" class="small muted">…</div></div>`;
  }).join("");
  view.innerHTML = `<h1>👥 Guruh</h1>
    ${tasks ? `<h2>Mening vazifalarim</h2>${tasks}` : ""}
    ${teach ? `<h2>Ustoz sifatida</h2>${teach}` : ""}
    ${g.studying.map((x) => `<div class="card"><b>«${esc(x.name)}»</b> <span class="small muted">— haftalik reyting</span><div data-lb="${x.id}" class="small muted">…</div></div>`).join("")}
    <div data-subs></div>
    <div class="card"><b>Yangi guruh</b><div class="row"><input placeholder="Guruh nomi" data-gname><button class="btn" data-gcreate>Yaratish</button></div>
    <div class="small muted">Shogird boʻlish uchun ustozdan taklif havolasini oling.</div></div>`;
  view.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => { navigator.clipboard.writeText(b.dataset.copy).then(() => toast("Nusxalandi")); }));
  view.querySelectorAll("[data-addtask]").forEach((b) => (b.onclick = async () => {
    const spec = $(`[data-spec="${b.dataset.addtask}"]`).value.trim();
    const kind = $(`[data-kind="${b.dataset.addtask}"]`).value;
    try { await api(`/api/groups/${b.dataset.addtask}/tasks`, { body: { spec, kind } }); toast("✅ Vazifa berildi, shogirdlarga yuborildi"); route(); }
    catch (_) { toast("Format: 67:1-10 yoki 67:1-10 05.12 izoh"); }
  }));
  const gc = $("[data-gcreate]");
  gc.onclick = async () => {
    const name = $("[data-gname]").value.trim(); if (name.length < 2) { toast("Nom kamida 2 harf"); return; }
    await api("/api/groups", { body: { name } }); toast("✅ Guruh yaratildi"); route();
  };
  view.querySelectorAll("[data-task]").forEach((b) => (b.onclick = () => taskView(...b.dataset.task.split("-").map(Number))));
  view.querySelectorAll("[data-lb]").forEach(async (el) => {
    try {
      const lb = await api(`/api/leaderboard/${el.dataset.lb}`);
      el.innerHTML = `<table><tr><th>#</th><th>Ism</th><th>Ball</th><th class="small">yangi/takror/🎙</th></tr>${lb.rows.map((r) => `<tr><td>${r.place === 1 ? "🥇" : r.place === 2 ? "🥈" : r.place === 3 ? "🥉" : r.place}</td><td>${esc(r.name)}</td><td><b>${r.points}</b></td><td class="small">${r.new}/${r.reviews}/${r.recitations}</td></tr>`).join("")}</table>
        <div class="small muted">Ball: yangi oyat ${lb.points.new}, takror ${lb.points.review}, ovozli tekshiruv ${lb.points.recite} (oxirgi 7 kun)</div>`;
    } catch (_) { el.textContent = ""; }
  });
  submissionsBlock($("[data-subs]"));
}

async function taskView(first, last) {
  const ids = []; for (let i = first; i <= last; i += 1) ids.push(i);
  const ayahs = await Promise.all(ids.map((i) => api(`/api/ayah/${i}`)));
  view.innerHTML = `<h1>📖 ${title(ayahs[0])}${ayahs.length > 1 ? "–" + ayahs[ayahs.length - 1].number : ""}</h1>
    <div class="row"><button class="btn" data-all>▶ Hammasini eshitish</button><button class="btn ghost" data-stop>⏹</button></div><div id="tl"></div>`;
  $("[data-all]").onclick = () => playList(ayahs);
  $("[data-stop]").onclick = stopAudio;
  for (const a of ayahs) {
    const c = document.createElement("div"); c.className = "card";
    c.innerHTML = `<div class="small muted">${title(a)}</div>${ayahHTML(a)}`;
    c.append(checkBlock(a)); $("#tl").append(c);
  }
}

// ── Sozlamalar ──
async function pageSettings() {
  const m = ME = await api("/api/me");
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(cur) === String(v) ? "selected" : ""}>${esc(l)}</option>`;
  const surahs = await getSurahs();
  view.innerHTML = `<h1>⚙️ Sozlamalar</h1>
    <div class="card"><b>Koʻrinish</b>
      <label class="f"><span>Arabcha matn oʻlchami: <b data-sz>${prefs.size}</b>px</span><input type="range" min="20" max="56" value="${prefs.size}" data-size></label>
      <label class="row"><input type="checkbox" style="width:auto" data-colors ${prefs.colors ? "checked" : ""}> Tajvid ranglari</label>
      <label class="f"><span>Eshitish tezligi</span><select data-rate-sel>${RATES.map((r) => `<option value="${r}" ${r === prefs.rate ? "selected" : ""}>${r}×</option>`).join("")}</select></label>
      <div class="ar" style="text-align:center">${(await api("/api/ayah/6222")).html}</div>
      ${legendHTML()}</div>
    <div class="card"><b>Dars</b>
      <label class="f"><span>Kunlik yangi oyatlar</span><input type="number" min="1" max="50" value="${m.daily_new_ayahs}" data-k="daily_new_ayahs"></label>
      <label class="f"><span>Qori</span><select data-k="reciter">${m.reciters.map((r) => opt(r.id, r.name, m.reciter)).join("")}</select></label>
      <label class="f"><span>Takror audiosi (×N)</span><input type="number" min="1" max="20" value="${m.repeat_count}" data-k="repeat_count"></label>
      <label class="f"><span>Kunlik takror limiti</span><input type="number" min="5" max="300" value="${m.review_limit}" data-k="review_limit"></label>
      <label class="f"><span>Sabqi: oxirgi necha kunda yodlanganlar har kuni oʻqilsin (0 — oʻchiq)</span><input type="number" min="0" max="30" value="${m.sabqi_days}" data-k="sabqi_days"></label>
      <label class="f"><span>Manzil: kuniga necha sahifa eski yod (0 — oʻchiq)</span><input type="number" min="0" max="40" value="${m.manzil_pages}" data-k="manzil_pages"></label>
      <label class="f"><span>Boshlash surasi</span><select data-k="start_surah">${surahs.map((s) => opt(s.id, `${s.id}. ${s.name}`, m.start_surah)).join("")}</select></label>
      <label class="f"><span>Yoʻnalish</span><select data-k="direction">${opt("backward", "Orqadan oldinga (30 → 1-pora)", m.direction)}${opt("forward", "Boshidan oxiriga", m.direction)}</select></label></div>
    <div class="card"><b>Matn</b>
      <label class="f"><span>Tarjima</span><select data-k="translation">${opt("latn", "M. Sodiq M. Yusuf (lotin)", m.translation)}${opt("cyrl", "Alouddin Mansur (kirill)", m.translation)}${opt("none", "Koʻrsatilmasin", m.translation)}</select></label>
      <label class="row"><input type="checkbox" style="width:auto" data-k="show_transliteration" ${m.show_transliteration ? "checked" : ""}> Transliteratsiya</label></div>
    <div class="card"><b>Eslatma</b>
      <label class="f"><span>Vaqt</span><input type="time" value="${m.reminder_time}" data-k="reminder_time"></label>
      <label class="f"><span>Vaqt zonasi</span><input value="${esc(m.timezone)}" data-k="timezone"></label></div>
    <div class="small muted center">Matn: Tanzil.net · Tajvid belgilari va tarjima: quran.com · Audio: everyayah.com, mp3quran.net<br>Bot ustozning oʻrnini bosmaydi.</div>`;
  $("[data-size]").oninput = (e) => { prefs.size = +e.target.value; $("[data-sz]").textContent = prefs.size; savePrefs(); };
  $("[data-colors]").onchange = (e) => { prefs.colors = e.target.checked; savePrefs(); };
  $("[data-rate-sel]").onchange = (e) => { prefs.rate = +e.target.value; savePrefs(); applyRate(); };
  view.querySelectorAll("[data-k]").forEach((el) => (el.onchange = async () => {
    const k = el.dataset.k;
    let v = el.type === "checkbox" ? el.checked : el.value;
    if (["daily_new_ayahs", "repeat_count", "review_limit", "start_surah", "sabqi_days", "manzil_pages"].includes(k)) v = +v;
    try { ME = await api("/api/settings", { body: { [k]: v } }); toast("✅ Saqlandi"); SURAHS = null; } catch (_) { toast("Notoʻgʻri qiymat"); }
  }));
}

// ── Birinchi sozlash ──
async function onboarding() {
  $("#tabs").hidden = true;
  const surahs = await getSurahs();
  view.innerHTML = `<h1>Assalomu alaykum${ME.first_name ? ", " + esc(ME.first_name) : ""}! 👋</h1>
    <div class="card small">Hifz — Qurʼon yodlashda yordamchi: har kuni yangi dars, oʻz vaqtida takror va ovozli tajvid tekshiruvi. Bot ustozning oʻrnini bosmaydi.</div>
    <label class="f"><span>Qayerdan boshlaymiz?</span><select data-start>
      <option value="78:backward">30-pora (Nabaʼdan, orqadan oldinga)</option><option value="1:forward">Fotihadan (boshidan oxiriga)</option>
      ${surahs.map((s) => `<option value="${s.id}:backward">${s.id}. ${esc(s.name)}</option>`).join("")}</select></label>
    <label class="f"><span>Kuniga nechta yangi oyat?</span><input type="number" min="1" max="50" value="3" data-daily></label>
    <label class="f"><span>Qori</span><select data-reciter>${ME.reciters.map((r) => `<option value="${r.id}">${esc(r.name)}</option>`).join("")}</select></label>
    <label class="f"><span>Har kungi eslatma vaqti</span><input type="time" value="06:00" data-time></label>
    <button class="btn wide" data-go>🚀 Boshlash</button>`;
  $("[data-go]").onclick = async () => {
    const [s, dir] = $("[data-start]").value.split(":");
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Tashkent";
    ME = await api("/api/settings", { body: { start_surah: +s, direction: dir, daily_new_ayahs: +$("[data-daily]").value,
      reciter: $("[data-reciter]").value, reminder_time: $("[data-time]").value, timezone: tz, onboarded: true } });
    $("#tabs").hidden = false; location.hash = "#/today"; route();
  };
}

// ── Marshrutlash ──
const PAGES = { today: pageToday, mushaf: pageMushaf, progress: pageProgress, groups: pageGroups, settings: pageSettings };
async function route() {
  routeSeq += 1;
  sheet(null);
  stopAudio();
  if (live.on && !location.hash.startsWith("#/mushaf")) liveStop();
  view.innerHTML = `<div class="center muted">Yuklanmoqda…</div>`;
  const [, name = "today", arg] = location.hash.split("/");
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === name));
  try { await (PAGES[name] || pageToday)(arg); window.scrollTo(0, 0); }
  catch (e) {
    if (e.stale) return;
    view.innerHTML = `<div class="card center">${e.status === 401 ? "Ilovani Telegram ichidan, bot orqali oching." : "Xatolik yuz berdi. Qayta urinib koʻring."}</div>`;
  }
}

async function main() {
  applyPrefs();
  if (tg) {
    tg.ready(); tg.expand();
    document.documentElement.classList.toggle("dark", tg.colorScheme === "dark");
    tg.onEvent("themeChanged", () => document.documentElement.classList.toggle("dark", tg.colorScheme === "dark"));
  }
  if (!tg || !tg.initData) { view.innerHTML = `<div class="card center">Bu ilova Telegram ichida ishlaydi: botdagi «📱 Ilova» tugmasini bosing.</div>`; return; }
  try { ME = await api("/api/me"); } catch (e) { view.innerHTML = `<div class="card center">Kirib boʻlmadi (${esc(e.detail)}).</div>`; return; }
  window.addEventListener("hashchange", route);
  if (ME.is_admin && !document.querySelector('[data-tab="admin"]')) {
    $("#tabs").insertAdjacentHTML("beforeend", `<a href="#/admin" data-tab="admin"><span>🛠</span>Admin</a>`);
  }
  if (!ME.onboarded) { await onboarding(); return; }
  $("#tabs").hidden = false;
  route();
}

// ── Admin ──
function confirmBox(msg) {
  return new Promise((res) => {
    if (tg && tg.showConfirm) { try { tg.showConfirm(msg, (ok) => res(!!ok)); return; } catch (_) { /* eski versiya */ } }
    res(window.confirm(msg));
  });
}
const fmtDate = (s) => (s ? `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(2, 4)}` : "—");

function barChart(series, key, color) {
  const max = Math.max(1, ...series.map((d) => d[key]));
  const w = 300, h = 70, bw = w / series.length;
  const bars = series.map((d, i) => {
    const bh = Math.round((d[key] / max) * (h - 12));
    return `<rect x="${(i * bw + 1).toFixed(1)}" y="${h - bh}" width="${(bw - 2).toFixed(1)}" height="${bh}" rx="2" fill="${color}"><title>${fmtDate(d.date)}: ${d[key]}</title></rect>`;
  }).join("");
  return `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" role="img">${bars}<text x="0" y="10" font-size="10" fill="currentColor" opacity=".6">max ${max}</text></svg>`;
}

let adminQ = { q: "", sort: "recent", offset: 0, items: [], total: 0 };
async function pageAdmin() {
  if (!ME || !ME.is_admin) { view.innerHTML = `<div class="card center">Bu boʻlim faqat administrator uchun.</div>`; return; }
  const s = await api("/api/admin/stats");
  const ser = s.series;
  const sum = (k) => ser.reduce((a, d) => a + d[k], 0);
  const bc = s.broadcast;
  view.innerHTML = `<h1>🛠 Admin</h1>
    <div class="stats">
      <div class="stat"><b>${s.users}</b><span class="small muted">foydalanuvchi</span></div>
      <div class="stat"><b>${s.today_active}</b><span class="small muted">bugun faol</span></div>
      <div class="stat"><b>${s.recitations_today}</b><span class="small muted">bugun tekshiruv</span></div></div>
    <div class="small muted" style="margin-top:6px">Sozlagan: ${s.onboarded} · eslatma oladi: ${s.active} · admin bloklagan: ${s.blocked} · guruhlar: ${s.groups} · jami tekshiruv: ${s.recitations_total}</div>
    <div class="card small">Servislar: tajvid ${s.services.tajweed ? "✅" : "❌ javob bermayapti"} · baza ✅</div>
    <h2>30 kun</h2>
    <div class="card"><div class="small">Faol foydalanuvchilar (jami ${sum("active")} kun·kishi)</div>${barChart(ser, "active", "var(--btn)")}
      <div class="small">Yangi foydalanuvchilar: ${sum("new")}</div>${barChart(ser, "new", "var(--ok)")}
      <div class="small">Ovozli tekshiruvlar: ${sum("recitations")}</div>${barChart(ser, "recitations", "var(--warn)")}</div>
    <h2>Hammaga xabar</h2>
    <div class="card"><textarea data-bc rows="3" placeholder="Matn (oddiy matn, HTML emas)" style="width:100%;font:inherit;padding:9px;border-radius:10px;border:1px solid var(--bg2);background:var(--bg);color:var(--text)"></textarea>
      <button class="btn wide" data-bcsend>📢 Yuborish</button>
      <div class="small muted" data-bcst>${bc ? `Oxirgi: ${bc.sent}/${bc.total} yuborildi, ${bc.failed} xato${bc.running ? " — davom etmoqda…" : ""}` : ""}</div></div>
    <h2>Foydalanuvchilar</h2>
    <input placeholder="Ism, @username yoki Telegram ID" data-uq value="${esc(adminQ.q)}">
    <div style="margin:6px 0">${[["recent", "Oxirgi faol"], ["new", "Yangi"], ["learned", "Koʻp yodlagan"]].map(([k, l]) => `<span class="chip${adminQ.sort === k ? " on" : ""}" data-sort="${k}">${l}</span>`).join("")}</div>
    <div class="small muted" data-utotal></div><div class="list" data-ul></div>
    <button class="btn ghost wide" data-more hidden>Koʻproq</button>`;
  $("[data-bcsend]").onclick = async () => {
    const text = $("[data-bc]").value.trim();
    if (!text) { toast("Matn yozing"); return; }
    if (!(await confirmBox(`Xabar ${s.active - s.blocked > 0 ? "barcha faol" : ""} foydalanuvchilarga yuborilsinmi?`))) return;
    try { const r = await api("/api/admin/broadcast", { body: { text } }); toast(`📢 ${r.total} kishiga yuborilmoqda`); $("[data-bc]").value = ""; setTimeout(route, 4000); }
    catch (e) { toast(e.detail === "running" ? "Oldingi yuborish hali tugamadi" : "Xatolik"); }
  };
  let timer;
  $("[data-uq]").oninput = (e) => { clearTimeout(timer); timer = setTimeout(() => { adminQ.q = e.target.value.trim(); loadUsers(true); }, 350); };
  view.querySelectorAll("[data-sort]").forEach((c) => (c.onclick = () => {
    adminQ.sort = c.dataset.sort; view.querySelectorAll("[data-sort]").forEach((x) => x.classList.toggle("on", x === c)); loadUsers(true);
  }));
  $("[data-more]").onclick = () => loadUsers(false);
  await loadUsers(true);
}

async function loadUsers(reset) {
  if (reset) { adminQ.offset = 0; adminQ.items = []; }
  const r = await api(`/api/admin/users?q=${encodeURIComponent(adminQ.q)}&sort=${adminQ.sort}&offset=${adminQ.offset}&limit=30`);
  adminQ.items = adminQ.items.concat(r.items); adminQ.total = r.total; adminQ.offset += r.items.length;
  $("[data-utotal]").textContent = `${adminQ.total} ta`;
  $("[data-ul]").innerHTML = adminQ.items.map((u) => `<a href="javascript:void 0" data-uid="${u.id}">
      <span>${u.is_blocked ? "🚫 " : ""}${!u.is_active ? "🔕 " : ""}<b>${esc(u.name || "—")}</b>${u.username ? ` <span class="muted small">@${esc(u.username)}</span>` : ""}</span>
      <span class="muted small">${u.learned} oyat · ${fmtDate(u.last_active)}</span></a>`).join("") || `<div class="muted small">Topilmadi</div>`;
  $("[data-more]").hidden = adminQ.items.length >= adminQ.total;
  view.querySelectorAll("[data-uid]").forEach((a) => (a.onclick = () => userSheet(+a.dataset.uid)));
}

async function userSheet(uid) {
  const u = await api(`/api/admin/users/${uid}`);
  const me = ME && u.tg_id === ME.tg_id;
  const s = sheet(`<h2>${esc(u.name || "—")} ${u.username ? `<span class="muted small">@${esc(u.username)}</span>` : ""}</h2>
    <div class="small muted">ID ${u.id} · Telegram ${u.tg_id} · roʻyxatdan ${fmtDate(u.created)}</div>
    <div class="stats" style="margin-top:8px"><div class="stat"><b>${u.learned}</b><span class="small muted">oyat</span></div>
      <div class="stat"><b>🔥 ${u.streak}</b><span class="small muted">streak</span></div>
      <div class="stat"><b>${u.recitations}</b><span class="small muted">tekshiruv</span></div></div>
    <div class="week" style="margin:8px 0">${u.activity.map((v) => `<i class="${v ? "on" : ""}"></i>`).join("")}</div>
    <div class="small">Oxirgi faollik: ${fmtDate(u.last_active)} · kuniga ${u.daily_new_ayahs} oyat · ${esc(u.reciter)} · eslatma ${u.reminder_time} (${esc(u.timezone)})</div>
    <div class="small">Holat: ${u.onboarded ? "sozlangan" : "sozlanmagan"}${u.is_active ? "" : " · botni bloklagan"}${u.is_blocked ? " · <b>admin bloklagan</b>" : ""}</div>
    ${u.groups.length ? `<div class="small">Guruhlar: ${u.groups.map((g) => `«${esc(g.name)}» (${g.role === "teacher" ? "ustoz" : "shogird"})`).join(", ")}</div>` : ""}
    ${u.errors.length ? `<div class="small">Tajvid: ${u.errors.map((e) => `${esc(e.name)} (${e.count})`).join(", ")}</div>` : ""}
    <textarea data-msg rows="2" placeholder="Shaxsiy xabar" style="width:100%;margin-top:10px;font:inherit;padding:9px;border-radius:10px;border:1px solid var(--bg2);background:var(--bg);color:var(--text)"></textarea>
    <div class="row"><button class="btn" data-send>✉️ Yuborish</button>
      ${me ? "" : `<button class="btn ${u.is_blocked ? "ok" : "warn"}" data-block>${u.is_blocked ? "✅ Blokdan chiqarish" : "🚫 Bloklash"}</button>`}
      <button class="btn ghost" data-reset>♻️ Progressni nolga</button>
      ${me ? "" : `<button class="btn err" data-del>🗑 Oʻchirish</button>`}</div>`);
  $("[data-send]", s).onclick = async () => {
    const text = $("[data-msg]", s).value.trim(); if (!text) { toast("Matn yozing"); return; }
    try { await api(`/api/admin/users/${uid}/message`, { body: { text } }); toast("✉️ Yuborildi"); $("[data-msg]", s).value = ""; }
    catch (_) { toast("Yuborib boʻlmadi (botni bloklagan boʻlishi mumkin)"); }
  };
  const b = $("[data-block]", s);
  if (b) b.onclick = async () => {
    if (!(await confirmBox(u.is_blocked ? "Blokdan chiqarilsinmi?" : "Foydalanuvchi bloklansinmi? Bot va ilova unga javob bermaydi."))) return;
    await api(`/api/admin/users/${uid}/block`, { body: { blocked: !u.is_blocked } }); toast("Saqlandi"); userSheet(uid); loadUsers(true);
  };
  $("[data-reset]", s).onclick = async () => {
    if (!(await confirmBox("Bu foydalanuvchining barcha progressi (yodlanganlar, takrorlar, statistika) oʻchirilsinmi? Qaytarib boʻlmaydi."))) return;
    await api(`/api/admin/users/${uid}/reset`, { body: {} }); toast("♻️ Progress nolga tushirildi"); userSheet(uid); loadUsers(true);
  };
  const d = $("[data-del]", s);
  if (d) d.onclick = async () => {
    if (!(await confirmBox("Foydalanuvchi va uning barcha maʼlumotlari butunlay oʻchirilsinmi? Qaytarib boʻlmaydi."))) return;
    await api(`/api/admin/users/${uid}`, { method: "DELETE" }); toast("🗑 Oʻchirildi"); sheet(null); loadUsers(true);
  };
}
PAGES.admin = pageAdmin;
// ── Sabqi va manzil ──
async function revisionLinks(el) {
  try {
    const r = await api("/api/revision");
    const items = [];
    if (r.sabqi.length) items.push(`<a class="btn ${r.sabqi_done ? "ghost" : ""}" href="#/revision">🔄 Sabqi: ${r.sabqi.length} oyat${r.sabqi_done ? " ✓" : ""}</a>`);
    if (r.manzil_today.length) items.push(`<a class="btn ${r.manzil_done ? "ghost" : ""}" href="#/revision">📖 Manzil: ${r.manzil_today.length} sahifa${r.manzil_done ? " ✓" : ""}</a>`);
    items.push(`<a class="btn ghost" href="#/exam">🎓 Imtihon</a>`);
    el.innerHTML = `<div class="row" style="margin-top:12px">${items.join("")}</div>`;
  } catch (_) { el.innerHTML = ""; }
}

async function pageRevision() {
  const r = await api("/api/revision");
  const sabqi = r.sabqi_ayahs;
  view.innerHTML = `<h1>🔄 Sabqi va manzil</h1>
    <div class="card"><div class="row spread"><b>Sabqi</b><span class="small muted">oxirgi ${r.sabqi_days} kun</span></div>
      <div class="small muted">Yaqinda yodlanganlarni har kuni bir marta oʻqib chiqing — yangi yod mustahkamlanadi.</div>
      ${sabqi.length ? `<div class="row" style="margin:8px 0"><button class="btn" data-sall>▶ Hammasini eshitish</button><button class="btn ghost" data-stop>⏹</button></div><div data-sl></div>
        <button class="btn ${r.sabqi_done ? "ghost" : "ok"} wide" data-sdone ${r.sabqi_done ? "disabled" : ""}>${r.sabqi_done ? "✓ Bugun oʻqildi" : "✅ Oʻqib chiqdim"}</button>`
        : `<div class="small">${r.sabqi_days ? "Oxirgi kunlarda yodlangan oyat yoʻq." : "Sabqi oʻchiq — Sozlamalarda yoqing."}</div>`}</div>
    <div class="card"><div class="row spread"><b>Manzil</b><span class="small muted">${r.manzil_total} sahifa yodda · ${r.manzil_cycles} aylanish</span></div>
      <div class="small muted">Eski yod kuniga ${r.manzil_pages || 0} sahifadan aylanib turadi; oxiriga yetgach boshidan.</div>
      ${r.manzil_today.length ? `<div style="margin:8px 0">${r.manzil_today.map((p) => `<a class="chip" href="#/mushaf/${p}">${p}-sahifa</a>`).join("")}</div>
        <button class="btn ${r.manzil_done ? "ghost" : "ok"} wide" data-mdone ${r.manzil_done ? "disabled" : ""}>${r.manzil_done ? "✓ Bugun oʻqildi" : "✅ Oʻqib chiqdim"}</button>`
        : `<div class="small">${r.manzil_pages ? "Manzil uchun yetarli yodlangan sahifa yoʻq (sahifaning yarmi yodlangan boʻlsin)." : "Manzil oʻchiq — Sozlamalarda kuniga necha sahifa ekanini belgilang."}</div>`}</div>`;
  if (sabqi.length) {
    const box = $("[data-sl]");
    sabqi.forEach((a) => { const c = document.createElement("div"); c.innerHTML = `<div class="small muted">${title(a)}</div>${ayahHTML(a, { details: false })}`; box.append(c); });
    $("[data-sall]").onclick = () => playList(sabqi);
    $("[data-stop]").onclick = stopAudio;
  }
  const done = async (kind) => { const x = await api("/api/revision", { body: { kind } }); haptic(); toast("✅ Belgilandi"); showAch(x.achievements); route(); };
  const sd = $("[data-sdone]"); if (sd && !r.sabqi_done) sd.onclick = () => done("sabqi");
  const md = $("[data-mdone]"); if (md && !r.manzil_done) md.onclick = () => done("manzil");
}

// ── O'xshash oyatlar ──
async function similarButton(a, container) {
  let d;
  try { d = await api(`/api/similar/${a.id}`); } catch (_) { return; }
  if (!d.similar.length) return;
  const b = document.createElement("button"); b.className = "btn ghost wide"; b.textContent = `⚠️ Oʻxshash oyatlar (${d.similar.length})`;
  b.onclick = () => {
    const mark = (words, flags) => words.map((w, k) => `<span class="w${flags[k] ? " diff" : ""}">${esc(w)}</span>`).join(" ");
    const s = sheet(`<h2>⚠️ Oʻxshash oyatlar</h2><div class="small muted">Yodlashda eng koʻp adashiladigan joylar. Farqli soʻzlar ajratilgan.</div>
      ${d.similar.map((x) => `<div class="card"><div class="small muted">${title(d.ayah)}</div><div class="ar">${mark(d.ayah.words, x.diff_self)}</div>
        <div class="small muted">${title(x.ayah)} · ${Math.round(x.score * 100)}%${x.score >= 0.999 ? " · aynan bir xil" : ""}</div><div class="ar">${mark(x.ayah.words, x.diff_other)}</div>
        <button class="btn ghost" data-sp="${x.ayah.id}">🔊</button></div>`).join("")}`);
    s.querySelectorAll("[data-sp]").forEach((btn) => (btn.onclick = () => playList([d.similar.find((x) => x.ayah.id === +btn.dataset.sp).ayah])));
  };
  container.append(b);
}

// ── Imtihon ──
async function pageExam(arg) {
  if (!arg) {
    const surahs = (await getSurahs()).filter((x) => x.learned > 0);
    const juzs = [...new Set((await api("/api/progress")).per_juz.filter((j) => j.done).map((j) => j.juz))];
    view.innerHTML = `<h1>🎓 Imtihon</h1><div class="small muted">Tasodifiy oyat beriladi: oldingi oyatning oxiri koʻrsatiladi, davomini yoddan oʻqing.</div>
      <div class="card"><a class="btn wide" href="#/exam/learned">Barcha yodlanganlardan</a>
      ${surahs.length ? `<label class="f"><span>Sura</span><select data-s>${surahs.map((x) => `<option value="${x.id}">${x.id}. ${esc(x.name)} (${x.learned})</option>`).join("")}</select></label><button class="btn" data-gs>Boshlash</button>` : ""}
      ${juzs.length ? `<label class="f"><span>Pora</span><select data-j>${juzs.map((j) => `<option value="${j}">${j}-pora</option>`).join("")}</select></label><button class="btn" data-gj>Boshlash</button>` : ""}</div>`;
    const gs = $("[data-gs]"); if (gs) gs.onclick = () => (location.hash = `#/exam/surah:${$("[data-s]").value}`);
    const gj = $("[data-gj]"); if (gj) gj.onclick = () => (location.hash = `#/exam/juz:${$("[data-j]").value}`);
    return;
  }
  const ex = await api(`/api/exam?scope=${encodeURIComponent(arg)}&n=5`);
  if (!ex.questions.length) { view.innerHTML = `<h1>🎓 Imtihon</h1><div class="card">Bu boʻlimda yodlangan oyat yoʻq.</div>`; return; }
  const results = [];
  let i = 0;
  const show = () => {
    const q = ex.questions[i];
    view.innerHTML = `<h1>🎓 Imtihon ${i + 1}/${ex.questions.length}</h1>
      <div class="card"><div class="small muted">${esc(q.surah_name)}, ${q.number}-oyat</div>
        ${q.cue ? `<div class="small">Oldingi oyat shunday tugaydi:</div><div class="ar hint-ar">… ${esc(q.cue)}</div>` : `<div class="small">Bu — sura boshi.</div>`}</div>
      <div data-check></div><div class="row"><button class="btn ghost" data-reveal>👁 Javob</button><button class="btn ghost" data-skip>➡️ Oʻtkazish</button></div><div data-ans></div>`;
    const finish = (score) => { results.push({ ayah_id: q.id, score }); i += 1; if (i < ex.questions.length) setTimeout(show, 600); else done(); };
    $("[data-check]").append(checkBlock(q, { onDone: (r) => { const b = document.createElement("button"); b.className = "btn wide"; b.textContent = "➡️ Keyingi savol"; b.onclick = () => finish(r.score); $("[data-check]").append(b); } }));
    $("[data-reveal]").onclick = () => { $("[data-ans]").innerHTML = `<div class="card">${ayahHTML(q, { details: false })}</div>`; };
    $("[data-skip]").onclick = () => finish(0);
  };
  const done = async () => {
    const r = await api("/api/exam", { body: { scope: ex.scope, task_id: ex.task_id, details: results } });
    showAch(r.achievements);
    view.innerHTML = `<h1>🎓 Natija</h1><div class="card center"><div class="score">${r.score}/100</div><div class="small muted">${results.length} ta savol</div></div>
      <div class="list">${results.map((x, k) => `<a href="javascript:void 0"><span>${title(ex.questions[k])}</span><b>${x.score}</b></a>`).join("")}</div>
      <div class="row" style="margin-top:10px"><a class="btn" href="#/exam">🔁 Yana</a><a class="btn ghost" href="#/today">Bugun</a></div>`;
  };
  show();
}

// ── Ustozga yuborilgan o'qishlar ──
async function submissionsBlock(el) {
  let d;
  try { d = await api("/api/submissions"); } catch (_) { return; }
  const grades = { good: "✅ Yaxshi", hard: "🤏 Mashq", fail: "❌ Qayta" };
  const row = (x, teacher) => `<div class="card" data-sub="${x.id}"><div class="row spread"><b>${teacher ? esc(x.student) + " · " : ""}${esc(x.title)}</b><span class="small muted">${fmtDate(x.date && x.date.slice(0, 10))}</span></div>
    <div class="small">Avtomatik: ${x.score}/100${x.grade ? ` · Ustoz: <b>${grades[x.grade]}</b>` : ""}${x.comment ? ` — <i>${esc(x.comment)}</i>` : ""}</div>
    ${x.has_audio ? `<button class="btn ghost" data-play-sub="${x.id}">▶ Tinglash</button>` : `<span class="small muted">Ovoz muddati tugagan</span>`}
    ${teacher ? `<div class="row" style="margin-top:6px"><input placeholder="Izoh (ixtiyoriy)" data-cm="${x.id}">${Object.entries(grades).map(([k, l]) => `<button class="btn ${k === "good" ? "ok" : k === "hard" ? "warn" : "err"}" data-gr="${x.id}:${k}">${l}</button>`).join("")}</div>` : ""}</div>`;
  el.innerHTML = `${d.incoming.length ? `<h2>📥 Yuborilgan oʻqishlar</h2>${d.incoming.map((x) => row(x, true)).join("")}` : ""}
    ${d.mine.length ? `<h2>📤 Mening yuborganlarim</h2>${d.mine.map((x) => row(x, false)).join("")}` : ""}`;
  el.querySelectorAll("[data-play-sub]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await fetch(`/api/submissions/${b.dataset.playSub}/audio`, { headers: { "X-Telegram-Init-Data": tg ? tg.initData : "" } });
      if (!r.ok) throw new Error(r.status);
      playUrl(URL.createObjectURL(await r.blob()));
    } catch (_) { toast("Ovozni ochib boʻlmadi"); } finally { b.disabled = false; }
  }));
  el.querySelectorAll("[data-gr]").forEach((b) => (b.onclick = async () => {
    const [sid, grade] = b.dataset.gr.split(":");
    const comment = ($(`[data-cm="${sid}"]`) || {}).value || "";
    await api(`/api/submissions/${sid}/review`, { body: { grade, comment } }); toast("✅ Baho shogirdga yuborildi"); submissionsBlock(el);
  }));
}

// ── Jonli rejim: ovoz bilan topish va kuzatish ──
const live = { on: false, phase: "search", stream: null, rec: null, chunks: [], t0: 0, busy: false, from: null,
  timer: null, mime: "audio/webm", lastTop: null, same: 0, startIdx: null };
function liveBar() {
  let b = $("#livebar");
  if (!b) { b = document.createElement("div"); b.id = "livebar"; b.className = "livebar"; document.body.append(b); }
  return b;
}
function liveStatus(text) { const b = liveBar(); b.hidden = !live.on; b.innerHTML = `<span class="dot"></span><span>${text}</span><button class="btn err" data-livestop>⏹</button>`; $("[data-livestop]", b).onclick = liveStop; }
function liveUI() {
  const btn = $("[data-live]");
  if (btn) btn.textContent = live.on ? "⏹" : "🎙";
  if (!live.on) { const b = $("#livebar"); if (b) b.hidden = true; }
}
async function liveStart() {
  if (!canRecord()) { toast("Bu qurilmada ilova ichida ovoz yozib boʻlmaydi — botga ovozli xabar yuboring"); return; }
  try { live.stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (_) { toast("Mikrofonga ruxsat berilmadi"); return; }
  stopAudio();
  Object.assign(live, { on: true, phase: "search", from: null, lastTop: null, same: 0, startIdx: null });
  liveRestart();
  live.timer = setInterval(liveTick, 2000);
  liveStatus("🎙 Istalgan joydan oʻqing — topaman…"); liveUI();
}
function liveRestart() {
  if (live.rec && live.rec.state !== "inactive") { live.rec.ondataavailable = null; try { live.rec.stop(); } catch (_) { /* */ } }
  live.chunks = []; live.t0 = Date.now();
  const rec = new MediaRecorder(live.stream);
  live.mime = rec.mimeType || "audio/webm";
  rec.ondataavailable = (e) => { if (e.data.size) live.chunks.push(e.data); };
  rec.start(1000); live.rec = rec;
}
function liveStop() {
  live.on = false; clearInterval(live.timer);
  try { if (live.rec && live.rec.state !== "inactive") live.rec.stop(); } catch (_) { /* */ }
  if (live.stream) live.stream.getTracks().forEach((tr) => tr.stop());
  document.querySelectorAll(".w.live").forEach((w) => w.classList.remove("live"));
  liveUI();
}
function goToAyah(page, aid) {
  if (mushafPage === page && document.querySelector(`.ayah[data-ayah="${aid}"]`)) {
    document.querySelector(`.ayah[data-ayah="${aid}"]`).scrollIntoView({ block: "center", behavior: "smooth" });
  } else location.hash = `#/mushaf/${page}:${aid}`;
}
function livePaint(r) {
  document.querySelectorAll(".w.live").forEach((w) => w.classList.remove("live"));
  const firstHeard = r.words.find((w) => w.status !== "missing");
  if (!firstHeard) return;
  let started = false;
  for (const w of r.words) {
    if (w.ayah_id === firstHeard.ayah_id && w.index === firstHeard.index) started = true;
    if (!started) continue;
    if (r.reached && (w.ayah_id > r.reached.ayah_id || (w.ayah_id === r.reached.ayah_id && w.index > r.reached.index))) break;
    const el = document.querySelectorAll(`.ayah[data-ayah="${w.ayah_id}"] .w`)[w.index];
    if (!el) continue;
    el.classList.remove("lv-ok", "lv-warning", "lv-error", "lv-missing");
    el.classList.add(`lv-${w.status}`);
  }
  if (r.reached) {
    const el = document.querySelectorAll(`.ayah[data-ayah="${r.reached.ayah_id}"] .w`)[r.reached.index];
    if (el) { el.classList.add("live"); el.scrollIntoView({ block: "center", behavior: "smooth" }); }
  }
}
async function liveTick() {
  if (!live.on || live.busy || !live.chunks.length) return;
  const sec = (Date.now() - live.t0) / 1000;
  if (live.phase === "search" && sec < 3) return;
  live.busy = true;
  const fd = new FormData();
  fd.append("audio", new Blob(live.chunks, { type: live.mime }), live.mime.includes("mp4") ? "live.m4a" : "live.webm");
  try {
    if (live.phase === "search") {
      const r = await api("/api/voice/search", { body: fd });
      const top = r.matches[0];
      if (top) { live.same = live.lastTop === top.ayah_id ? live.same + 1 : 1; live.lastTop = top.ayah_id; }
      if (top && (r.confident || (live.same >= 2 && top.score >= 80))) {
        live.phase = "follow"; live.from = top.ayah_id; liveRestart();
        haptic("medium"); liveStatus(`📖 ${esc(top.title)} — davom eting`); goToAyah(top.page, top.ayah_id);
      } else {
        liveStatus(top ? `🔎 Ehtimol: ${esc(top.title)}…` : "🔎 Tinglayapman…");
        if (sec > 24) liveRestart();
      }
    } else {
      fd.append("ayah_from", live.from); fd.append("n", "4");
      const r = await api("/api/voice/follow", { body: fd });
      livePaint(r);
      if (r.reached) {
        const ayahWords = r.words.filter((w) => w.ayah_id === r.reached.ayah_id);
        const atEnd = ayahWords.length && r.reached.index >= ayahWords[ayahWords.length - 1].index;
        // oyna oxiriga yetdi yoki ovoz uzayib ketdi — keyingi joydan qayta boshlaymiz
        if (sec > 18 || (atEnd && r.reached.ayah_id === r.to)) {
          live.from = atEnd ? r.reached.ayah_id + 1 : r.reached.ayah_id; liveRestart();
          const next = document.querySelector(`.ayah[data-ayah="${live.from}"]`);
          if (!next) { try { const g = await api(`/api/ayah/${live.from}`); goToAyah(g.page, g.id); } catch (_) { /* */ } }
        }
      } else if (sec > 24) liveRestart();
    }
  } catch (e) {
    if (e.detail === "audio_too_long") liveRestart();
    else if (e.detail === "unavailable") { liveStatus("⚠️ Tekshiruv vaqtincha ishlamayapti"); }
  } finally { live.busy = false; }
}
PAGES.revision = pageRevision;
PAGES.exam = pageExam;


main();
