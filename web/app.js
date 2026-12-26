// Notebeam front end: home -> working -> play (falling notes, sheet, letters)
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"];
const FLAT_MAJOR = new Set([5, 10, 3, 8, 1, 6]);
const FLAT_MINOR = new Set([2, 7, 0, 5, 10, 3]);
const LETTER_COLOR = { C: "#ff5a5f", D: "#ff9f43", E: "#ffd84d", F: "#4cd97b", G: "#3dd6d0", A: "#5b8cff", B: "#b07cff" };
const isBlack = (p) => [1, 3, 6, 8, 10].includes(((p % 12) + 12) % 12);
const fmt = (t) => { t = Math.max(0, t || 0); const m = Math.floor(t / 60); const s = Math.floor(t % 60); return `${m}:${String(s).padStart(2, "0")}`; };

const S = {
  jobId: null, result: null, level: "full", shift: 0, keyMode: "orig", hands: { L: true, R: true }, view: "fall",
  notes: [], flats: false, rate: 1, loop: null, loopArm: null, piano: true, sound: "piano", wait: false,
  waitIdx: 0, waitGot: new Set(), score: 0, pressed: new Map(), sheetDirty: true, lettersDirty: true,
};

const GAME = { on: false, hits: 0, combo: 0, best: 0, t0: 0 };
const FX = [];

// ------------------------------------------------------------------ helpers
function toast(msg, ms = 2600) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
function keyFlats(tonic, mode) { return (mode === "major" ? FLAT_MAJOR : FLAT_MINOR).has(((tonic % 12) + 12) % 12); }
function noteName(p, flats) { return (flats ? FLAT : SHARP)[((p % 12) + 12) % 12]; }
function colorFor(p, flats) { return LETTER_COLOR[noteName(p, flats)[0]]; }
function show(id) {
  for (const s of ["home", "working", "play"]) $("#" + s).hidden = s !== id;
  $("#homeBtn").hidden = id === "home";
}
function setURL(id) {
  const u = new URL(location.href); const had = u.searchParams.get("s");
  if (id) u.searchParams.set("s", id); else u.searchParams.delete("s");
  if (id && !had) history.pushState({ nb: 1 }, "", u); else history.replaceState(history.state, "", u);
}

// ------------------------------------------------------------------ home / submit
function kind() { return $("input[name=kind]:checked")?.value || "auto"; }

if (matchMedia("(max-width: 760px)").matches) $("#url").placeholder = "Paste a video link";
$("#drop").lastChild.textContent = navigator.maxTouchPoints ? " or pick a video from your phone" : " or drop a video file here";
$("#url").addEventListener("input", () => ($("#homeErr").textContent = ""));
$("#linkForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = $("#url").value.trim();
  $("#homeErr").textContent = "";
  if (!url) { $("#homeErr").textContent = "Paste a link first."; $("#url").focus(); return; }
  if (!/^https?:\/\//i.test(url)) { $("#homeErr").textContent = "That doesn't look like a link. It should start with https://"; return; }
  const fd = new FormData(); fd.append("url", url); fd.append("kind", kind());
  submit(fd, null);
});

function wireDrop(label, input) {
  input.addEventListener("change", () => input.files[0] && sendFile(input.files[0]));
  label.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  ["dragenter", "dragover"].forEach((ev) => label.addEventListener(ev, (e) => { e.preventDefault(); label.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => label.addEventListener(ev, (e) => { e.preventDefault(); label.classList.remove("over"); }));
  label.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) sendFile(f); });
}
wireDrop($("#drop"), $("#file"));
$("#drop").addEventListener("click", (e) => { if (e.target === $("#drop")) { e.preventDefault(); $("#file").click(); } });
wireDrop($("#drop2"), $("#file2"));
// dropping anywhere on the home page works too
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", (e) => { e.preventDefault(); if (!$("#home").hidden && e.dataTransfer.files[0]) sendFile(e.dataTransfer.files[0]); });

function sendFile(f) {
  if (!/^(video|audio)\//.test(f.type) && !/\.(mp4|mov|m4v|webm|mkv|mp3|m4a|wav|aac|ogg|flac)$/i.test(f.name)) {
    $("#homeErr").textContent = "That file isn't a video or song. Try an MP4, MOV or MP3."; show("home"); return;
  }
  if (f.size > 95 * 1024 * 1024) { $("#homeErr").textContent = "That file is too big. Keep it under 95 MB, or trim the video first."; show("home"); return; }
  const fd = new FormData(); fd.append("file", f); fd.append("kind", kind());
  submit(fd, f.name);
}

const STEPS = {
  auto: ["Downloading the video", "Listening to the video", "Finding the beat", "Separating the voice from the music", "Finding the notes", "Making easy and medium versions"],
  song: ["Downloading the video", "Listening to the video", "Finding the beat", "Separating the voice from the music", "Finding the melody in the singing", "Working out the chords", "Arranging a full piano cover", "Making easy and medium versions"],
  piano: ["Downloading the video", "Listening to the video", "Finding the beat", "Writing down every piano note", "Making easy and medium versions"],
};

async function submit(fd, filename) {
  show("working");
  $("#workErr").hidden = true;
  document.querySelector(".mini-kb").hidden = false; document.querySelector(".bar").hidden = false; $("#workMeta").hidden = false;
  $("#workTitle").textContent = filename ? filename.replace(/\.[^.]+$/, "") : "Getting your video…";
  $("#workStep").textContent = filename ? "Uploading…" : "Starting";
  $("#workBar").style.width = "2%";
  const k = fd.get("kind");
  const steps = STEPS[k].filter((s) => !(filename && s.startsWith("Downloading")));
  $("#steps").innerHTML = steps.map((s) => `<li>${s}</li>`).join("");
  try {
    const job = await upload(fd);
    poll(job.id);
  } catch (err) {
    fail(err.message || "Couldn't reach Notebeam. Check your internet and try again.");
  }
}

function upload(fd) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", "api/jobs");
    x.upload.onprogress = (e) => {
      if (e.lengthComputable && fd.get("file")) {
        const p = e.loaded / e.total;
        $("#workStep").textContent = `Uploading… ${Math.round(p * 100)}%`;
        $("#workBar").style.width = `${2 + p * 6}%`;
      }
    };
    x.onload = () => {
      let body = {}; try { body = JSON.parse(x.responseText); } catch {}
      if (x.status >= 200 && x.status < 300) resolve(body); else reject(new Error(body.detail || "Something went wrong. Please try again."));
    };
    x.onerror = () => reject(new Error("Couldn't reach Notebeam. Check your internet and try again."));
    x.send(fd);
  });
}

async function poll(id) {
  setURL(id);
  $("#workErr").hidden = true;
  for (const el of [document.querySelector(".mini-kb"), $("#warm"), document.querySelector(".bar"), $("#workMeta")]) el.hidden = false;
  let started = Date.now();
  for (;;) {
    let st;
    try {
      const r = await fetch(`api/jobs/${id}`);
      st = await r.json();
      if (!r.ok) throw new Error(st.detail || "Couldn't find that song.");
    } catch (e) { fail(e.message); return; }
    if (st.title) $("#workTitle").textContent = st.title;
    if (st.status === "done") { saveRecent(st); openResult(st); return; }
    if (st.status === "error") { fail(st.error, st.blocked); return; }
    if (st.status === "queued") {
      $("#workStep").textContent = st.position > 1 ? `Waiting in line: ${st.position - 1} song${st.position > 2 ? "s" : ""} ahead of you` : "Up next…";
    } else {
      $("#workStep").textContent = st.step || "Working";
      $("#workBar").style.width = `${Math.max(4, Math.round((st.progress || 0) * 100))}%`;
      const items = $$("#steps li"); const idx = items.findIndex((li) => li.textContent === st.step);
      if (idx >= 0) items.forEach((li, i) => { li.className = i < idx ? "done" : i === idx ? "now" : ""; });
      else if (/notes|piano note|melody/i.test(st.step || "")) {
        const j = items.findIndex((li) => /Finding the notes|piano note|melody/.test(li.textContent));
        items.forEach((li, i) => { li.className = i < j ? "done" : i === j ? "now" : ""; });
      }
    }
    const secs = Math.round((Date.now() - started) / 1000);
    $("#workMeta").textContent = secs > 8 ? `${secs}s · usually about a minute` : "Usually about a minute";
    await new Promise((r) => setTimeout(r, 900));
  }
}

function fail(msg, blocked) {
  show("working");
  $("#steps").hidden = true;
  $("#workErr").hidden = false;
  document.querySelector(".mini-kb").hidden = true; $("#warm").hidden = true; document.querySelector(".bar").hidden = true; $("#workMeta").hidden = true;
  if (/^Getting|^Opening/.test($("#workTitle").textContent)) $("#workTitle").textContent = "";
  $("#workStep").textContent = "";
  $("#workBar").style.width = "0%";
  $("#errTitle").textContent = blocked ? "That site wouldn't share the video" : "That didn't work";
  $("#errMsg").textContent = msg;
  $("#blockedHelp").hidden = !blocked;
  setURL(null);
}
$("#errBack").addEventListener("click", () => goHome());
$("#homeBtn").addEventListener("click", () => (history.state?.nb ? history.back() : goHome()));
// the phone's own back button (and the browser's) goes back to Home too
addEventListener("popstate", () => {
  const id = new URL(location.href).searchParams.get("s");
  if (!id) goHome(true); else if (id !== S.jobId || $("#play").hidden) { show("working"); $("#steps").innerHTML = ""; poll(id); }
});
$("#logo").addEventListener("click", (e) => { e.preventDefault(); goHome(); });
const HOME_TITLE = document.title;
function goHome(fromHistory) {
  document.title = HOME_TITLE;
  const v = $("#media"); v.pause();
  if (!fromHistory) setURL(null); show("home"); renderRecent(); $("#url").value = ""; $("#file").value = ""; $("#file2").value = "";
}

// sample songs: hide any the server doesn't have
for (const b of $$(".sample")) {
  b.onclick = () => { show("working"); $("#workTitle").textContent = (b.querySelector("b") || b).textContent; $("#steps").innerHTML = ""; poll(b.dataset.id); };
  fetch(`api/jobs/${b.dataset.id}`).then((r) => (r.ok ? r.json() : Promise.reject())).then((st) => { if (b.id === "demoCard" && st.result) startDemo(st.result); addStars(b, st.id); })
    .catch(() => { b.remove(); if (b.id === "demoCard") $("#demo").remove(); });
  b.querySelector("img").onerror = (e) => e.target.replaceWith(Object.assign(document.createElement("div"), { className: "ph" }));
}

// a real preview on the home page: the sample's Easy notes falling onto a keyboard
function startDemo(R) {
  const c = $("#demo"); const ctx = c.getContext("2d");
  const all = (R.levels.easy || []).filter((n) => n.s >= 5);
  if (!all.length) return;
  const t0 = all[0].s - 1, loopLen = Math.min(16, all[all.length - 1].e - t0);
  const notes = all.filter((n) => n.s < t0 + loopLen + 3);
  let lo = Math.min(...notes.map((n) => n.p)), hi = Math.max(...notes.map((n) => n.p));
  lo -= 1; hi += 1; while (isBlack(lo)) lo--; while (isBlack(hi)) hi++;
  const flats = R.key.flats; const start = performance.now();
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  function frame(now) {
    if ($("#home").hidden) { requestAnimationFrame(frame); return; }
    const dpr = devicePixelRatio; const r = c.getBoundingClientRect();
    if (c.width !== Math.round(r.width * dpr)) { c.width = Math.round(r.width * dpr); c.height = Math.round(r.height * dpr); }
    const W = c.width, H = c.height; ctx.clearRect(0, 0, W, H);
    const t = t0 + (reduce ? 6 : ((now - start) / 1000) % loopLen);
    const { pos } = keyLayout(W, lo, hi); const kbH = H * 0.3, top = H - kbH, look = 2.6, pps = top / look;
    const active = new Map();
    ctx.textAlign = "center"; ctx.textBaseline = "bottom";
    for (const n of notes) {
      if (n.s > t + look) break; if (n.e < t) continue; const k = pos.get(n.p); if (!k) continue;
      const y1 = Math.min(top, top - (n.s - t) * pps), y0 = Math.max(0, top - (n.e - t) * pps); if (y1 <= y0) continue;
      const col = colorFor(n.p, flats); if (n.s <= t) active.set(n.p, col);
      const pad = 2 * dpr; ctx.fillStyle = col; ctx.beginPath(); ctx.roundRect(k.x + pad, y0, k.w - pad * 2, y1 - y0, 5 * dpr); ctx.fill();
      if (y1 - y0 > 15 * dpr && !k.black) { ctx.fillStyle = "#140f26"; ctx.font = `700 ${12 * dpr}px DM Sans`; ctx.fillText(noteName(n.p, flats), k.x + k.w / 2, y1 - 3 * dpr); }
    }
    ctx.fillStyle = "rgba(255,216,77,.6)"; ctx.fillRect(0, top - 2 * dpr, W, 2 * dpr);
    for (const [p, k] of pos) if (!k.black) { ctx.fillStyle = active.get(p) || "#f7f5ff"; ctx.fillRect(k.x + 0.5 * dpr, top, k.w - dpr, kbH); }
    for (const [p, k] of pos) if (k.black) { ctx.fillStyle = active.get(p) || "#1a1630"; ctx.fillRect(k.x, top, k.w, kbH * 0.6); }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

// ------------------------------------------------------------------ profiles: each player's own songs, kept on this device only
// Nothing about who made what is ever sent to the server, and there's no shared "made by others" list.
// A shared phone or iPad can hold several players; "Move my songs" carries a player's list in a link
// whose #fragment never leaves the browser (servers don't see it).
const PF_KEY = "nb_profiles";
const PF_COLORS = ["#5b8cff", "#ff5a5f", "#4cd97b", "#ffd84d", "#b07cff", "#ff9f43", "#3dd6d0"];
const MAX_SONGS = 30;
function pfLoad() {
  let d; try { d = JSON.parse(localStorage.getItem(PF_KEY) || "null"); } catch { d = null; }
  if (!d || !Array.isArray(d.list) || !d.list.length) { // first visit, or moving over from the old one-list version
    const old = (k, f) => { try { return JSON.parse(localStorage.getItem(k) || f); } catch { return JSON.parse(f); } };
    const p = { id: pfNewId(), name: (localStorage.getItem("nb_name") || "").trim(), color: PF_COLORS[0], songs: old("nb_recent", "[]"), best: old("nb_best", "{}") };
    d = { active: p.id, list: [p] };
    localStorage.setItem(PF_KEY, JSON.stringify(d));
    for (const k of ["nb_name", "nb_recent", "nb_best"]) localStorage.removeItem(k);
  }
  if (!d.list.some((p) => p.id === d.active)) d.active = d.list[0].id;
  return d;
}
function pfNewId() { return Math.random().toString(36).slice(2, 9); }
let PF = pfLoad();
function pfSave() { localStorage.setItem(PF_KEY, JSON.stringify(PF)); }
function me() { return PF.list.find((p) => p.id === PF.active); }
function getRecent() { return me().songs || []; }
function getBest() { return me().best || {}; }
function saveRecent(st) {
  const p = me(); const list = (p.songs || []).filter((r) => r.id !== st.id);
  list.unshift({ id: st.id, title: st.result?.title || st.title || "Song", at: Date.now() });
  p.songs = list.slice(0, MAX_SONGS); pfSave();
}
const SAMPLE_IDS = new Set([...document.querySelectorAll("#samples .card")].map((c) => c.dataset.id));
function songCard(r) {
  const b = document.createElement("button"); b.className = "card";
  const img = document.createElement("img"); img.src = `api/jobs/${r.id}/poster.jpg`; img.alt = ""; img.loading = "lazy";
  img.onerror = () => img.replaceWith(Object.assign(document.createElement("div"), { className: "ph" }));
  const t = document.createElement("b"); t.textContent = r.title;
  b.append(img, t); addStars(b, r.id);
  b.onclick = () => { show("working"); $("#workTitle").textContent = r.title; $("#steps").innerHTML = ""; poll(r.id); };
  return b;
}
function renderRecent() {
  const list = getRecent().filter((r) => !SAMPLE_IDS.has(r.id));
  const n = me().name;
  $("#recentH").textContent = n ? `${n}'s songs` : "Your songs";
  $("#recentWrap").hidden = !list.length;
  $("#recent").replaceChildren(...list.map(songCard));
  for (const c of $$("#samples .card")) addStars(c, c.dataset.id);
  paintName();
}

// ------------------------------------------------------------------ beat map
let BEATS = [];
function timeToBeat(t) {
  const b = BEATS; if (!b.length) return 0;
  if (t <= b[0]) return (t - b[0]) / (b[1] - b[0]);
  if (t >= b[b.length - 1]) return b.length - 1 + (t - b[b.length - 1]) / (b[b.length - 1] - b[b.length - 2]);
  let lo = 0, hi = b.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (b[m] <= t) lo = m; else hi = m; }
  return lo + (t - b[lo]) / (b[hi] - b[lo]);
}
function beatToTime(x) {
  const b = BEATS; const i = Math.floor(x);
  if (i < 0) return b[0] + x * (b[1] - b[0]);
  if (i >= b.length - 1) return b[b.length - 1] + (x - (b.length - 1)) * (b[b.length - 1] - b[b.length - 2]);
  return b[i] + (x - i) * (b[i + 1] - b[i]);
}

// ------------------------------------------------------------------ open a result
const video = $("#media");
function openResult(st) {
  const R = st.result; S.jobId = st.id; S.result = R; BEATS = R.beats;
  show("play");
  $("#songTitle").textContent = R.title; $("#songTitle").title = R.title;
  document.title = `${R.title} · Notebeam`;
  const mt = R.meter || { num: R.beatsPerBar, den: 4 };
  $("#bpmChip").innerHTML = `<b>${Math.round(R.bpm)}</b> bpm · ${mt.num}/${mt.den}`;
  songColour(st.id);
  S.level = "full"; S.keyAuto = true; // one version of the notes: the full song (kids found Easy/Medium/Full confusing) S.hands = { L: true, R: true }; S.loop = null; S.loopArm = null;
  applyAutoKey();
  $("#keyRow").hidden = R.key.easyShift === 0;
  video.src = `api/jobs/${st.id}/media`;
  video.playbackRate = S.rate;
  video.preservesPitch = true;
  $("#vidwrap").classList.toggle("audio-only", /\.(mp3|m4a|wav|aac|ogg|flac)$/i.test(st.media || ""));
  video.addEventListener("loadedmetadata", () => { $("#timeEnd").textContent = fmt(video.duration || R.duration); }, { once: true });
  $("#timeEnd").textContent = fmt(R.duration);
  rebuild();
  setSound(S.soundChosen || (R.kind === "song" ? "piano" : "orig"));
  setView(S.view);
  updateLoopUI();
}

function applyAutoKey() {
  // beginners get white keys on Easy/Medium; Full stays like the video
  if (!S.keyAuto) return;
  const easy = S.level !== "full" && S.result.key.easyShift !== 0;
  S.keyMode = easy ? "easy" : "orig"; S.shift = easy ? S.result.key.easyShift : 0;
}

function rebuild() {
  const R = S.result;
  const tonic = (R.key.tonic + S.shift + 120) % 12;
  S.flats = keyFlats(tonic, R.key.mode);
  $("#keyChip").innerHTML = `Key <b>${noteName(tonic, S.flats)} ${R.key.mode}</b>`;
  const raw = R.levels[S.level] || [];
  S.notes = raw.filter((n) => S.hands[n.h]).map((n) => ({ ...n, p: n.p + S.shift }));
  S.notes.sort((a, b) => a.s - b.s || a.p - b.p);
  GAME.on = false; $("#hud").hidden = true;
  S.allNotes = raw.map((n) => ({ ...n, p: n.p + S.shift }));
  // what the Piano sound plays: the full arrangement, in the same key as the screen
  S.pianoNotes = (R.levels.full || raw).map((n) => ({ ...n, p: n.p + S.shift })).sort((a, b) => a.s - b.s);
  S.pianoPerf = performNotes(S.pianoNotes).sort((a, b) => a.s - b.s);
  schedUntil = -1;
  // keyboard range from all notes in this level (keeps the keyboard steady when toggling hands)
  let lo = 60, hi = 72;
  if (S.allNotes.length) { lo = Math.min(...S.allNotes.map((n) => n.p)); hi = Math.max(...S.allNotes.map((n) => n.p)); }
  lo = Math.max(21, lo - 2); hi = Math.min(108, hi + 2);
  while (hi - lo < 24) { if (lo > 21) lo--; if (hi < 108) hi++; if (lo === 21 && hi === 108) break; }
  while (isBlack(lo)) lo--; while (isBlack(hi)) hi++;
  S.range = [lo, hi];
  S.chords = (R.chords || []).map((c) => ({ ...c, label: noteName(c.root + S.shift, S.flats) + (c.quality || "") }));
  $$("#levelSeg button").forEach((b) => b.classList.toggle("on", b.dataset.level === S.level));
  $$("#keySeg button").forEach((b) => b.classList.toggle("on", b.dataset.key === S.keyMode));
  $$("#handSeg button").forEach((b) => b.setAttribute("aria-pressed", String(S.hands[b.dataset.hand])));
  $("#handRow").hidden = S.level === "easy";
  $("#tVal").textContent = S.shift > 0 ? `+${S.shift}` : String(S.shift);
  S.sheetDirty = true; S.lettersDirty = true;
  resetWait();
  if (S.view === "sheet") renderSheet();
  if (S.view === "letters") renderLetters();
  const easyN = (R.levels.easy || []).length;
  void easyN;
}

$("#levelSeg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; S.level = b.dataset.level; if (S.level === "easy") S.hands = { L: true, R: true }; applyAutoKey(); rebuild(); });
$("#keySeg").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.keyAuto = false; S.keyMode = b.dataset.key; S.shift = S.keyMode === "easy" ? S.result.key.easyShift : 0; rebuild();
  if (S.keyMode === "easy" && S.sound === "orig") toast("Moved to white keys, so it sounds a little higher or lower than the video.");
});
$("#tDown").onclick = () => { S.keyAuto = false; S.shift = Math.max(-12, S.shift - 1); S.keyMode = S.shift === S.result.key.easyShift && S.shift ? "easy" : S.shift === 0 ? "orig" : "custom"; rebuild(); };
$("#tUp").onclick = () => { S.keyAuto = false; S.shift = Math.min(12, S.shift + 1); S.keyMode = S.shift === S.result.key.easyShift && S.shift ? "easy" : S.shift === 0 ? "orig" : "custom"; rebuild(); };
$("#handSeg").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return; const h = b.dataset.hand;
  S.hands[h] = !S.hands[h]; if (!S.hands.L && !S.hands.R) S.hands[h === "L" ? "R" : "L"] = true; rebuild();
});

$("#startCard").onclick = () => togglePlay();
$$(".views button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
function setView(v) {
  S.view = v;
  $$(".views button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === v)));
  $("#viewFall").hidden = v !== "fall"; $("#viewSheet").hidden = v !== "sheet"; $("#viewLetters").hidden = v !== "letters";
  $("#play").classList.toggle("docview", v !== "fall"); // sheet + letters: the notes use the whole page
  // the video lives in the play-along view; keep it playing (sound) in other views
  if (v === "sheet") renderSheet();
  if (v === "letters") renderLetters();
  resizeFall();
}



// ------------------------------------------------------------------ popovers (options, download, sound)
function closePops(except) {
  for (const b of $$(".popbtn")) { if (b === except) continue; b.setAttribute("aria-expanded", "false"); $("#" + b.dataset.pop).hidden = true; }
}
for (const b of $$(".popbtn")) b.addEventListener("click", (e) => {
  e.stopPropagation(); const m = $("#" + b.dataset.pop); const open = m.hidden; closePops(b);
  m.hidden = !open; b.setAttribute("aria-expanded", String(open));
});
document.addEventListener("click", (e) => { if (!e.target.closest(".pop")) closePops(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePops(); });
function setMenu() { closePops(); }

// ------------------------------------------------------------------ downloads
// Sheet music PDF: the server makes it (A4 pages, only the music) and the button is a plain link to that file,
// so phones download it the normal way. iPhone in-app browsers (Instagram, Snapchat, TikTok…) can't save files,
// so there it opens in the built-in PDF viewer instead, where Share → Save to Files works.
const UA = navigator.userAgent;
const IS_IOS = /iPhone|iPad|iPod/.test(UA) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const IS_ANDROID = /Android/.test(UA);
const IN_APP = /FBAN|FBAV|FB_IAB|Instagram|Snapchat|musical_ly|BytedanceWebview|TikTok|Line\/|LinkedInApp|Pinterest|Twitter|GSA\//.test(UA);
const PDF_INLINE = IS_IOS && IN_APP;
let pdfWarm = { key: "", p: null, ok: null };
function pdfUrl(extra = "") {
  const letters = $("#letterNames").checked ? 1 : 0;
  return `api/jobs/${S.jobId}/sheet.pdf?shift=${S.shift}&letters=${letters}&dl=${PDF_INLINE ? 0 : 1}${extra}`;
}
function warmPdf() { // make the file while the kid is still looking at the menu, so the tap downloads at once
  const key = pdfUrl();
  if (pdfWarm.key === key && pdfWarm.ok !== false) return pdfWarm.p;
  const w = { key, ok: null }; pdfWarm = w;
  w.p = fetch(pdfUrl("&warm=1")).then((r) => (w.ok = r.ok)).catch(() => (w.ok = false));
  return w.p;
}
function syncPdfLink() {
  const a = $("#dlPrint"); if (!S.jobId) return;
  a.href = pdfUrl();
  const name = `${(S.result?.title || "song").replace(/[\\/:*?"<>|]+/g, "").trim().slice(0, 60) || "song"} - piano sheet music.pdf`;
  if (PDF_INLINE) a.removeAttribute("download"); else a.download = name;
}
$("#dlBtn").addEventListener("click", () => { syncPdfLink(); warmPdf(); });
$("#dlPrint").addEventListener("click", async (e) => {
  syncPdfLink();
  if (pdfWarm.key === pdfUrl() && pdfWarm.ok === false) { // server couldn't make it: never send the kid to an error page
    e.preventDefault(); toast("Getting it ready, tap again in a moment"); pdfWarm.ok = null; pdfWarm.key = ""; warmPdf(); return;
  }
  setTimeout(() => setMenu(false), 0);
  toast(PDF_INLINE ? "Opening your sheet music… tap Share → Save to Files to keep it"
    : IS_IOS ? "Downloading… find it in the Files app → Downloads"
    : IS_ANDROID ? "Downloading… it'll be in your Downloads"
    : "Downloading your sheet music…", 6000);
});
$("#dlShare").onclick = async () => {
  setMenu(false);
  const u = new URL(location.hostname.endsWith("trycloudflare.com") ? "https://notebeam.github.io/" : location.href); u.search = `?s=${S.jobId}`;
  try { await navigator.clipboard.writeText(u.toString()); toast("Link copied. Send it to a friend!"); } catch { prompt("Copy this link:", u.toString()); }
};

// ------------------------------------------------------------------ audio: piano sampler
let sampler = null, samplerReady = false, schedUntil = -1;
const SALAMANDER = ["A0", "C1", "Ds1", "Fs1", "A1", "C2", "Ds2", "Fs2", "A2", "C3", "Ds3", "Fs3", "A3", "C4", "Ds4", "Fs4", "A4", "C5", "Ds5", "Fs5", "A5", "C6", "Ds6", "Fs6", "A6", "C7", "Ds7", "Fs7", "A7", "C8"];
// a grand piano in a small room: sampler -> soft EQ -> room reverb -> gentle glue -> limiter
async function buildPiano(dest, onload) {
  const urls = {}; for (const n of SALAMANDER) urls[n.replace("s", "#")] = `${n}.mp3`;
  const s = new Tone.Sampler({ urls, baseUrl: new URL("vendor/salamander/", location.href).href, release: 1.6, curve: "exponential", onload });
  const eq = new Tone.EQ3({ low: 1.5, mid: -1, high: -2.5, lowFrequency: 220, highFrequency: 3200 });
  const room = new Tone.Reverb({ decay: 2.6, preDelay: 0.012, wet: 0.24 });
  const glue = new Tone.Compressor({ threshold: -18, ratio: 2.5, attack: 0.02, release: 0.25 });
  const lim = new Tone.Limiter(-1);
  const boost = new Tone.Gain(Tone.dbToGain(15)); // bring it up to normal music loudness (phone speakers!)
  s.connect(eq); eq.connect(room); room.connect(glue); glue.connect(boost); boost.connect(lim);
  if (dest) lim.connect(dest); else lim.toDestination();
  await room.ready;
  s.volume.value = -2;
  return s;
}
// Phones only allow sound that is switched on inside a tap, and iPhones on silent mute
// web audio unless the page says it is playing music. unlockAudio() runs at the start of
// every tap/click, before anything else, so the piano is never left switched off.
let silentEl = null;
function unlockAudio() {
  try { if (navigator.audioSession && navigator.audioSession.type !== "playback") navigator.audioSession.type = "playback"; } catch {}
  try { const c = Tone.getContext(); if (c.state !== "running") { c.resume(); Tone.start(); } } catch {}
  // older iPhones: a (silent) media element playing puts the page in "music" mode, so the
  // silent switch doesn't mute the piano
  if (!silentEl) {
    const n = 4410, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const w = (o, str) => [...str].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
    w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
    v.setUint16(22, 1, true); v.setUint32(24, 44100, true); v.setUint32(28, 88200, true); v.setUint16(32, 2, true);
    v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, n * 2, true);
    silentEl = new Audio(URL.createObjectURL(new Blob([buf], { type: "audio/wav" })));
    silentEl.loop = true; silentEl.setAttribute("playsinline", ""); silentEl.preload = "auto";
  }
  if (silentEl.paused) silentEl.play().catch(() => {});
}
["pointerdown", "touchend", "click", "keydown"].forEach((ev) => document.addEventListener(ev, unlockAudio, { capture: true, passive: true }));
document.addEventListener("visibilitychange", () => { if (document.hidden && silentEl) silentEl.pause(); });

async function ensurePiano() {
  if (sampler) { if (Tone.getContext().state !== "running") await Tone.start(); return; }
  await Tone.start();
  sampler = await buildPiano(null, () => (samplerReady = true));
}

// how a pianist would actually play the arrangement: sustain pedal changed with the harmony,
// a legato right hand, accents on strong beats, a softer left hand, tiny human timing.
function performNotes(raw) {
  const R = S.result; if (!R) return [];
  const bpb = R.beatsPerBar || 4, origin = R.origin || 0;
  const pedal = new Set();
  for (const c of R.chords || []) pedal.add(Math.round(c.beat * 4) / 4);
  for (let b = origin; b < (R.beats || []).length + bpb; b += bpb) pedal.add(Math.round(b * 4) / 4);
  const marks = [...pedal].sort((a, b) => a - b);
  const nextMark = (b) => { let lo = 0, hi = marks.length; while (lo < hi) { const m = (lo + hi) >> 1; if (marks[m] <= b + 0.01) lo = m + 1; else hi = m; } return lo < marks.length ? marks[lo] : b + bpb; };
  const notes = raw.map((n) => ({ ...n })).sort((a, b) => a.s - b.s || a.p - b.p);
  const mel = notes.filter((n) => n.h === "R" && (n.v || 80) >= 85);
  const melNext = new Map(); mel.forEach((n, i) => melNext.set(n, mel[i + 1]));
  let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) - 0.5;
  return notes.map((n) => {
    const pedalEnd = Math.min(nextMark(n.b), n.b + 2 * bpb);
    let endB;
    if (n.h === "L") endB = Math.max(n.b + n.d, pedalEnd);
    else if (melNext.has(n)) { const nx = melNext.get(n); endB = Math.max(n.b + n.d, Math.min(pedalEnd, nx ? nx.b + 0.15 : pedalEnd)); }
    else endB = Math.max(n.b + n.d, pedalEnd);
    const pos = (((n.b - origin) % bpb) + bpb) % bpb;
    let vel = (n.v || 80) / 127;
    if (Math.abs(pos) < 0.01) vel += 0.07; else if (Math.abs(pos - bpb / 2) < 0.01) vel += 0.03; else if (Math.abs(pos - Math.round(pos)) > 0.01) vel -= 0.05;
    if (n.h === "L") vel *= 0.78;
    vel = Math.max(0.12, Math.min(0.95, vel + rnd() * 0.06));
    const lag = n.h === "L" ? Math.abs(rnd()) * 0.012 : rnd() * 0.006;
    return { p: n.p, s: n.s + lag, d: Math.max(0.15, beatToTime(endB) - n.s), v: vel };
  });
}

// render the piano version to audio, offline (for saving it, and for testing how it sounds)
async function renderPiano(t0 = 0, t1 = null) {
  const notes = S.pianoPerf || []; if (!notes.length) return new Float32Array(0);
  t1 = t1 ?? (notes[notes.length - 1].s + notes[notes.length - 1].d);
  const sel = notes.filter((n) => n.s >= t0 && n.s < t1);
  const buf = await Tone.Offline(async (ctx) => {
    const s = await buildPiano(null);
    await Tone.loaded();
    for (const n of sel) s.triggerAttackRelease(midiToTone(n.p), n.d, n.s - t0, n.v);
  }, t1 - t0 + 3, 1, 44100);
  return buf.getChannelData(0);
}
function midiToTone(p) { return SHARP[p % 12] + (Math.floor(p / 12) - 1); }
function pianoPlay(p, dur, vel = 80) { if (samplerReady) sampler.triggerAttackRelease(midiToTone(p), Math.max(0.12, dur), undefined, Math.min(1, 0.35 + vel / 160)); }

// what you hear: the piano version (our arrangement played on a real piano sample) or the video's own sound
function setSound(mode) {
  S.sound = mode; S.piano = mode === "piano"; video.muted = mode !== "orig";
  $$("#soundSeg button").forEach((b) => { const on = b.dataset.sound === mode; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); });
  if (S.piano) ensurePiano(); else if (sampler) sampler.releaseAll();
  schedUntil = -1;
}
$$("#soundSeg button").forEach((b) => (b.onclick = () => { S.soundChosen = b.dataset.sound; setSound(b.dataset.sound); }));
$("#speed").onchange = (e) => { S.rate = +e.target.value; video.playbackRate = S.rate; };
$("#vidSize").onclick = () => { $("#viewFall").classList.toggle("big"); resizeFall(); };

// ------------------------------------------------------------------ transport
const playBtn = $("#playBtn");
// very short phones: if the keyboard ends under the fixed controls, scroll it into view
function keepKeysVisible() {
  const t = document.querySelector(".transport"); if (!t || getComputedStyle(t).position !== "fixed" || $("#viewFall").hidden) return;
  const gap = fall.getBoundingClientRect().bottom - t.getBoundingClientRect().top + 8;
  if (gap > 0) window.scrollBy({ top: gap, behavior: "smooth" });
}
async function togglePlay() {
  if (video.paused) {
    keepKeysVisible();
    if (S.piano || S.wait) { await ensurePiano(); if (!samplerReady) { toast("Getting the piano ready…"); await Tone.loaded(); } }
    schedUntil = -1;
    if (S.loop && (video.currentTime < S.loop[0] || video.currentTime > S.loop[1])) video.currentTime = S.loop[0];
    try { await video.play(); } catch (e) { if (e.name !== "AbortError") toast("Tap play again to start the sound."); }
  } else video.pause();
}
playBtn.onclick = togglePlay;
video.addEventListener("play", () => { playBtn.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-pause"/></svg>'; playBtn.setAttribute("aria-label", "Pause"); });
video.addEventListener("pause", () => { if (sampler) sampler.releaseAll(); });
video.addEventListener("pause", () => { playBtn.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-play"/></svg>'; playBtn.setAttribute("aria-label", "Play"); });
video.addEventListener("ended", () => { if (S.loop) { video.currentTime = S.loop[0]; video.play().catch(() => {}); } else finishRun(); });
video.addEventListener("play", () => { if (!GAME.on) startRun(); });

const scrub = $("#scrub");
function dur() { return video.duration || S.result?.duration || 1; }
function seekFromEvent(e) { const r = scrub.getBoundingClientRect(); const x = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); video.currentTime = x * dur(); resetWait(); }
scrub.addEventListener("pointerdown", (e) => { scrub.setPointerCapture(e.pointerId); seekFromEvent(e); scrub.onpointermove = seekFromEvent; });
scrub.addEventListener("pointerup", () => (scrub.onpointermove = null));

$("#loopBtn").onclick = () => {
  const t = video.currentTime;
  if (S.loop) { S.loop = null; S.loopArm = null; toast("Loop off"); }
  else if (S.loopArm == null) { S.loopArm = t; toast("Loop start set. Press Loop again where it should end."); }
  else { const a = Math.min(S.loopArm, t), b = Math.max(S.loopArm, t); if (b - a < 1) { toast("Play a bit further, then press Loop again."); return; } S.loop = [a, b]; S.loopArm = null; video.currentTime = a; toast(`Looping ${fmt(a)}–${fmt(b)}`); }
  updateLoopUI();
};
function updateLoopUI() {
  const el = $("#scrubLoop");
  $("#loopBtn").classList.toggle("armed", S.loopArm != null);
  $("#loopBtn").setAttribute("aria-pressed", String(!!S.loop));
  if (!S.loop) { el.hidden = true; return; }
  el.hidden = false; el.style.left = `${(S.loop[0] / dur()) * 100}%`; el.style.width = `${((S.loop[1] - S.loop[0]) / dur()) * 100}%`;
}

document.addEventListener("keydown", (e) => {
  if ($("#play").hidden || e.target.matches("input, select, textarea")) return;
  if (e.code === "Space") { e.preventDefault(); togglePlay(); return; }
  if (e.key === "ArrowLeft") { video.currentTime = Math.max(0, video.currentTime - 5); resetWait(); return; }
  if (e.key === "ArrowRight") { video.currentTime = Math.min(dur(), video.currentTime + 5); resetWait(); return; }
  const p = typedKey(e); if (p != null && !e.repeat) { e.preventDefault(); noteOn(p, 90, "kb"); }
});
document.addEventListener("keyup", (e) => { const p = typedKey(e); if (p != null) noteOff(p); });
const KB = "awsedftgyhujk"; let kbOctave = 60;
function typedKey(e) {
  if (e.metaKey || e.ctrlKey || e.altKey) return null;
  const k = e.key.toLowerCase();
  if (k === "z" && e.type === "keydown") { kbOctave = Math.max(36, kbOctave - 12); toast(`Computer keys: C${kbOctave / 12 - 1}`); return null; }
  if (k === "x" && e.type === "keydown") { kbOctave = Math.min(84, kbOctave + 12); toast(`Computer keys: C${kbOctave / 12 - 1}`); return null; }
  const i = KB.indexOf(k); return i >= 0 ? kbOctave + i : null;
}

// ------------------------------------------------------------------ live input: MIDI keyboard + computer keys
function noteOn(p, vel, src) {
  S.pressed.set(p, performance.now());
  judge(p, src);
  if (src !== "midi-thru") { ensurePiano().then(() => pianoPlay(p, 0.6, vel)); }
  if (S.wait) checkWait(p);
}
function noteOff(p) { S.pressed.delete(p); }
if (navigator.requestMIDIAccess) {
  navigator.requestMIDIAccess().then((acc) => {
    const hook = () => { for (const inp of acc.inputs.values()) inp.onmidimessage = onMidi; };
    hook(); acc.onstatechange = (e) => { hook(); if (e.port.type === "input" && e.port.state === "connected") toast(`${e.port.name || "Keyboard"} connected`); };
  }).catch(() => {});
}
function onMidi(m) {
  const [st, p, v] = m.data; const cmd = st & 0xf0;
  if (cmd === 0x90 && v > 0) { S.pressed.set(p, performance.now()); judge(p, "midi"); if (S.wait) checkWait(p); }
  else if (cmd === 0x80 || (cmd === 0x90 && v === 0)) noteOff(p);
}

// ------------------------------------------------------------------ wait mode
$("#waitBtn").onclick = async () => {
  S.wait = !S.wait; $("#waitBtn").setAttribute("aria-pressed", String(S.wait));
  resetWait();
  if (S.wait) {
    await ensurePiano(); toast("The song stops until you play the right keys. Any octave is fine.");
    if (S.view !== "fall") setView("fall");
    const first = S.notes[0]; if (first && video.currentTime < first.s - 2) { video.currentTime = Math.max(0, first.s - 1.5); resetWait(); }
  }
  else $("#waitMsg").hidden = true;
};
function resetWait() {
  const t = video.currentTime;
  S.waitIdx = S.notes.findIndex((n) => n.s >= t - 0.01); if (S.waitIdx < 0) S.waitIdx = S.notes.length;
  S.waitGot = new Set(); $("#waitMsg").hidden = true;
}
function waitGroup() {
  const g = []; const first = S.notes[S.waitIdx]; if (!first) return g;
  for (let i = S.waitIdx; i < S.notes.length && S.notes[i].s - first.s < 0.06; i++) g.push(S.notes[i]);
  return g;
}
function checkWait(p) {
  const g = waitGroup(); if (!g.length) return;
  if (video.currentTime < g[0].s - 0.35) return; // too early, ignore
  for (const n of g) if ((n.p - p) % 12 === 0) S.waitGot.add(n.p % 12);
  const need = new Set(g.map((n) => ((n.p % 12) + 12) % 12));
  if ([...need].every((pc) => S.waitGot.has(pc))) {
    S.score += g.length;
    S.waitIdx += g.length; S.waitGot = new Set(); $("#waitMsg").hidden = true;
    if (video.paused && S.waitHeld) { S.waitHeld = false; video.play().catch(() => {}); }
  }
}

// ------------------------------------------------------------------ main loop
let lastT = 0;
function tick() {
  requestAnimationFrame(tick);
  if ($("#play").hidden || !S.result) return;
  const t = video.currentTime;
  // loop
  if (S.loop && !video.paused && t >= S.loop[1]) { video.currentTime = S.loop[0]; lastT = S.loop[0]; resetWait(); return; }
  // wait mode: hold at the next note group
  if (S.wait && !video.paused) {
    const g = waitGroup();
    if (g.length && t >= g[0].s) {
      video.pause(); S.quietSeek = true; video.currentTime = g[0].s; S.waitHeld = true;
      $("#waitNotes").textContent = [...new Set(g.map((n) => noteName(n.p, S.flats)))].join(" + ");
      $("#waitMsg").hidden = false;
    }
  }
  // piano playback of the notes
  if (GAME.on && !video.paused && S.notes.length && t > S.notes[S.notes.length - 1].e + 1.5 && !S.loop) { video.pause(); finishRun(); }
  // piano version: schedule a little ahead on the audio clock so the timing stays tight
  if (S.piano && !video.paused && samplerReady) {
    if (schedUntil < 0 || t < schedUntil - 0.6 || t > schedUntil + 0.6) schedUntil = t;
    const until = t + 0.2 * S.rate, now = Tone.now();
    for (const n of S.pianoPerf) {
      if (n.s >= until) break;
      if (n.s >= schedUntil) sampler.triggerAttackRelease(midiToTone(n.p), n.d / S.rate, now + Math.max(0, (n.s - t) / S.rate), n.v);
    }
    schedUntil = until;
  }
  lastT = t;
  // start card before the notes begin
  const first = S.notes[0];
  const showStart = video.paused && !S.waitHeld && first && t < first.s - 0.3 && S.view === "fall";
  if ($("#startCard").hidden === !!showStart) {
    $("#startCard").hidden = !showStart;
    if (showStart) $("#startSub").textContent = first.s > 2 ? `Notes start at ${fmt(first.s)}` : (matchMedia("(pointer: fine)").matches ? "or the space bar" : "then tap the keys along");
  }
  // transport ui
  const d = dur(); const x = (t / d) * 100;
  $("#scrubFill").style.width = `${x}%`; $("#scrubKnob").style.left = `${x}%`; $("#timeNow").textContent = fmt(t);
  // chord now
  const ch = currentChord(t);
  const nx = (S.chords || []).find((k) => k.time > t + 0.05);
  const cn = $("#chordNow");
  const label = (ch ? ch.label : "") + "|" + (nx ? nx.label : "");
  if (cn.dataset.l !== label) {
    cn.dataset.l = label;
    cn.innerHTML = S.chords && S.chords.length
      ? `<div><small>Chord now</small><b>${ch ? ch.label : "–"}</b></div><div class="next"><small>Next</small><b>${nx ? nx.label : "–"}</b></div>` : "";
  }
  if (S.view === "fall") drawFall(t);
  else if (S.view === "sheet") syncSheet(t);
  else if (S.view === "letters") syncLetters(t);
}
function currentChord(t) {
  let c = null; for (const k of S.chords || []) { if (k.time <= t + 0.05) c = k; else break; } return c;
}

// ------------------------------------------------------------------ falling notes
const fall = $("#fall"); const fctx = fall.getContext("2d");
function resizeFall() {
  const r = fall.getBoundingClientRect(); if (!r.width) return;
  fall.width = Math.round(r.width * devicePixelRatio); fall.height = Math.round(r.height * devicePixelRatio);
}
addEventListener("resize", resizeFall);
new ResizeObserver(resizeFall).observe($(".fallwrap"));

function keyLayout(W, lo, hi) {
  const whites = []; for (let p = lo; p <= hi; p++) if (!isBlack(p)) whites.push(p);
  const ww = W / whites.length; const pos = new Map();
  whites.forEach((p, i) => pos.set(p, { x: i * ww, w: ww, black: false }));
  for (let p = lo; p <= hi; p++) if (isBlack(p)) { const l = pos.get(p - 1); if (l) pos.set(p, { x: l.x + ww * 0.68, w: ww * 0.64, black: true }); }
  return { pos, ww };
}

function drawFall(t) {
  const W = fall.width, H = fall.height; if (!W) return;
  const dpr = devicePixelRatio; const ctx = fctx;
  ctx.clearRect(0, 0, W, H);
  const [lo, hi] = S.range; const { pos, ww } = keyLayout(W, lo, hi);
  const kbH = Math.min(H * 0.22, ww * 5.2); const top = H - kbH;
  const look = 3.2 * Math.max(0.6, S.rate); // seconds visible
  const pps = top / look;
  // lanes
  ctx.fillStyle = "rgba(255,255,255,0.025)";
  for (const [p, k] of pos) if (!k.black && p % 12 === 0) ctx.fillRect(k.x, 0, 1 * dpr, top);
  // bar lines
  const R = S.result; const bpb = R.beatsPerBar;
  const b0 = Math.floor(timeToBeat(t)), b1 = Math.ceil(timeToBeat(t + look));
  for (let b = b0; b <= b1; b++) {
    if ((((b - R.origin) % bpb) + bpb) % bpb !== 0) continue;
    const y = top - (beatToTime(b) - t) * pps; if (y < 70 * dpr || y > top) continue;
    ctx.fillStyle = "rgba(255,255,255,0.08)"; ctx.fillRect(0, y, W, 1 * dpr);
  }
  // notes
  const active = new Map();
  const r = 6 * dpr;
  ctx.textAlign = "center"; ctx.textBaseline = "bottom";
  const startIdx = lowerBound(S.notes, t - 8);
  for (let i = startIdx; i < S.notes.length; i++) {
    const n = S.notes[i]; if (n.s > t + look) break; if (n.e < t) continue;
    const k = pos.get(n.p); if (!k) continue;
    const yb = top - (n.s - t) * pps; const yt = top - (n.e - t) * pps;
    const y0 = Math.max(0, yt), y1 = Math.min(top, yb); if (y1 <= y0) continue;
    const col = colorFor(n.p, S.flats); const L = n.h === "L";
    const pad = (k.black ? 1 : 2) * dpr; const x = k.x + pad, w = k.w - pad * 2;
    if (n.s <= t && n.e > t) active.set(n.p, { col, L });
    ctx.save();
    if (n.s <= t) { ctx.shadowColor = col; ctx.shadowBlur = 14 * dpr; }
    ctx.fillStyle = L ? shade(col, -0.35) : col;
    ctx.beginPath(); ctx.roundRect(x, y0, w, y1 - y0, Math.min(r, w / 2)); ctx.fill();
    ctx.restore();
    if (L) { ctx.strokeStyle = col; ctx.lineWidth = 2 * dpr; ctx.beginPath(); ctx.roundRect(x + dpr, y0 + dpr, w - 2 * dpr, y1 - y0 - 2 * dpr, Math.min(r, w / 2)); ctx.stroke(); }
    if (y1 - y0 > 16 * dpr && w > 13 * dpr) {
      ctx.fillStyle = L ? "#fff" : "#140f26"; ctx.font = `700 ${Math.min(15, w / dpr * 0.62) * dpr}px DM Sans`;
      ctx.fillText(noteName(n.p, S.flats), x + w / 2, y1 - 4 * dpr);
    }
  }
  // hit line, in the song's colour
  ctx.fillStyle = S.songCol || "#ffd84d"; ctx.globalAlpha = 0.75; ctx.fillRect(0, top - 2 * dpr, W, 2 * dpr); ctx.globalAlpha = 1;
  S.geom = { pos, top, kbH };
  // a small puff where each note lands
  if (!video.paused) for (const [p] of active) { const n = S.notes.find((m) => m.p === p && m.s <= t && m.e > t); if (n && !n._puff && t - n.s < 0.12) { n._puff = true; const k = pos.get(p); burst(k.x + k.w / 2, top, colorFor(p, S.flats), 4); } }
  // keyboard
  const now = performance.now();
  for (const [p, k] of pos) {
    if (k.black) continue;
    const a = active.get(p); const pr = S.pressed.has(p);
    ctx.fillStyle = a ? a.col : pr ? "#e9e4ff" : "#f7f5ff";
    ctx.fillRect(k.x + 0.5 * dpr, top, k.w - 1 * dpr, kbH);
    if (pr) { ctx.fillStyle = "rgba(13,11,30,0.18)"; ctx.fillRect(k.x + 0.5 * dpr, top + kbH - 6 * dpr, k.w - 1 * dpr, 6 * dpr); }
    if (ww > 15 * dpr) {
      ctx.fillStyle = a || p === 60 ? "#140f26" : "#4a4470";
      ctx.font = `${p === 60 ? 700 : 600} ${Math.min(13, ww / dpr * 0.42) * dpr}px DM Sans`;
      ctx.fillText(noteName(p, false) + (p === 60 ? "4" : ""), k.x + k.w / 2, top + kbH - 7 * dpr);
    }
  }
  for (const [p, k] of pos) {
    if (!k.black) continue;
    const a = active.get(p); const pr = S.pressed.has(p);
    ctx.fillStyle = a ? a.col : pr ? "#4a4470" : "#1a1630";
    ctx.beginPath(); ctx.roundRect(k.x, top, k.w, kbH * 0.62, [0, 0, 3 * dpr, 3 * dpr]); ctx.fill();
    if (k.w > 12 * dpr && (a || S.notes.some((n) => n.p === p && n.s > t && n.s < t + 4))) {
      ctx.fillStyle = a ? "#140f26" : "#d8d3f5"; ctx.font = `700 ${Math.min(11, k.w / dpr * 0.5) * dpr}px DM Sans`;
      ctx.fillText(noteName(p, S.flats), k.x + k.w / 2, top + kbH * 0.62 - 5 * dpr);
    }
  }
  drawFx(ctx);
  void now;
}
function lowerBound(arr, t) { let lo = 0, hi = arr.length; while (lo < hi) { const m = (lo + hi) >> 1; if (arr[m].s < t) lo = m + 1; else hi = m; } return lo; }
function shade(hex, f) {
  const n = parseInt(hex.slice(1), 16); let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
  r = Math.round(r * (1 + f)); g = Math.round(g * (1 + f)); b = Math.round(b * (1 + f));
  return `rgb(${r},${g},${b})`;
}

// ------------------------------------------------------------------ sheet music (OpenSheetMusicDisplay)
let osmd = null, sheetKey = "", sheetBusy = null;
async function renderSheet() {
  const key = `${S.jobId}|${S.level}|${S.shift}|${$("#letterNames").checked ? 1 : 0}|${S.hands.L}${S.hands.R}`;
  if (key === sheetKey && osmd) return;
  if (sheetBusy) await sheetBusy;
  sheetBusy = (async () => {
    $("#sheetHint").textContent = "Writing the sheet music…";
    const r = await fetch(`api/jobs/${S.jobId}/sheet?level=${S.level}&shift=${S.shift}&letters=${$("#letterNames").checked ? 1 : 0}`);
    const xml = await r.text();
    const el = $("#sheet"); el.innerHTML = "";
    osmd = new opensheetmusicdisplay.OpenSheetMusicDisplay(el, {
      autoResize: true, backend: "svg", drawTitle: true, drawComposer: false, drawCredits: false, drawPartNames: false,
      followCursor: true, drawingParameters: "default", defaultFontFamily: "DM Sans",
      coloringMode: 2, coloringEnabled: true,
      coloringSetCustom: ["#e0383e", "#ee7d16", "#c9a200", "#1fa653", "#139c97", "#3463e0", "#8a4fe0", "#111111"],
      colorStemsLikeNoteheads: false,
    });
    osmd.EngravingRules.RenderLyrics = true;
    osmd.EngravingRules.LyricsXPaddingFactorForLongLyrics = 1.6;
    osmd.EngravingRules.LyricsHeight = 2.4;
    await osmd.load(xml);
    osmd.render();
    osmd.cursor.show();
    osmd.cursor.reset();
    sheetKey = key;
    $("#sheetHint").textContent = "Each letter has its own colour. The cursor follows the music.";
  })();
  try { await sheetBusy; } catch (e) { $("#sheetHint").textContent = "Couldn't draw the sheet music for this one."; console.error(e); }
  sheetBusy = null;
}
// plain sheet music by default; a kid who turns letter names on keeps them on
$("#letterNames").checked = localStorage.getItem("nb_letters") === "1";
$("#letterNames").onchange = () => { localStorage.setItem("nb_letters", $("#letterNames").checked ? "1" : "0"); renderSheet(); };
let lastSheetWN = -1;
function syncSheet(t) {
  if (!osmd || sheetBusy) return;
  // whole notes from the first written note's bar (a pickup bar starts the sheet part-way into a bar)
  const R = S.result; const ql = (R.meter && R.meter.beatQl) || 1;
  const wn = (timeToBeat(t) - R.origin - (R.pickup || 0)) * ql / 4;
  if (Math.abs(wn - lastSheetWN) < 0.01) return;
  const c = osmd.cursor; const it = () => c.Iterator.currentTimeStamp.RealValue;
  if (wn < lastSheetWN - 0.001 || wn - lastSheetWN > 8) { c.reset(); }
  lastSheetWN = wn;
  let guard = 0;
  while (!c.Iterator.EndReached && guard++ < 400) {
    c.next();
    if (c.Iterator.EndReached || it() > wn + 1e-4) { c.previous(); break; }
  }
}

// ------------------------------------------------------------------ letter notes
let letterBars = [];
function renderLetters() {
  const R = S.result; const bpb = R.beatsPerBar; const el = $("#letters");
  const notes = S.notes;
  const lastBeat = notes.length ? Math.max(...notes.map((n) => n.b + n.d)) : R.origin + bpb;
  const nBars = Math.max(1, Math.ceil((lastBeat - R.origin) / bpb));
  const bars = Array.from({ length: nBars }, (_, i) => ({ i, R: new Map(), L: new Map(), chord: null }));
  for (const n of notes) {
    const bi = Math.floor((n.b - R.origin) / bpb); if (bi < 0 || bi >= nBars) continue;
    const m = bars[bi][n.h]; const k = n.b; if (!m.has(k)) m.set(k, []); m.get(k).push(n);
  }
  for (const c of S.chords) { const bi = Math.floor((c.beat - R.origin) / bpb); if (bars[bi] && !bars[bi].chord) bars[bi].chord = c.label; }
  // carry the chord forward so every bar shows what to hold
  let lastC = null; for (const b of bars) { if (b.chord) lastC = b.chord; else b.chordCarry = lastC; }
  const showL = S.level !== "easy" && S.hands.L;
  const frag = document.createDocumentFragment(); letterBars = [];
  const firstBar = bars.findIndex((b) => b.R.size || b.L.size);
  for (const b of bars) {
    if (b.i < firstBar) continue;
    const div = document.createElement("div"); div.className = "lbar";
    const head = document.createElement("div"); head.className = "lbar-head";
    head.innerHTML = `<span>Bar ${b.i + 1}</span>`;
    const chord = b.chord || b.chordCarry;
    if (chord) { const cb = document.createElement("span"); cb.className = "lchord"; cb.innerHTML = `Chord <b></b>`; cb.querySelector("b").textContent = chord; head.append(cb); }
    div.append(head);
    for (const h of showL ? ["R", "L"] : ["R"]) {
      if (!S.hands[h]) continue;
      const row = document.createElement("div"); row.className = `lrow ${h}`;
      let maxStack = 1;
      for (const [beat, ns] of b[h]) {
        const g = document.createElement("div"); g.className = "lnote";
        const uniq = [...new Map(ns.map((n) => [n.p, n])).values()].sort((a, c) => a.p - c.p);
        maxStack = Math.max(maxStack, uniq.length);
        for (const n of uniq) {
          const sp = document.createElement("span"); const col = colorFor(n.p, S.flats);
          sp.textContent = noteName(n.p, S.flats); sp.style.background = col; sp.style.setProperty("--nc", col);
          sp.title = `${noteName(n.p, S.flats)}${Math.floor(n.p / 12) - 1}`;
          g.append(sp);
        }
        g.style.setProperty("--nc", colorFor(uniq[uniq.length - 1].p, S.flats));
        g.dataset.s = ns[0].s; g.dataset.e = Math.max(...ns.map((n) => n.e));
        row.append(g);
      }
      div.append(row);
    }
    div.dataset.s = beatToTime(R.origin + b.i * bpb); div.dataset.e = beatToTime(R.origin + (b.i + 1) * bpb);
    div.onclick = () => { video.currentTime = +div.dataset.s; resetWait(); };
    frag.append(div); letterBars.push(div);
  }
  el.innerHTML = ""; el.append(frag); S.lettersDirty = false;
}
let curBar = null;
function syncLetters(t) {
  if (S.lettersDirty) renderLetters();
  let found = null;
  for (const d of letterBars) if (t >= +d.dataset.s && t < +d.dataset.e) { found = d; break; }
  if (found !== curBar) {
    curBar?.classList.remove("now"); found?.classList.add("now"); curBar = found;
    if (found && !video.paused) {
      const box = $("#viewLetters").getBoundingClientRect(); const r = found.getBoundingClientRect();
      if (r.top < box.top + 20 || r.bottom > box.bottom - 20) found.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }
  if (found) for (const g of found.querySelectorAll(".lnote")) g.classList.toggle("hit", t >= +g.dataset.s && t < +g.dataset.e);
}

// ------------------------------------------------------------------ boot
tick();
const sid = new URL(location.href).searchParams.get("s");
if (sid) { show("working"); $("#workTitle").textContent = "Opening your song…"; $("#steps").innerHTML = ""; poll(sid); }
else { show("home"); renderRecent(); }

// ------------------------------------------------------------------ who's playing (names, switching, moving songs)
function myName() { return (me().name || "").trim(); }
function avatar(p, cls = "av") {
  const i = document.createElement("i"); i.className = cls; i.style.setProperty("--pc", p.color);
  i.textContent = (p.name || "?").trim().charAt(0).toUpperCase() || "?"; i.setAttribute("aria-hidden", "true"); return i;
}
function paintName() {
  const p = me(); const n = myName();
  $("#nameTxt").textContent = n || "Add your name";
  $("#nameBtn").classList.toggle("set", !!n);
  $("#nameBtn").querySelector(".av")?.remove(); if (n) $("#nameBtn").prepend(avatar(p));
  $("#nameBtn").setAttribute("aria-label", n ? `Playing as ${n}. Switch player` : "Add your name");
  $("#hello").hidden = !n; $("#hello").textContent = n ? `Hey ${n}!` : "";
  // a shared phone or iPad: one tap on your face to switch
  const row = $("#whoRow"); const many = PF.list.length > 1;
  row.hidden = !many;
  if (many) row.replaceChildren(...PF.list.map((q) => {
    const b = document.createElement("button"); b.className = "who" + (q.id === PF.active ? " on" : "");
    b.setAttribute("aria-pressed", String(q.id === PF.active));
    b.append(avatar(q), Object.assign(document.createElement("span"), { textContent: q.name || "Player" }));
    b.onclick = () => switchTo(q.id); return b;
  }), Object.assign(document.createElement("button"), { className: "who add", textContent: "+", title: "Add someone", ariaLabel: "Add someone", onclick: () => openWho("add") }));
  if (many) $("#hello").hidden = true;
}
function switchTo(id) {
  if (id === PF.active) return;
  PF.active = id; pfSave(); renderRecent(); closeWho();
  toast(`Hi ${myName() || "there"}! These are your songs.`);
}
// the name chip: first time it just asks your name; after that it opens "Who's playing?"
let nameMode = "rename";
function askName(mode) {
  nameMode = mode; closeWho();
  $("#nameBtn").hidden = true; $("#nameForm").hidden = false;
  $("#nameIn").value = mode === "rename" ? myName() : ""; $("#nameIn").placeholder = mode === "add" ? "New player's name" : "Your name";
  $("#nameIn").focus();
}
$("#nameBtn").onclick = (e) => { e.stopPropagation(); if (!myName() && PF.list.length === 1) askName("rename"); else toggleWho(); };
$("#nameForm").onsubmit = (e) => {
  e.preventDefault();
  const v = $("#nameIn").value.replace(/[<>]/g, "").trim().slice(0, 16);
  $("#nameForm").hidden = true; $("#nameBtn").hidden = false;
  if (nameMode === "add") {
    if (v) {
      const same = PF.list.find((p) => p.name.toLowerCase() === v.toLowerCase());
      if (same) { switchTo(same.id); return; }
      const used = new Set(PF.list.map((p) => p.color));
      const p = { id: pfNewId(), name: v, color: PF_COLORS.find((c) => !used.has(c)) || PF_COLORS[PF.list.length % PF_COLORS.length], songs: [], best: {} };
      PF.list.push(p); PF.active = p.id; pfSave(); renderRecent(); toast(`Hi ${v}! Your songs will show up here.`);
    }
  } else { me().name = v; pfSave(); renderRecent(); }
  nameMode = "rename";
};
$("#nameIn").addEventListener("blur", () => setTimeout(() => { if (!$("#nameForm").hidden) $("#nameForm").requestSubmit(); }, 120));

function toggleWho() { $("#whoMenu").hidden ? openWho() : closeWho(); }
function closeWho() { $("#whoMenu").hidden = true; $("#nameBtn").setAttribute("aria-expanded", "false"); }
function openWho(then) {
  if (then === "add") { askName("add"); return; }
  closePops();
  const box = $("#whoList"); box.replaceChildren(...PF.list.map((q) => {
    const b = document.createElement("button"); b.className = "whorow" + (q.id === PF.active ? " on" : "");
    const n = (q.songs || []).filter((r) => !SAMPLE_IDS.has(r.id)).length;
    b.append(avatar(q), Object.assign(document.createElement("span"), { className: "wn", textContent: q.name || "Player" }),
      Object.assign(document.createElement("small"), { textContent: q.id === PF.active ? "playing now" : `${n} song${n === 1 ? "" : "s"}` }));
    b.onclick = () => switchTo(q.id); return b;
  }));
  $("#whoMoveTxt").textContent = `Move ${myName() ? myName() + "'s" : "my"} songs to another phone`;
  $("#whoDel").textContent = `Remove ${myName() || "this player"} from this device`; $("#whoDel").dataset.armed = "";
  $("#whoDel").hidden = PF.list.length < 2;
  $("#whoMenu").hidden = false; $("#nameBtn").setAttribute("aria-expanded", "true");
}
document.addEventListener("click", (e) => { if (!$("#whoMenu").hidden && !e.target.closest("#whoMenu, #nameBtn")) closeWho(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeWho(); });
$("#whoAdd").onclick = () => askName("add");
$("#whoRename").onclick = () => askName("rename");
$("#whoDel").onclick = () => {
  const b = $("#whoDel");
  if (!b.dataset.armed) { b.dataset.armed = "1"; b.textContent = `Tap again to remove ${myName() || "this player"} and their songs`; return; }
  PF.list = PF.list.filter((p) => p.id !== PF.active); PF.active = PF.list[0].id; pfSave(); closeWho(); renderRecent();
  toast(`Removed. Now playing as ${myName() || "you"}.`);
};
// a private link that carries this player's list: the part after # never reaches any server
function moveLink() {
  const p = me();
  const data = { n: p.name, c: p.color, s: (p.songs || []).filter((r) => !SAMPLE_IDS.has(r.id)).map((r) => [r.id, (r.title || "").slice(0, 48)]), b: p.best || {} };
  const b64 = btoa(unescape(encodeURIComponent(JSON.stringify(data)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `https://notebeam.github.io/#me=${b64}`;
}
$("#whoMove").onclick = async () => {
  const url = moveLink(); const who = myName();
  closeWho();
  if (navigator.share && (IS_IOS || IS_ANDROID)) {
    try { await navigator.share({ title: who ? `${who}'s Notebeam songs` : "My Notebeam songs", text: "Open this on your other phone to get my songs.", url }); return; } catch (e) { if (e.name === "AbortError") return; }
  }
  try { await navigator.clipboard.writeText(url); toast("Link copied. Open it on your other phone or computer.", 4500); }
  catch { prompt("Copy this link and open it on your other device:", url); }
};
function readMoveLink() {
  const m = location.hash.match(/[#&]me=([\w-]+)/); if (!m) return null;
  try {
    const j = JSON.parse(decodeURIComponent(escape(atob(m[1].replace(/-/g, "+").replace(/_/g, "/")))));
    const songs = (j.s || []).filter((x) => Array.isArray(x) && /^[a-f0-9]{12}$/.test(x[0])).slice(0, MAX_SONGS)
      .map(([id, title]) => ({ id, title: String(title || "Song").slice(0, 80), at: Date.now() }));
    return { name: String(j.n || "").replace(/[<>]/g, "").trim().slice(0, 16), color: PF_COLORS.includes(j.c) ? j.c : null, songs, best: typeof j.b === "object" && j.b ? j.b : {} };
  } catch { return null; }
}
function offerImport() {
  const inc = readMoveLink(); history.replaceState(null, "", location.pathname + location.search);
  if (!inc || !inc.songs.length) return;
  const card = $("#importCard");
  $("#importTxt").textContent = `${inc.name ? inc.name + "'s" : "Your"} ${inc.songs.length} song${inc.songs.length === 1 ? "" : "s"} from your other device`;
  card.hidden = false;
  $("#importNo").onclick = () => (card.hidden = true);
  $("#importYes").onclick = () => {
    let p = inc.name && PF.list.find((q) => q.name.toLowerCase() === inc.name.toLowerCase());
    if (!p && !myName() && !getRecent().filter((r) => !SAMPLE_IDS.has(r.id)).length) p = me(); // empty first profile: just fill it
    if (!p) { p = { id: pfNewId(), name: inc.name, color: inc.color || PF_COLORS[PF.list.length % PF_COLORS.length], songs: [], best: {} }; PF.list.push(p); }
    if (!p.name) p.name = inc.name;
    const have = new Set((p.songs || []).map((r) => r.id));
    p.songs = [...(p.songs || []), ...inc.songs.filter((r) => !have.has(r.id))].slice(0, MAX_SONGS);
    for (const [id, lv] of Object.entries(inc.best)) {
      if (!/^[a-f0-9]{12}$/.test(id) || typeof lv !== "object") continue;
      p.best[id] = p.best[id] || {};
      for (const [k, v] of Object.entries(lv)) if (Number.isFinite(+v)) p.best[id][k] = Math.max(+p.best[id][k] || 0, Math.min(3, +v));
    }
    PF.active = p.id; pfSave(); card.hidden = true; renderRecent();
    toast(`All set${p.name ? ", " + p.name : ""}! Your songs are here now.`, 4000);
  };
}
paintName();
offerImport();

// "Play it." and the waiting keyboard are little pianos you can poke
function pokeable(el) {
  el.addEventListener("pointerdown", async (e) => {
    const k = e.target.closest("[data-p]"); if (!k) return;
    k.classList.remove("hit"); void k.offsetWidth; k.classList.add("hit");
    await ensurePiano(); if (!samplerReady) await Tone.loaded();
    pianoPlay(+k.dataset.p, 0.5, 90);
  });
}
pokeable($("#playit")); pokeable($("#miniKb"));

// each song gets its own colour, picked from its video
function songColour(id) {
  const img = new Image(); const art = $("#songArt");
  img.onload = () => {
    art.style.backgroundImage = `url("${img.src}")`; art.hidden = false;
    const c = document.createElement("canvas"); c.width = c.height = 24; const x = c.getContext("2d");
    x.drawImage(img, 0, 0, 24, 24); const d = x.getImageData(0, 0, 24, 24).data;
    let best = null, bs = -1;
    for (let i = 0; i < d.length; i += 4) {
      const [h, s, l] = rgb2hsl(d[i], d[i + 1], d[i + 2]); const score = s * (1 - Math.abs(l - 0.5) * 1.6);
      if (score > bs) { bs = score; best = h; }
    }
    S.songCol = bs > 0.15 ? `hsl(${Math.round(best * 360)}, 80%, 64%)` : "#ffd84d";
    $("#play").style.setProperty("--song", S.songCol);
  };
  img.onerror = () => { art.hidden = true; S.songCol = "#ffd84d"; $("#play").style.setProperty("--song", S.songCol); };
  img.src = `api/jobs/${id}/poster.jpg`;
}
function rgb2hsl(r, g, b) {
  r /= 255; g /= 255; b /= 255; const mx = Math.max(r, g, b), mn = Math.min(r, g, b); let h = 0, s = 0; const l = (mx + mn) / 2;
  if (mx !== mn) { const d = mx - mn; s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
    h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4; h /= 6; }
  return [h, s, l];
}

// ------------------------------------------------------------------ the game: hits, combos, stars
function startRun() {
  Object.assign(GAME, { on: true, hits: 0, combo: 0, best: 0, t0: video.currentTime });
  for (const n of S.notes) n._hit = false;
  $("#hud").hidden = true; $("#doneCard").hidden = true;
}
video.addEventListener("seeked", () => {
  if (S.quietSeek) { S.quietSeek = false; return; }
  if (GAME.on && GAME.hits >= 3 && S.loop) toast(`${GAME.hits} notes that time${GAME.best >= 5 ? `, best combo ${GAME.best}` : ""}!`);
  GAME.on = false; if (!video.paused) startRun();
});
function judge(p, src) {
  if ($("#play").hidden || !S.notes.length) return;
  const t = video.currentTime; const win = 0.28;
  let best = null, bd = 9;
  for (let i = lowerBound(S.notes, t - win); i < S.notes.length; i++) {
    const n = S.notes[i]; if (n.s > t + win) break;
    if (n._hit || ((n.p - p) % 12 + 12) % 12 !== 0) continue;
    const d = Math.abs(n.s - t); if (d < bd) { bd = d; best = n; }
  }
  if (!best) { GAME.combo = 0; paintHud(); return; }
  if (!GAME.on) startRun();
  best._hit = true; GAME.hits++; GAME.combo++; GAME.best = Math.max(GAME.best, GAME.combo);
  const g = S.geom; const k = g && g.pos.get(best.p);
  if (k) {
    const col = colorFor(best.p, S.flats), cx = k.x + k.w / 2;
    burst(cx, g.top, col, bd < 0.09 ? 16 : 9);
    FX.push({ kind: "word", x: cx, y: g.top - 30 * devicePixelRatio, txt: bd < 0.09 ? "Perfect" : "Nice", col, life: 1 });
  }
  paintHud();
}
function paintHud() {
  $("#hud").hidden = GAME.hits === 0;
  $("#hudHits").textContent = GAME.hits;
  $("#hudCombo").textContent = GAME.combo >= 3 ? `×${GAME.combo}` : "";
  $("#hudCombo").classList.toggle("hot", GAME.combo >= 10);
}
function burst(x, y, col, n) {
  for (let i = 0; i < n; i++) {
    const a = -Math.PI / 2 + (Math.random() - 0.5) * 2.2, v = (2 + Math.random() * 5) * devicePixelRatio;
    FX.push({ kind: "dot", x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, col, life: 1, r: (2 + Math.random() * 3) * devicePixelRatio });
  }
}
function confetti() {
  const W = fall.width; const cols = Object.values(LETTER_COLOR);
  for (let i = 0; i < 140; i++) FX.push({ kind: "conf", x: Math.random() * W, y: -20 * Math.random() * devicePixelRatio, vx: (Math.random() - 0.5) * 3, vy: (2 + Math.random() * 4) * devicePixelRatio, rot: Math.random() * 6, col: cols[i % 7], life: 1, r: (4 + Math.random() * 4) * devicePixelRatio });
}
function drawFx(ctx) {
  for (let i = FX.length - 1; i >= 0; i--) {
    const f = FX[i];
    if (f.kind === "dot") { f.x += f.vx; f.y += f.vy; f.vy += 0.25 * devicePixelRatio; f.life -= 0.03; ctx.globalAlpha = Math.max(0, f.life); ctx.fillStyle = f.col; ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, 7); ctx.fill(); }
    else if (f.kind === "word") { f.y -= 1.2 * devicePixelRatio; f.life -= 0.022; ctx.globalAlpha = Math.max(0, f.life); ctx.font = `800 ${19 * devicePixelRatio}px "Bricolage Grotesque"`; ctx.textAlign = "center"; ctx.lineWidth = 4 * devicePixelRatio; ctx.strokeStyle = "#0d0b1e"; ctx.strokeText(f.txt, f.x, f.y); ctx.fillStyle = f.col; ctx.fillText(f.txt, f.x, f.y); }
    else { f.x += f.vx; f.y += f.vy; f.rot += 0.1; f.life -= 0.006; ctx.globalAlpha = Math.max(0, Math.min(1, f.life * 2)); ctx.save(); ctx.translate(f.x, f.y); ctx.rotate(f.rot); ctx.fillStyle = f.col; ctx.fillRect(-f.r / 2, -f.r / 4, f.r, f.r / 2); ctx.restore(); }
    ctx.globalAlpha = 1;
    if (f.life <= 0 || f.y > fall.height + 40) FX.splice(i, 1);
  }
}
function finishRun() {
  if (!GAME.on) return; GAME.on = false;
  if (GAME.hits < 3) return;
  const total = S.notes.filter((n) => n.s >= GAME.t0 - 0.05 && n.s <= video.currentTime + 0.05).length || 1;
  const r = GAME.hits / total; const stars = r >= 0.85 ? 3 : r >= 0.55 ? 2 : 1;
  const key = `${S.jobId}`; const all = me().best = getBest();
  const prev = all[key]?.[S.level] || 0; all[key] = { ...(all[key] || {}), [S.level]: Math.max(prev, stars) };
  pfSave();
  const n = myName();
  $("#doneStars").innerHTML = [1, 2, 3].map((i) => `<i class="${i <= stars ? "on" : ""}" style="--d:${i * 0.15}s">★</i>`).join("");
  $("#doneTitle").textContent = stars === 3 ? (n ? `Wow, ${n}!` : "Wow!") : stars === 2 ? (n ? `Nice one, ${n}!` : "Nice one!") : (n ? `Good start, ${n}!` : "Good start!");
  $("#doneSub").textContent = `${GAME.hits} of ${total} notes${GAME.best >= 5 ? ` · best combo ${GAME.best}` : ""}${stars > prev && prev ? " · new best" : ""}`;
  const next = { easy: "medium", medium: "full" }[S.level];
  $("#doneUp").hidden = !next || stars < 2;
  $("#doneFb").hidden = Date.now() - (+localStorage.getItem("nb_fb") || 0) < 3 * 864e5;
  $("#doneCard").hidden = false;
  if (stars >= 2) confetti();
}
$("#doneAgain").onclick = () => { $("#doneCard").hidden = true; S.quietSeek = true; video.currentTime = Math.max(0, GAME.t0); startRun(); video.play().catch(() => {}); };
$("#doneUp").onclick = () => { $("#doneCard").hidden = true; const next = { easy: "medium", medium: "full" }[S.level]; $(`#levelSeg [data-level=${next}]`)?.click(); };
function addStars(el, id) {
  el.querySelector(".mystars")?.remove();
  const b = getBest()[id]; if (!b || !Object.keys(b).length) return;
  const st = Math.max(...Object.values(b));
  el.append(Object.assign(document.createElement("span"), { className: "mystars", textContent: "★".repeat(st) + "☆".repeat(3 - st) }));
}

// tap the on-screen keyboard to play along (phones, tablets, mouse)
fall.addEventListener("pointerdown", (e) => {
  const g = S.geom; if (!g) return;
  const r = fall.getBoundingClientRect(); const x = (e.clientX - r.left) * devicePixelRatio, y = (e.clientY - r.top) * devicePixelRatio;
  if (y < g.top) return;
  let hit = null;
  for (const [p, k] of g.pos) if (k.black && y < g.top + g.kbH * 0.62 && x >= k.x && x <= k.x + k.w) hit = p;
  if (hit == null) for (const [p, k] of g.pos) if (!k.black && x >= k.x && x <= k.x + k.w) hit = p;
  if (hit == null) return;
  e.preventDefault(); noteOn(hit, 90, "tap");
  const up = () => { noteOff(hit); removeEventListener("pointerup", up); }; addEventListener("pointerup", up);
});
// ------------------------------------------------------------------ quick feedback (no names, no emails)
{ const k = new URLSearchParams(location.search).get("feedback"); if (k) location.replace(`feedback.html?key=${encodeURIComponent(k)}`); }
const fbDlg = $("#fb"); let fbFace = null, fbWhere = "header";
function openFeedback(where, face = null) {
  fbWhere = where; fbFace = null; $("#fbText").value = ""; $("#fbForm").hidden = false; $("#fbThanks").hidden = true;
  for (const b of fbDlg.querySelectorAll(".faces button")) b.setAttribute("aria-checked", "false");
  $("#fbSend").disabled = true;
  if (face) pickFace(face);
  fbDlg.showModal();
  if (face) $("#fbText").focus();
}
function pickFace(f) {
  fbFace = f;
  for (const b of fbDlg.querySelectorAll(".faces button")) b.setAttribute("aria-checked", String(b.dataset.face === f));
  $("#fbSend").disabled = false;
}
fbDlg.querySelectorAll(".faces button").forEach((b) => (b.onclick = () => pickFace(b.dataset.face)));
$("#fbClose").onclick = () => fbDlg.close();
fbDlg.addEventListener("click", (e) => { if (e.target === fbDlg) fbDlg.close(); });
$("#fbBtn").onclick = () => openFeedback(S.jobId && !$("#play").hidden ? "song" : "home");
$("#doneFb").querySelectorAll("button").forEach((b) => (b.onclick = () => openFeedback("stars", b.dataset.face)));
$("#fbForm").addEventListener("submit", async (e) => {
  e.preventDefault(); if (!fbFace) return;
  $("#fbSend").disabled = true;
  const onSong = !$("#play").hidden;
  try {
    await fetch("api/feedback", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ face: fbFace, text: $("#fbText").value, job: onSong ? S.jobId : null, level: onSong ? S.level : "", where: fbWhere }) });
  } catch {}
  localStorage.setItem("nb_fb", String(Date.now()));
  $("#fbForm").hidden = true; $("#fbThanks").hidden = false;
  if (fbWhere === "stars") $("#doneFb").hidden = true;
  setTimeout(() => fbDlg.close(), 1300);
});

window.__nb = { S, GAME, renderPiano, get osmd() { return osmd; } }; // read-only peek for automated checks
