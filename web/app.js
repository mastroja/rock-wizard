// RockWizard web app: the same screens in the desktop window and on the phone.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const desk = () => window.pywebview && window.pywebview.api;  // only inside the desktop window

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch (e) { /* not json */ }
  if (!r.ok) throw new Error((data && (data.detail || data.error)) || `${r.status} ${r.statusText}`);
  return data;
}
const post = (path, body = {}) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const qs = (o) => new URLSearchParams(o).toString();

let toastTimer;
function toast(msg) {
  let t = $(".toast");
  if (!t) { t = document.createElement("div"); t.className = "toast"; document.body.append(t); }
  t.textContent = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.remove(), 4200);
}

// ---------- song previews: a 30-second clip behind each cover, one playing at a time ----------
const player = new Audio();
const CLIP = 30;  // seconds of a video that are played
let playingBtn = null, clipFrom = 0, clipEnd = 0;
function stopPreview() {
  player.pause();
  if (playingBtn) { playingBtn.classList.remove("playing", "loading"); playingBtn = null; }
}
player.onended = stopPreview;
// a whole video starts a little way in (past the intro) and stops after CLIP seconds
player.onloadedmetadata = () => {
  if (!clipFrom) return;
  const at = Math.min(clipFrom, (player.duration || 0) / 3);
  player.currentTime = at; clipEnd = at + CLIP;
};
player.ontimeupdate = () => { if (clipEnd && player.currentTime >= clipEnd) stopPreview(); };
player.onplaying = () => { if (playingBtn) { playingBtn.classList.remove("loading"); playingBtn.classList.add("playing"); } };
player.onerror = () => { if (playingBtn) { toast("That preview wouldn't play"); stopPreview(); } };
const PLAY_SVG = `<svg class="i-play" viewBox="0 0 24 24"><path d="M8.5 5.5v13l10.5-6.5z"/></svg>`;
const PP_HTML = `<span class="pp">${PLAY_SVG}<span class="spinner"></span><span class="eq"><i></i><i></i><i></i></span></span>`;
// A cover with a play button over it. With no clip known yet it is a plain picture; setSample adds the rest.
const artHTML = (s) => `<button class="art${s.audio ? "" : " none"}" data-audio="${esc(s.audio || "")}" aria-label="Play a preview">
  ${s.art ? `<img src="${esc(s.art)}" alt="" loading="lazy">` : `<span class="ph">${esc((s.title || "?").trim()[0].toUpperCase())}</span>`}
  ${PP_HTML}</button>`;
function setSample(btn, m) {
  if (!m || !m.audio || !btn || !btn.isConnected) return false;
  btn.dataset.audio = m.audio;
  btn.classList.remove("none");
  const ph = $(".ph", btn);
  if (ph) ph.outerHTML = `<img src="${esc(m.art)}" alt="">`;
  return true;
}
async function fillSample(btn, artist, title) {
  try { return setSample(btn, await api("/api/sample?" + qs({ artist, title }))); } catch (e) { return false; }
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-audio]");
  if (!a || !a.dataset.audio) return;
  const mine = playingBtn === a;
  stopPreview();
  if (mine) return;
  playingBtn = a; a.classList.add("loading");
  clipFrom = Number(a.dataset.from || 0); clipEnd = 0;
  player.src = a.dataset.audio;
  player.play().catch(() => {});
});

// ---------- themes: your profile's look for the whole app, wherever you're signed in ----------
const THEMES = [
  ["wizard", "Wizard", "The classic purple haze", "Rock and roll"],
  ["ampstack", "Amp Stack", "Black tolex, gold piping", "Rock and roll"],
  ["punkzine", "Punk Zine", "Photocopied pink and acid yellow", "Rock and roll"],
  ["sunsetstrip", "Sunset Strip", "Eighties glam, hairspray sold separately", "Rock and roll"],
  ["flannel", "Flannel", "Seattle, 1991", "Rock and roll"],
  ["blackened", "Blackened", "Corpse paint and blood red", "Rock and roll"],
  ["vault", "Vault Terminal", "Green phosphor from the bunker", "Games and monsters"],
  ["kaiju", "Kaiju", "Atomic breath blue", "Games and monsters"],
  ["outrun", "Outrun", "Neon grid at midnight", "Games and monsters"],
  ["hellfire", "Hellfire", "Rip and tear orange", "Games and monsters"],
  ["pocket", "Pocket", "Four shades of handheld green", "Games and monsters"],
  ["alex", "Alex", "Godzilla Minus One: paper, brush ink, one red seal", "Games and monsters"],
  ["jordan", "Jordan", "Doodle cats on cream paper, with attitude", "Cats"],
];
const themeName = (t) => (THEMES.find((x) => x[0] === t) || THEMES[0])[1];
const homeText = (me) => me && (me.home || ((me.who || me.name) ? `${me.who || me.name}'s home base` : ""));
function applyTheme(theme, home) {
  const root = document.documentElement;
  if (theme && theme !== "wizard") root.dataset.theme = theme; else root.removeAttribute("data-theme");
  try { localStorage.setItem("rw-theme", theme || "wizard"); if (home !== undefined) localStorage.setItem("rw-home", home || ""); } catch (e) { /* private mode */ }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = getComputedStyle(root).getPropertyValue("--bg").trim() || "#0c0d1a";
  if (home !== undefined) document.querySelectorAll(".homebase").forEach((el) => { el.textContent = home || ""; });
}
// A guest who has a RockWizard of their own is in someone else's: the app wears the host's theme and home line
const applyMyTheme = () => { const v = S.me.visiting; if (v) applyTheme(v.theme, v.home); else applyTheme(S.me.theme, homeText(S.me)); };
const visitBanner = () => S.me.visiting ? `<div class="visitbar" role="status"><b>You're using ${esc(S.me.visiting.host)}'s RockWizard</b>
  <span>This is their PC, their songs and their charts. Your own RockWizard is separate.${S.me.visiting.back ? ` <a href="${esc(S.me.visiting.back)}">Back to mine</a>` : ""}</span></div>` : "";
// ---------- updates ----------
// A newer RockWizard on GitHub: the banner (owner only, once per version) and Me > Settings > Updates.
const sizeMB = (b) => b >= 1e8 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`;
const updDismissed = () => { try { return localStorage.getItem("rw-upd-no") || ""; } catch (e) { return ""; } };
const updateBanner = () => {
  const u = S.update;
  if (!u || !u.available || u.dev || !S.me.owner || updDismissed() === u.latest) return "";
  const act = u.needs_installer
    ? (u.setup_url ? `<a class="btn small primary" href="${esc(u.setup_url)}">Download the new installer</a>` : "")
    : `<button class="btn small primary" data-upd="apply">Update and restart</button>`;
  return `<div class="visitbar updbar" role="status"><b>RockWizard ${esc(u.latest)} is ready</b>
    <span>${u.needs_installer ? "This one needs the full installer." : `${u.download ? sizeMB(u.download) + " to download. " : ""}It restarts when it's done.`}</span>
    ${act}<button class="btn small" data-upd="later">Not now</button></div>`;
};
async function loadUpdate(path) {
  try { S.update = path ? await post(path) : await api("/api/update"); } catch (e) { /* offline or not the owner */ }
  return S.update;
}
// download, check, restart: then wait for the new server and reload the page on it
async function applyUpdate() {
  const was = S.update && S.update.current;
  const cover = document.createElement("div");
  cover.className = "updbusy";
  cover.innerHTML = `<div class="card"><div class="spinner"></div><h2 style="margin:12px 0 4px">Updating RockWizard</h2><div class="muted" id="updmsg">Starting…</div></div>`;
  document.body.appendChild(cover);
  const say = (t) => { const m = $("#updmsg"); if (m) m.textContent = t; };
  try { await post("/api/update/apply"); } catch (e) { cover.remove(); toast(e.message); return; }
  let down = false;
  for (let i = 0; i < 900; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const st = await api("/api/status");
      if (st.version && st.version !== was) { say("Done. Opening the new version…"); setTimeout(() => location.reload(), 600); return; }
      if (down && st.version === was) { cover.remove(); toast("The update didn't go in. See Me > Settings > Updates"); return; }
      const u = await api("/api/update");
      if (u.progress.phase === "failed") { cover.remove(); toast(u.progress.error || "The update failed"); S.update = u; return; }
      const p = u.progress;
      say(p.phase === "downloading" ? `Downloading… ${p.total ? Math.round(100 * p.done / p.total) + "%" : ""}`
        : p.phase === "checking" ? "Checking what was downloaded…" : "Restarting…");
    } catch (e) { down = true; say("Restarting…"); }
  }
  cover.remove(); toast("The update is taking too long. Close and reopen RockWizard");
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-upd]");
  if (!b) return;
  if (b.dataset.upd === "apply") applyUpdate();
  else if (b.dataset.upd === "later") { try { localStorage.setItem("rw-upd-no", S.update.latest); } catch (x) { /* private mode */ } render(); }
});
function updateCardHTML(u) {
  const when = u.checked ? `checked ${since(u.checked)}` : "not checked yet";
  let line;
  if (u.dev) line = `This is a development copy: it updates with git.`;
  else if (u.available) line = `<b>${esc(u.latest)} is available</b> (you have ${esc(u.current)}${u.download && !u.needs_installer ? `, ${sizeMB(u.download)} to download` : ""}).`;
  else line = `You're up to date (${esc(u.current)}), ${when}.`;
  const act = u.available && !u.dev ? (u.needs_installer
    ? `<p class="faint" style="margin:6px 0">This version changes the tools RockWizard runs on, so it comes as a full installer. Your songs and settings stay.</p>
       ${u.setup_url ? `<a class="btn small primary" href="${esc(u.setup_url)}">Download the installer</a>` : ""}`
    : `<button class="btn small primary" data-upd="apply" ${u.busy ? "disabled title='A chart is being made'" : ""}>Update and restart</button>${u.busy ? ` <span class="faint">waiting for the chart that's being made</span>` : ""}`) : "";
  return `<div class="card" id="updcard" data-stab="pc"><h2>Updates</h2><p style="margin-top:0" id="updline">${line}</p>
    ${u.check_error ? `<p class="faint" style="color:var(--bad,#e5484d)">${esc(u.check_error)}</p>` : ""}${u.last_error ? `<p class="faint">${esc(u.last_error)}</p>` : ""}
    ${u.available && u.notes ? `<details class="fold" style="margin:6px 0"><summary class="faint">What's new</summary><div class="faint" style="white-space:pre-wrap;margin-top:6px">${esc(u.notes)}</div></details>` : ""}
    <div class="row" style="gap:8px;flex-wrap:wrap">${act}${u.dev ? "" : `<button class="btn small" id="updcheck">Check now</button>`}</div>
    ${u.dev ? "" : `<label class="item check" style="border:0;padding:8px 0 0"><input type="checkbox" id="updauto" ${u.auto ? "checked" : ""}>
      <div class="grow">Look for updates by itself<div class="faint">Twice a day it asks GitHub for the latest release's name. Nothing is installed until you press Update.</div></div></label>`}</div>`;
}
function wireUpdateCard() {
  const c = $("#updcheck"), a = $("#updauto");
  if (c) c.onclick = async () => {
    c.disabled = true; c.textContent = "Looking…";
    const u = await loadUpdate("/api/update/check");
    if (u) { const old = $("#updcard"); if (old) { old.outerHTML = updateCardHTML(u); wireUpdateCard(); showSettingsTab(); } }
  };
  if (a) a.onchange = async () => { try { await post("/api/update/auto", { on: a.checked }); } catch (e) { a.checked = !a.checked; toast(e.message); } };
}
// the last theme straight away, so the app doesn't flash purple before /api/me answers
try { applyTheme(localStorage.getItem("rw-theme") || "wizard", localStorage.getItem("rw-home") || ""); } catch (e) { /* private mode */ }
const themeVar = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function confetti() {
  const colors = [themeVar("--g1") || "#8b5cff", themeVar("--accent2") || "#d54cff", themeVar("--g3") || "#ff4ca8", "#35d08b", "#ffb547", themeVar("--text") || "#eef0ff"];
  const box = document.createElement("div"); box.className = "confetti";
  box.innerHTML = Array.from({ length: 70 }, (_, i) => `<i style="left:${Math.random() * 100}%;background:${colors[i % colors.length]};--dx:${Math.round(Math.random() * 240 - 120)}px;--r:${Math.round(Math.random() * 900 - 450)}deg;animation-delay:${(Math.random() * 0.35).toFixed(2)}s;animation-duration:${(1.6 + Math.random() * 1.2).toFixed(2)}s"></i>`).join("");
  document.body.append(box);
  setTimeout(() => box.remove(), 3400);
}

// ---------- the Taylor Swift checkpoint (a household joke, dressed up as a system error) ----------
// The sound: this PC's own Windows error sound when the server can hand it over, or else a buzz
// made here. Browsers only allow sound after a tap, so armErrorSound runs inside the tap itself.
let errCtx = null, errBuf = null;
function armErrorSound() {
  try {
    errCtx = errCtx || new (window.AudioContext || window.webkitAudioContext)();
    if (errCtx.state === "suspended") errCtx.resume();
  } catch (e) { /* no sound on this device */ }
}
async function loadErrorSound() {
  if (errBuf || !errCtx) return;
  try { errBuf = await errCtx.decodeAudioData(await (await fetch("/api/errorsound")).arrayBuffer()); } catch (e) { /* the buzz plays instead */ }
}
function errorSound() {
  if (!errCtx) return;
  try {
    if (errBuf) { const src = errCtx.createBufferSource(); src.buffer = errBuf; src.connect(errCtx.destination); src.start(); return; }
    const t = errCtx.currentTime;
    [[330, 0], [220, 0.16]].forEach(([hz, at]) => {  // two falling buzzes
      const o = errCtx.createOscillator(), g = errCtx.createGain();
      o.type = "square"; o.frequency.value = hz;
      g.gain.setValueAtTime(0.12, t + at); g.gain.exponentialRampToValueAtTime(0.001, t + at + 0.22);
      o.connect(g).connect(errCtx.destination); o.start(t + at); o.stop(t + at + 0.24);
    });
  } catch (e) { /* no sound */ }
}

const TAUNTS = ["Nope", "Too slow", "Missed", "So close", "Not today"];
// One fake error box at a time; resolves with the typed answer when there is a field, else with "".
// `level` 1-3 is how badly it glitches, `dodges` how many times the button jumps away before it can be pressed.
// `timer` (seconds) counts down in the box; when it runs out the box closes and resolves with null.
function errorBox({ title, text, button, code, field = false, level = 1, dodges = 0, timer = 0 }) {
  return new Promise((done) => {
    const inner = `<div class="sys-bar"><span>RockWizard.exe - System Error</span><button class="sys-x" aria-label="Close">&#10005;</button></div>
      <div class="sys-body"><div class="sys-icon">&#10005;</div><div class="grow">
        <h2 class="glitch" data-text="${esc(title)}">${esc(title)}</h2><p>${esc(text)}</p>
        ${field ? `<input id="pop-in" type="text" maxlength="40" placeholder="Your answer" autocomplete="off">` : ""}
        ${timer ? `<div class="sys-timer"><div class="sys-timer-bar"></div></div><div class="sys-timer-text" aria-live="off">${timer} seconds left</div>` : ""}</div></div>
      <div class="sys-foot"><code>${esc(code)}</code><button class="btn primary" id="pop-ok">${esc(button)}</button></div>`;
    const scrim = document.createElement("div"); scrim.className = "scrim pop";
    const m = document.createElement("div"); m.className = `modal pop syserr lv${level}`;
    m.innerHTML = inner;
    // copies stacked behind it, the way error boxes pile up when a program falls over
    const ghosts = Array.from({ length: level + 1 }, (_, i) => {
      const g = document.createElement("div"); g.className = "modal pop syserr ghost";
      g.innerHTML = inner.replace(/ id="[^"]*"/g, "");
      g.style.setProperty("--gx", `${(i + 1) * -18}px`); g.style.setProperty("--gy", `${(i + 1) * -16}px`);
      g.style.animationDelay = `${(level - i) * 70}ms`;
      return g;
    });
    document.body.append(scrim, ...ghosts.reverse(), m);
    document.body.classList.add("glitching");
    setTimeout(() => document.body.classList.remove("glitching"), 500);
    errorSound();

    const inp = $("#pop-in", m), ok = $("#pop-ok", m);
    let tick = 0;
    const close = (timedOut = false) => {
      clearInterval(tick);
      scrim.remove(); ghosts.forEach((g) => g.remove()); m.remove();
      done(timedOut ? null : inp ? inp.value : "");
    };
    if (timer) {  // wall-clock, so switching tabs to look the answer up doesn't stop it
      const ends = Date.now() + timer * 1000, bar = $(".sys-timer-bar", m), label = $(".sys-timer-text", m);
      tick = setInterval(() => {
        const left = Math.max(0, ends - Date.now());
        bar.style.width = `${left / (timer * 10)}%`;
        const secs = Math.ceil(left / 1000);
        label.textContent = `${secs} second${secs === 1 ? "" : "s"} left`;
        m.classList.toggle("hurry", left <= 3000);
        if (!left) close(true);
      }, 100);
    }
    $(".sys-x", m).onclick = () => {  // the X does nothing but complain
      errorSound();
      m.classList.remove("shake"); void m.offsetWidth; m.classList.add("shake");
    };
    let left = dodges, home = null, dodgedAt = 0;
    const dodge = (e) => {  // jump somewhere else on the screen, well away from the pointer
      if (left <= 0) return false;
      left--; dodgedAt = Date.now();
      home = home || ok.getBoundingClientRect();
      const pad = 12, w = innerWidth - home.width - 2 * pad, h = innerHeight - home.height - 2 * pad;
      let x, y, n = 0;
      do { x = pad + Math.random() * w; y = pad + Math.random() * h; n++; }
      while (n < 30 && Math.hypot(x + home.width / 2 - e.clientX, y + home.height / 2 - e.clientY) < 170);
      const z = ok.currentCSSZoom || 1;  // screen pixels back to the button's own
      ok.style.transform = `translate(${Math.round((x - home.left) / z)}px, ${Math.round((y - home.top) / z)}px)`;
      ok.textContent = left ? pick(TAUNTS) : button;
      return true;
    };
    ok.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") dodge(e); });
    ok.addEventListener("pointerdown", (e) => { if (dodge(e)) e.preventDefault(); });
    ok.onclick = (e) => {
      if (Date.now() - dodgedAt < 400) return;  // the tap that made it jump
      if (!dodge(e)) close();
    };
    if (inp) { inp.focus(); inp.onpaste = (e) => e.preventDefault(); inp.onkeydown = (e) => { if (e.key === "Enter") close(); }; }
    else if (!dodges) ok.focus();
  });
}

const QUIZ_SECONDS = 10;  // long enough to work it out, too short to look it up
const SWIFT_QUIZ = [
  ["What is 17 × 6?", ["102"]],
  ["What is 13 × 12?", ["156"]],
  ["What is 256 ÷ 16?", ["16", "sixteen"]],
  ["What is 15% of 240?", ["36"]],
  ["What is 1000 − 387?", ["613"]],
  ["What is the square root of 169?", ["13", "thirteen"]],
  ["What is 2 to the power of 7?", ["128"]],
  ["What is three quarters of 120?", ["90", "ninety"]],
  ["What is 19 + 28 + 37?", ["84"]],
  ["What is 12 squared minus 44?", ["100", "one hundred", "a hundred"]],
  ["What is the chemical symbol for gold?", ["au"]],
  ["What is the capital of Australia?", ["canberra"]],
  ["How many bones are in the adult human body?", ["206"]],
  ["In what year did the Titanic sink?", ["1912"]],
  ["How many semitones are in an octave?", ["12", "twelve"]],
  ["Which element has the chemical symbol Fe?", ["iron"]],
  ["What is the Roman numeral for 50?", ["l"]],
  ["At how many degrees Fahrenheit does water freeze?", ["32", "32f", "32°", "32°f", "thirty two", "thirty-two"]],
  ["How many sixteenth notes fit in one bar of 4/4?", ["16", "sixteen"]],
  ["Which planet has the most moons?", ["saturn"]],
];
const SWIFT_TIMEOUTS = [
  "Time's up. That took Forever & Always.",
  "Too slow. The clock just struck Midnights.",
  "Out of time. You're On Your Own, Kid.",
  "Too slow. Timeless, you are not.",
  "Time's up. Even All Too Well (10 Minute Version) was quicker.",
];
const SWIFT_FAILS = [
  "Looks like you'll just have to Shake It Off.",
  "This chart is staying a Blank Space.",
  "You and this chart are Never Ever Getting Back Together.",
  "There's some Bad Blood between you and that question.",
  "You Need to Calm Down and pick a different artist.",
  "This Is Why We Can't Have Nice Things.",
  "Look What You Made Me Do. Chart cancelled.",
  "Is It Over Now? Yes. Yes it is.",
  "That answer was a Cruel Summer for maths.",
  "Long Story Short: no.",
  "Karma says no.",
  "I Knew You Were Trouble the moment you typed that.",
  "Not even in your Wildest Dreams.",
  "Guess who's the Anti-Hero of this quiz.",
  "Better luck in your next Era.",
];
const pick = (list) => list[Math.floor(Math.random() * list.length)];
const isSwift = (artist) => /taylor\s*swift/i.test(artist || "");  // same rule as GUARDED_ARTISTS in the server

// True when the song may be charted after all.
async function swiftGate(artist, title) {
  const tell = (event) => post("/api/shame", { event }).catch(() => {});  // the hall of shame keeps count
  tell("gate");
  await loadErrorSound();
  await errorBox({ title: "Warning", code: "ERR_SWIFT_OVERFLOW (0x1989)", level: 1, dodges: 2, button: "Proceed with caution",
    text: "RockWizard has reached max capacity for songs by this artist (Taylor Swift). Proceed with absolute caution." });
  await errorBox({ title: "Consent required", code: "ERR_CONSENT_NOT_FOUND (0x000D)", level: 2, dodges: 3, button: "I have consent",
    text: `Before continuing please get the express written consent of your admin (Jacob Mastroianni) to proceed with the charting of this song [${title || "this song"} - ${artist || "Taylor Swift"}].` });
  await errorBox({ title: "Ok seriously Claire", code: "ERR_TOO_MUCH_TSWIFT (0x0016)", level: 3, dodges: 4, button: "But I do",
    text: "You really don't need any more T Swift." });
  const [question, answers] = pick(SWIFT_QUIZ);
  const typed = await errorBox({ title: "Final check", code: "HUMAN_VERIFICATION_REQUIRED", level: 1, field: true, button: "Submit",
    timer: QUIZ_SECONDS, text: `Answer correctly within ${QUIZ_SECONDS} seconds to chart this song. ${question}` });
  if (typed === null) {
    tell("timeout");
    await errorBox({ title: "Charting failed", code: "FATAL: VERIFICATION_TIMEOUT", level: 3, button: "Fine", text: pick(SWIFT_TIMEOUTS) });
    return false;
  }
  if (answers.includes(typed.trim().toLowerCase().replace(/[.!]+$/, ""))) { tell("pass"); return true; }
  tell("fail");
  await errorBox({ title: "Charting failed", code: "FATAL: ANSWER_INVALID", level: 3, button: "Fine", text: `Wrong answer. ${pick(SWIFT_FAILS)}` });
  return false;
}

// instruments to leave out of the next songs added (some songs have no drums, or no bass)
const chartSkip = new Set();
const PARTS_PICK = [["guitar", "Guitar"], ["bass", "Bass"], ["drums", "Drums"], ["vocals", "Vocals"]];

// songs already here, in words; askAnyway: the owner's say before adding another
const HAVE_WHERE = { quickplay: "in the game", shelf: "on the shelf", staging: "in staging", queue: "in the queue" };
const haveLines = (have) => have.slice(0, 4).map((h) => `${h.artist ? `${h.artist} – ` : ""}${h.title} (${HAVE_WHERE[h.where]}${
  h.where === "queue" ? "" : h.ours ? ", RockWizard chart" : ", someone's chart"})`);
const askAnyway = (have) => confirm(`You already have this:\n\n${haveLines(have).join("\n")}\n\nAdd it anyway?`);

// Adds a song to the queue; null when it's already here, or the checkpoint above turned it away.
async function startChart(body) {
  armErrorSound();
  body = { ...body, skip: [...chartSkip] };
  let job = await post("/api/jobs/convert", body);
  if (job.have) {
    if (!askAnyway(job.have)) return null;
    body.anyway = true;
    job = await post("/api/jobs/convert", body);
  }
  if (job.gate) {
    if (!(await swiftGate(job.artist, job.title))) return null;
    job = await post("/api/jobs/convert", { ...body, cleared: true });
  }
  return job;
}

// ---------- icons (24px line icons) ----------
const P = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const ICON = {
  create: P('<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/><circle cx="12" cy="12" r="3"/>'),
  queue: P('<path d="M4 6h11M4 12h11M4 18h7"/><path d="m17 15 3 3-3 3"/>'),
  staging: P('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m8 12 3 3 5-6"/>'),
  library: P('<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="m16.5 4.5 3.8 1 -3.9 14.9-3.8-1z"/>'),
  songs: P('<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="m16.5 4.5 3.8 1 -3.9 14.9-3.8-1z"/>'),
  settings: P('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>'),
  upload: P('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>'),
  live: P('<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>'),
  play: P('<path d="m7 4 13 8-13 8z"/>'),
  folder: P('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
  me: P('<circle cx="12" cy="8" r="3.6"/><path d="M4.5 20c0-4 3.4-6.5 7.5-6.5s7.5 2.5 7.5 6.5"/>'),
  party: P('<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.6c2.8.2 5 2 5 4.9"/>'),
  rocket: P('<path d="M5 15c-1.5 1.5-2 5-2 5s3.5-.5 5-2"/><path d="M14 4c3-1 6-1 6-1s0 3-1 6l-6 6-5-5z"/><path d="M9 10 5 9l-2 2 4 1M14 15l1 4 2-2-1-4"/>'),
};
const VIEWS = [["create", "Create"], ["queue", "Queue"], ["songs", "Songs"], ["party", "Friends"], ["me", "Me"], ["settings", "Settings"]];
// Songs is one menu item with three tabs: Staging, Quickplay and Library (Tidy, the owner's only)
const SONG_TABS = [["staging", "Staging"], ["live", "Quickplay"], ["library", "Tidy"]];
let songsView = "live";

// ---------- state + shell ----------
const S = { settings: {}, jobs: [], status: {}, staging: null, me: { owner: true, name: "" },
  people: {}, peopleList: [], hearts: { mine: new Set(), counts: {} }, actId: -1, socialRev: -1 };
const owner = () => S.me.owner;
const byChip = (s) => s.added_by ? `<span class="chip by link"${tint(s.added_by)} data-user="${esc(s.added_by)}">from ${esc(s.added_by)}</span>` : "";
const view = () => (location.hash.slice(1).split("?")[0] || "create");
const hashArg = (k) => new URLSearchParams(location.hash.split("?")[1] || "").get(k) || "";
// your own profile is "Me"; everyone else's, and bands and gigs, live under Friends
const myName = () => S.me.who || S.me.name || "";
const meHash = () => "profile?name=" + encodeURIComponent(myName());
const isMe = () => view() === "profile" && !!myName() && pkey(hashArg("name")) === pkey(myName());
const navView = () => (isMe() ? "me" : ["profile", "band", "gig"].includes(view()) ? "party"
  : SONG_TABS.some(([id]) => id === view()) ? "songs" : view());

function navHTML(cls) {
  const active = S.jobs.filter((j) => j.status === "queued" || j.status === "running").length;
  // phones keep Settings out of the tab bar (it's the gear at the top), so five tabs fit
  return VIEWS.filter(([id]) => cls === "nav" || id !== "settings").map(([id, label]) =>
    `<button class="${cls}${navView() === id ? " on" : ""}" data-go="${id}">${ICON[id]}<span>${label}</span>` +
    (id === "queue" && active ? `<span class="count">${active}</span>` : "") +
    `</button>`).join("");
}
// only touch the page when something changed: the status poll runs every 1.5 s, and rewriting
// the tab bar under an open iPhone keyboard can knock the focus out of a text field
const lastHTML = {};
function setHTML(sel, html) {
  if (lastHTML[sel] === html) return;
  lastHTML[sel] = html;
  $(sel).innerHTML = html;
}
function renderNav() {
  setHTML("#nav", navHTML("nav"));
  setHTML("#tabbar", navHTML(""));
  setHTML("#mgear", ICON.settings);
  $("#mgear").classList.toggle("on", view() === "settings");
}
document.addEventListener("click", (e) => {
  const go = e.target.closest("[data-go]");
  if (go) { location.hash = go.dataset.go === "songs" ? songsView : go.dataset.go === "me" && myName() ? meHash() : go.dataset.go; }
});
// a tap on a name or an avatar opens that person's profile (before the card it sits on opens anything)
document.addEventListener("click", (e) => {
  const u = e.target.closest("[data-user]");
  if (!u || !u.dataset.user) return;
  e.stopPropagation(); e.preventDefault();
  closeDrawer();
  location.hash = "profile?" + qs({ name: u.dataset.user });
}, true);
window.addEventListener("hashchange", () => { closeDrawer(); stopPreview(); renderNav(); render(); });

function statusPills() {
  const st = S.status || {};
  const pills = [];
  if (st.busy) pills.push(["busy", `Converting${st.queued ? ` (+${st.queued} waiting)` : ""}`]);
  else if (st.training && st.training.running) pills.push(["busy", "GPU training a model"]);
  else pills.push(["good", "Ready"]);
  const sy = st.sync;
  if (sy) {
    if (sy.state === "not shared") pills.push(["", "Live folder not synced"]);
    else if (sy.devices && sy.devices.length) {
      const d = sy.devices[0];
      if (!d.connected) pills.push(["warn", `${d.name}: offline`]);
      else if (d.completion >= 100) pills.push(["good", `${d.name}: up to date`]);
      else pills.push(["busy", `${d.name}: syncing ${Math.floor(d.completion)}%`]);
    } else pills.push(["", `Sync: ${sy.state}`]);
  }
  setHTML("#pills", pills.map(([c, t]) => `<div class="pill"><span class="dot ${c}"></span><span>${esc(t)}</span></div>`).join(""));
  const [c, t] = pills[0];
  setHTML("#mpill", `<span class="dot ${c}"></span><span>${esc(t)}</span>`);
}

async function refresh() {
  try {
    const [jobs, status] = await Promise.all([api("/api/jobs"), api("/api/status")]);
    const sig = (list) => JSON.stringify(list.map((j) => [j.id, j.status, j.step, Math.round(j.progress * 50), (j.votes || []).length]));
    const before = sig(S.jobs);
    const was = Object.fromEntries(S.jobs.map((j) => [j.id, j.status]));
    // new songs are announced from the activity log (socialTick), to whoever added them
    const finished = jobs.filter((j) => !["convert", "spots"].includes(j.kind) && j.status === "done" && ["running", "queued"].includes(was[j.id]));
    if (finished.length) { confetti(); toast(`${finished[0].title} is ready to check`); }
    S.jobs = jobs; S.status = status; S.jobsAt = Date.now();
    renderNav(); statusPills();
    if (view() === "queue" && before !== sig(jobs)) renderQueue();
    socialTick(status);
  } catch (e) { /* server restarting */ }
}

let lastPage = "";
function page(title, sub, body, actions = "") {
  // the entrance animation plays when the screen changes, not each time the same one is redrawn.
  // Songs' three screens share one header, "Songs", with their tabs under it (like Friends and Settings)
  const songTab = SONG_TABS.some(([id]) => id === view()) && view();
  if (songTab) { songsView = songTab; title = "Songs"; }
  const tabs = songTab ? `<div class="tabs" style="margin-bottom:14px">${SONG_TABS.filter(([id]) => owner() || id !== "library").map(([id, l]) =>
    `<button class="${id === songTab ? "on" : ""}" data-go="${id}">${l}</button>`).join("")}</div>` : "";
  $("#main").classList.toggle("enter", lastPage !== title);
  lastPage = title;
  delete $("#main").dataset.stabon;  // Settings sets it again (showSettingsTab)
  $("#main").innerHTML = `${visitBanner()}${updateBanner()}<div class="top"><div><h1>${title}</h1>${sub ? `<p class="sub">${sub}</p>` : ""}</div><div class="row">${actions}</div></div>${tabs}${body}`;
}
const render = () => ((!owner() && view() === "library" ? renderCreate : { create: renderCreate, queue: renderQueue, songs: renderLive, staging: renderStaging, live: renderLive, party: renderParty, me: renderMe, library: renderLibrary, settings: renderSettings, profile: renderProfile, band: renderBand, gig: renderGig }[view()]) || renderCreate)();

// ---------- create ----------
function namesFromFile(stem) {  // quick guess; the PC looks names up properly while converting
  let s = stem.replace(/_/g, " ").replace(/[\(\[].*?[\)\]]/g, "").trim();
  const parts = s.split(" - ").map((x) => x.trim()).filter(Boolean);
  if (parts.length > 2 && (!parts[parts.length - 1].includes(" ") || parts[parts.length - 1] === parts[parts.length - 1].toUpperCase())) parts.pop();
  return parts.length > 1 ? [parts[0], parts.slice(1).join(" - ")] : ["", parts[0] || stem];
}

function renderCreate() {
  page("Create", "Search for a song or paste a YouTube link. Your PC does the work.", `
    <div class="card">
      <h2>Find a song</h2>
      <div class="searchbox">
        <input id="q" type="search" placeholder="Artist - Song title, or paste a YouTube link" autocomplete="off">
        <button class="btn primary" id="go">Search</button>
      </div>
      <div class="instpick"><span class="faint">Chart</span>${PARTS_PICK.map(([k, l]) => `<button class="${chartSkip.has(k) ? "" : "on"}" data-inst="${k}" aria-pressed="${!chartSkip.has(k)}">${l}</button>`).join("")}
        <span class="faint" id="instnote">${chartSkip.size ? "Turned-off instruments are left out" : "Tap one off if the song doesn't have it"}</span></div>
      <div id="results"></div>
    </div>
    <div class="card">
      <div class="row spread wrap"><h2 style="margin:0">Suggested songs</h2><div class="row" style="gap:6px"><button class="btn small" id="sgmore">Show me more</button><button class="btn small" id="sgnew">New batch</button></div></div>
      <p class="faint" style="margin:4px 0 12px">A new batch every Monday: this week's iTunes charts, more by bands you already play, and hand picks. Tap a cover to hear a song. Anything already in your library is left out. <span id="sgwhen"></span></p>
      <div id="suggest"><div class="empty"><span class="spinner"></span></div></div>
    </div>
    <details class="card fold" id="moreways">
      <summary><h2>More ways to add a song</h2> <span class="faint">${desk() ? "your own file, or a whole folder" : "use your own file"}</span></summary>
      <div class="drop mini" id="drop">
        <div class="icon">${ICON.upload}</div>
        <div class="grow"><b>Use your own file</b><div class="muted">Drop an MP3 or WAV here, or click to choose one.</div></div>
        <input type="file" id="file" accept="audio/*,.mp3,.wav,.flac,.ogg,.m4a,.opus" hidden>
      </div>
      <div id="pending" class="hidden stack" style="margin-top:14px"></div>
      <div class="desktop-only" id="batchcard" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border)">
        <div class="row spread wrap">
          <div><b>Convert a whole folder</b><div class="faint">Every song in a folder, one after another.</div></div>
          <button class="btn" id="pickbatch">${ICON.folder} Choose folder…</button>
        </div>
        <div id="batch"></div>
      </div>
    </details>`);
  const drop = $("#drop"), file = $("#file"), more = $("#moreways"), main = $("#main");
  drop.onclick = () => file.click();
  file.onchange = () => file.files[0] && pending(file.files[0]);
  // a file dragged anywhere onto this screen opens the section and lands in it
  const hasFile = (e) => [...(e.dataTransfer ? e.dataTransfer.types : [])].includes("Files");
  main.ondragover = (e) => { if (!drop.isConnected || !hasFile(e)) return; e.preventDefault(); more.open = true; drop.classList.add("over"); };
  main.ondragleave = (e) => { if (!main.contains(e.relatedTarget)) drop.classList.remove("over"); };
  main.ondrop = (e) => {
    if (!drop.isConnected || !hasFile(e)) return;
    e.preventDefault(); drop.classList.remove("over");
    const f = e.dataTransfer.files[0];
    if (f) { more.open = true; pending(f); more.scrollIntoView({ behavior: "smooth", block: "center" }); }
  };
  $$("[data-inst]").forEach((b) => b.onclick = () => {
    const k = b.dataset.inst;
    if (chartSkip.has(k)) chartSkip.delete(k); else chartSkip.add(k);
    if (["guitar", "bass", "drums"].every((i) => chartSkip.has(i))) { chartSkip.delete(k); toast("Leave at least one of guitar, bass or drums on"); }
    b.classList.toggle("on", !chartSkip.has(k)); b.setAttribute("aria-pressed", !chartSkip.has(k));
    $("#instnote").textContent = chartSkip.size ? "Turned-off instruments are left out" : "Tap one off if the song doesn't have it";
  });
  $("#go").onclick = doSearch;
  // a block body: an on… handler that returns false throws the keystroke away
  $("#q").onkeydown = (e) => { if (e.key === "Enter") doSearch(); };
  if (!desk()) $("#batchcard").classList.add("hidden");  // needs the desktop window's folder picker
  $("#pickbatch").onclick = pickBatch;
  homeTip();
  loadSuggestions();
}

let suggestGroup = "All", suggestRun = 0, suggestPoll = 0;
const sgKey = (s) => `${s.artist}|${s.title}`;
function sgSeen() { try { return JSON.parse(localStorage.getItem("sg_seen")) || {}; } catch (e) { return {}; } }
async function loadSuggestions() {
  const box = $("#suggest");
  let songs;
  let res;
  try { res = await api("/api/suggestions"); songs = res.songs; } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
  if (!box.isConnected) return;  // left the page while it loaded
  const when = $("#sgwhen"), nb = $("#sgnew");
  when.innerHTML = res.building ? `<span class="chip"><span class="spinner"></span> Making a new batch…</span>`
    : res.made ? `This batch: ${esc(new Date(res.made * 1000).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }))}.` : "";
  nb.disabled = res.building;
  nb.onclick = async () => {
    nb.disabled = true;
    try { await post("/api/suggestions/new", {}); } catch (e) { toast(e.message); }
    loadSuggestions();
  };
  clearTimeout(suggestPoll);
  if (res.building) {  // check back until the new batch is in, then show it
    const check = async () => {
      let busy = true;
      try { busy = (await api("/api/suggestions")).building; } catch (e) { /* try again */ }
      if (!box.isConnected) return;
      if (busy) suggestPoll = setTimeout(check, 5000);
      else { toast("A new batch of suggestions is in"); loadSuggestions(); }
    };
    suggestPoll = setTimeout(check, 5000);
  }
  const groups = ["All", ...new Set(songs.map((s) => s.group))];
  if (!groups.includes(suggestGroup)) suggestGroup = "All";
  box.innerHTML = `<div class="tabs" style="margin-bottom:10px">${groups.map((g) => `<button data-sg="${esc(g)}">${esc(g)}</button>`).join("")}</div><div id="sglist"></div>`;
  const draw = () => {
    stopPreview();
    $$("[data-sg]", box).forEach((b) => b.classList.toggle("on", b.dataset.sg === suggestGroup));
    const pool = songs.filter((s) => suggestGroup === "All" || s.group === suggestGroup);
    // the songs shown longest ago come first, so every pick gets its turn before any comes round again
    const seen = sgSeen(), turn = Math.max(0, ...Object.values(seen)) + 1;
    const order = pool.map((s) => [seen[sgKey(s)] || 0, Math.random(), s]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const shown = [], artists = new Set();
    for (const [, , s] of order) {  // one song per artist each time
      if (shown.length < 8 && !artists.has(s.artist)) { artists.add(s.artist); shown.push(s); seen[sgKey(s)] = turn; }
    }
    try { localStorage.setItem("sg_seen", JSON.stringify(seen)); } catch (e) { /* not kept */ }
    $("#sglist", box).innerHTML = shown.map((s, i) => `<div class="result">${artHTML(s)}<div class="grow"><div class="ellipsis"><b>${esc(s.artist)} – ${esc(s.title)}</b></div>
      <div class="faint ellipsis">${esc(s.why)}</div></div><button class="btn small" data-find="${i}">Find it</button></div>`).join("") || `<p class="faint">You already have every song in this group.</p>`;
    $$("[data-find]", box).forEach((b) => b.onclick = () => {
      const s = shown[b.dataset.find];
      $("#q").value = `${s.artist} - ${s.title}`;
      $("#q").scrollIntoView({ behavior: "smooth", block: "center" });
      doSearch();
    });
    // covers and clips not fetched yet, one at a time (the PC may only ask for a few a minute)
    const run = ++suggestRun, arts = $$(".art", box);
    (async () => {
      for (const [i, s] of shown.entries()) {
        if (s.sampled) continue;
        if (run !== suggestRun || !box.isConnected) return;
        let m = null;
        try { m = await api("/api/sample?" + qs({ artist: s.artist, title: s.title })); } catch (e) { continue; }
        Object.assign(s, m, { sampled: true });
        if (run === suggestRun) setSample(arts[i], m);
      }
    })();
  };
  $$("[data-sg]", box).forEach((b) => b.onclick = () => { suggestGroup = b.dataset.sg; draw(); });
  $("#sgmore").onclick = draw;
  draw();
}

function pending(f) {
  const [a, t] = namesFromFile(f.name.replace(/\.[^.]+$/, ""));
  const box = $("#pending");
  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="row"><span class="chip accent">${esc(f.name)}</span><span class="faint">${(f.size / 1e6).toFixed(1)} MB</span></div>
    <div class="grid2">
      <div><label class="field">Artist</label><input id="pa" value="${esc(a)}"></div>
      <div><label class="field">Song title</label><input id="pt" value="${esc(t)}"></div>
    </div>
    <button class="btn primary big" id="make">${ICON.rocket} Make my chart</button>`;
  $("#make").onclick = async () => {
    armErrorSound();
    if (isSwift($("#pa").value) && !(await api("/api/settings")).error_off && !(await swiftGate($("#pa").value, $("#pt").value))) return;
    const fd = new FormData();
    fd.append("file", f); fd.append("artist", $("#pa").value); fd.append("title", $("#pt").value); fd.append("skip", [...chartSkip].join(","));
    $("#make").disabled = true; $("#make").innerHTML = `<span class="spinner"></span> Uploading…`;
    try {
      let j = await api("/api/jobs/upload", { method: "POST", body: fd });
      if (j.have) {
        if (!askAnyway(j.have)) { $("#make").disabled = false; $("#make").textContent = "Make my chart"; return; }
        fd.append("anyway", "1");
        j = await api("/api/jobs/upload", { method: "POST", body: fd });
      }
      toast("Added to the queue"); location.hash = "queue";
    } catch (e) { toast(e.message); $("#make").disabled = false; $("#make").textContent = "Make my chart"; }
  };
}

const ytId = (url) => { try { return new URL(url).searchParams.get("v") || url.split("/").pop(); } catch (e) { return ""; } };
const mmss = (s) => s ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "";

async function doSearch() {
  const q = $("#q").value.trim();
  if (!q) return;
  const out = $("#results");
  stopPreview();
  if (/^https?:\/\//.test(q)) {
    try { if (await startChart({ url: q })) { toast("Added to the queue"); location.hash = "queue"; } }
    catch (e) { toast(`Couldn't start it: ${e.message}`); }
    return;
  }
  out.innerHTML = `<div class="empty"><span class="spinner"></span><div>Searching charts, song details and YouTube…</div></div>`;
  try {
    const r = await api("/api/search?" + qs({ q }));
    const d = r.details, song = d || r.song || {};
    out.innerHTML = `
      ${song.title ? `<div class="result songcard">${artHTML(song)}<div class="grow"><div class="ellipsis"><b>${esc(song.title)}</b></div>
        <div class="muted ellipsis" id="songline">${esc([song.artist, d && d.album, d && d.year, d && d.genre].filter(Boolean).join(" · "))}</div>
        <div class="faint" id="clipnote">Finding a clip…</div></div></div>` : ""}
      ${r.errors.length ? `<p class="chip yellow">${esc(r.errors.join("; "))}</p>` : ""}
      ${r.have && r.have.length ? `<div class="havebox"><b>You already have this</b>${haveLines(r.have).map((l) => `<div>${esc(l)}</div>`).join("")}</div>` : ""}
      <h2 style="margin-top:16px">Already charted by the community</h2>
      ${r.charts.length ? r.charts.map((c, i) => `
        <div class="result"><div class="grow"><div class="ellipsis"><b>${esc(c.artist)} – ${esc(c.name)}</b></div>
          <div class="faint">charted by ${esc(c.charter)}${c.parts ? " · " + esc(c.parts) : ""}</div></div>
          <button class="btn small" data-chart="${i}">Download</button></div>`).join("")
        : `<p class="faint">No human-made chart found, so making one is the way to go.</p>`}
      <h2 style="margin-top:16px">Make a chart from YouTube</h2>
      ${r.videos.length ? `<p class="faint" style="margin:-6px 0 6px">Tap a picture to hear 30 seconds of that upload before you chart it.</p>` : ""}
      ${r.videos.map((v, i) => `
        <div class="result">
          <button class="vthumb" data-audio="/api/video/sample?${esc(qs({ url: v.url }))}" data-from="30" aria-label="Play a sample"><img class="thumb" src="https://i.ytimg.com/vi/${esc(ytId(v.url))}/mqdefault.jpg" alt="" loading="lazy">${PP_HTML}</button>
          <div class="grow"><div class="ellipsis"><b>${esc(v.title)}</b></div>
            <div class="faint">${esc(v.channel)} · ${mmss(v.seconds)} ${v.best ? `<span class="chip green">Best match</span>` : ""}</div></div>
          <button class="btn primary small" data-video="${i}">Chart this</button></div>`).join("") || `<p class="faint">No videos found.</p>`}`;
    // album, year and genre take a few seconds (MusicBrainz): the results don't wait for them
    const line = $("#songline", out);
    if (!d && song.title && song.artist) api("/api/search/details?" + qs({ artist: song.artist, title: song.title })).then(({ details: x }) => {
      if (x && line.isConnected) line.textContent = [song.artist, x.album, x.year, x.genre].filter(Boolean).join(" · ");
    }).catch(() => {});
    if (song.title) fillSample($(".songcard .art", out), song.artist || "", song.title).then((ok) => {
      const note = $("#clipnote", out);
      if (note) note.textContent = ok ? "Tap the cover for a 30-second clip, to check it's the right song." : "No clip found for this one.";
    });
    $$("[data-chart]", out).forEach((b) => b.onclick = async () => {
      const c = r.charts[b.dataset.chart];
      b.disabled = true; b.innerHTML = `<span class="spinner"></span>`;
      try {
        let s = await post("/api/charts/download", c);
        if (s.have) {
          if (!askAnyway(s.have)) { b.disabled = false; b.textContent = "Download"; return; }
          s = await post("/api/charts/download", { ...c, anyway: true });
        }
        b.textContent = "Saved ✓"; toast("Saved to " + s.saved);
      }
      catch (e) { toast(e.message); b.disabled = false; b.textContent = "Download"; }
    });
    $$("[data-video]", out).forEach((b) => b.onclick = async () => {
      const v = r.videos[b.dataset.video];
      b.disabled = true; b.innerHTML = `<span class="spinner"></span>`;
      try {
        if (await startChart({ url: v.url, artist: v.artist, title: v.song })) { toast(`Charting ${v.artist} – ${v.song}`); location.hash = "queue"; }
        else { b.disabled = false; b.textContent = "Chart this"; }
      } catch (e) { toast(`Couldn't start it: ${e.message}`); b.disabled = false; b.textContent = "Chart this"; }
    });
  } catch (e) { out.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; }
}

async function pickBatch() {
  const d = await desk().pick_folder();
  if (!d) return;
  const box = $("#batch");
  box.innerHTML = `<div class="empty"><span class="spinner"></span></div>`;
  const r = await api("/api/library/batch?" + qs({ folder: d }));
  box.innerHTML = `
    <div class="faint" style="margin:12px 0 6px">${r.files.length} song${r.files.length === 1 ? "" : "s"} in ${esc(r.folder)} · names are looked up again while converting</div>
    <div class="list">${r.files.map((f, i) => `
      <div class="item"><input type="checkbox" class="bf" data-i="${i}" ${f.have.length ? "" : "checked"} style="width:18px;height:18px;accent-color:var(--accent)">
        <div class="grow"><div class="grid2"><input class="ba" value="${esc(f.artist)}" placeholder="Artist"><input class="bt" value="${esc(f.title)}" placeholder="Song title"></div>
        <div class="faint" style="margin-top:4px">${esc(f.file)}${f.have.length ? ` · <span style="color:var(--warn)">you already have ${esc(haveLines(f.have)[0])}; tick to make it anyway</span>` : ""}</div></div></div>`).join("")}</div>
    <button class="btn primary" id="runbatch" style="margin-top:12px" ${r.files.length ? "" : "disabled"}>Convert ${r.files.length} songs</button>`;
  $("#runbatch").onclick = async () => {
    const rows = $$(".item", box);
    let n = 0;
    for (const row of rows) {
      if (!$(".bf", row).checked) continue;
      const f = r.files[$(".bf", row).dataset.i];
      if (await startChart({ path: f.path, artist: $(".ba", row).value, title: $(".bt", row).value, anyway: !!f.have.length })) n++;
    }
    toast(`${n} songs added to the queue`); if (n) location.hash = "queue";
  };
}

// ---------- queue ----------
const STATUS_CHIP = { queued: ["", "Waiting"], running: ["accent", "Working"], done: ["green", "Done"], failed: ["red", "Failed"], cancelled: ["", "Cancelled"] };
const VERDICT = { green: ["green", "Looks good"], yellow: ["yellow", "Check flagged spots"], red: ["red", "Has problems"] };

// the line under a job's progress bar. The server says how long it expects (chc.eta); the page counts
// down from there between polls
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const roughly = (s) => (s < 50 ? "under a minute" : `about ${Math.round(s / 60)} min`);
function etaText(j) {
  if (!j || j.left === undefined) return "";
  const since = (Date.now() - (S.jobsAt || Date.now())) / 1000;
  if (j.status === "queued") return `${j.wait > 5 ? `Starts in ${roughly(j.wait - since)} · ` : ""}takes ${roughly(j.left)}`;
  const left = j.left - since;
  return `${left > 4 ? `About ${clock(left)} left` : "Almost done"} · ${clock(j.elapsed + since)} so far`;
}
setInterval(() => $$("[data-eta]").forEach((el) => { el.textContent = etaText(S.jobs.find((j) => j.id === el.dataset.eta)); }), 1000);

const barAt = {};  // where each job's progress bar stood at the last draw
function renderQueue() {
  const jobs = S.jobs;
  page("Queue", "Songs being made, one at a time on your PC's graphics card. Vote for the waiting songs you want first.",
    jobs.length ? `<div class="stack">${jobs.map((j) => {
      const [cc, ct] = STATUS_CHIP[j.status] || ["", j.status];
      const step = j.status === "running" ? (j.steps[j.step] || "Starting") : j.status === "done" ? (j.kind === "spots" ? `${j.result.spots ?? 0} spots to check` : j.kind === "fill" ? (j.result.added ? `${j.result.added} notes added` : "Nothing there it could chart") : "Saved to staging") : j.message || "";
      const v = j.result && j.result.verdict && VERDICT[j.result.verdict];
      return `<div class="card">
        <div class="row spread"><div class="grow"><b class="ellipsis" style="display:block">${esc(j.title)}</b>
          <div class="faint">${{ update: "Updating chart · ", rechart: "Recharting · ", spots: "Finding check spots · ", fill: "Filling a gap · " }[j.kind] || ""}${esc(step)}${j.note ? ` · ${esc(j.note)}` : ""}${j.by ? ` · from ${esc(j.by)}` : ""}</div></div>
          <span class="chip ${cc}">${ct}</span></div>
        ${j.status === "running" || j.status === "queued" ? `<div class="bar" style="margin-top:12px"><i data-bar="${j.id}" data-to="${Math.round(j.progress * 100)}" style="width:${barAt[j.id] ?? 0}%"></i></div><div class="faint" data-eta="${j.id}" style="margin-top:6px;font-variant-numeric:tabular-nums">${etaText(j)}</div>` : ""}
        <div class="row" style="margin-top:12px">
          ${v ? `<span class="chip ${v[0]}">${v[1]}</span>` : ""}
          ${j.status === "queued" ? `<button class="vote${(j.votes || []).includes(S.me.who) ? " on" : ""}" data-vote="${j.id}" title="${esc((j.votes || []).join(", ") || "Vote to chart this one sooner")}">&#9650; <b>${(j.votes || []).length}</b></button>` : ""}<span class="grow"></span>
          ${(j.status === "running" || j.status === "queued") && (owner() || j.by === S.me.name) ? `<button class="btn small" data-cancel="${j.id}">Cancel</button>` : ""}
          ${j.status === "failed" && j.result && j.result.have && owner() ? `<button class="btn small" data-anyway="${j.id}">Make it anyway</button>` : ""}
          ${j.status === "done" && j.kind !== "spots" ? `<button class="btn primary small" data-review="${esc(j.result.folder)}">Review</button>` : ""}
        </div></div>`;
    }).join("")}</div>` : `<div class="card empty">Nothing in the queue. Make a chart from the Create tab.</div>`,
    owner() && jobs.some((j) => ["done", "failed", "cancelled"].includes(j.status)) ? `<button class="btn" id="clear">Clear finished</button>` : "");
  $$("[data-bar]").forEach((i) => {
    barAt[i.dataset.bar] = Number(i.dataset.to);
    requestAnimationFrame(() => requestAnimationFrame(() => { i.style.width = i.dataset.to + "%"; }));
  });
  $$("[data-cancel]").forEach((b) => b.onclick = async () => { await post(`/api/jobs/${b.dataset.cancel}/cancel`); refresh(); });
  $$("[data-anyway]").forEach((b) => b.onclick = async () => { b.disabled = true; await post(`/api/jobs/${b.dataset.anyway}/anyway`); refresh(); });
  $$("[data-vote]").forEach((b) => b.onclick = async () => { try { await post(`/api/jobs/${b.dataset.vote}/vote`); } catch (e) { toast(e.message); } refresh(); });
  $$("[data-review]").forEach((b) => b.onclick = () => openReview(b.dataset.review));
  const c = $("#clear"); if (c) c.onclick = async () => { await post("/api/jobs/clear"); refresh().then(renderQueue); };
}

// ---------- sorting (shared by Staging and Quickplay) ----------
const SORTS = [["artist", "Artist"], ["title", "Title"], ["album", "Album"], ["year", "Year"], ["recent", "Recently added"]];
const sortKey = (v) => { try { return localStorage.getItem("sort_" + v) || "artist"; } catch (e) { return "artist"; } };
const sortName = (t) => (t || "").replace(/^the\s+/i, "").toLowerCase();
function sortSongs(list, key) {
  const by = (f) => (a, b) => {
    const x = f(a), y = f(b);
    if (!x !== !y) return x ? -1 : 1;  // blanks last
    return x < y ? -1 : x > y ? 1 : 0;
  };
  const t = by((s) => sortName(s.title || s.name)), ar = by((s) => sortName(s.artist));
  const cmp = {
    artist: (a, b) => ar(a, b) || t(a, b),
    title: (a, b) => t(a, b) || ar(a, b),
    album: (a, b) => by((s) => sortName(s.album))(a, b) || ar(a, b) || t(a, b),
    year: (a, b) => by((s) => s.year)(a, b) || ar(a, b) || t(a, b),
    recent: (a, b) => b.modified - a.modified,
  }[key] || ((a, b) => ar(a, b) || t(a, b));
  return [...list].sort(cmp);
}
const sortSelect = (v) => `<label class="sortsel faint">Sort <select data-sort="${v}">${SORTS.map(([k, l]) =>
  `<option value="${k}" ${sortKey(v) === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
function wireSort(v, redraw) {
  const sel = $(`[data-sort="${v}"]`);
  if (sel) sel.onchange = () => { try { localStorage.setItem("sort_" + v, sel.value); } catch (e) { /* not kept */ } redraw(); };
}

// ---------- staging ----------
let stagingFilter = "all";
const MY_CHIP = `<span class="chip green">My chart</span>`;
const DL_CHIP = `<span class="chip">Downloaded</span>`;
const initials = (s) => (s || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const coverHTML = (s, cls = "cover", w = 300) => s.has_cover
  ? `<img class="${cls}" src="/api/cover?${qs({ folder: s.folder, v: s.cover_v || 0, w })}" alt="" loading="lazy">`
  : `<div class="${cls} ph">${esc(initials(s.title || s.name))}</div>`;

async function renderStaging(reviewAll = false) {
  page("Staging", "New charts land here first. Check them, then publish to your live library.",
    `<div class="empty"><span class="spinner"></span>${reviewAll ? "<div>Checking every song…</div>" : ""}</div>`,
    `${owner() ? `<button class="btn" id="fillcovers">Find missing covers</button> ` : ""}<button class="btn" id="checkall">Check all</button>`);
  $("#checkall").onclick = () => renderStaging(true);
  if (owner()) $("#fillcovers").onclick = async (e) => {
    const missing = (S.staging ? S.staging.songs : []).filter((x) => (x.ours || x.downloaded) && !x.has_cover).map((x) => x.folder);
    if (!missing.length) { toast("Every song already has a cover"); return; }
    e.target.disabled = true; e.target.textContent = `Finding ${missing.length} cover${missing.length === 1 ? "" : "s"}…`;
    try {
      const r = await post("/api/cover/fill", { folders: missing });
      toast(`Added ${r.done.length} cover${r.done.length === 1 ? "" : "s"}` + (r.missed.length ? ` · no clear match for ${r.missed.length} (open the song to pick one)` : ""));
    } catch (err) { toast(err.message); }
    renderStaging();
  };
  let r;
  try { r = await api("/api/staging?" + qs({ review_all: reviewAll })); } catch (e) { $("#main").innerHTML += `<p class="chip red">${esc(e.message)}</p>`; return; }
  S.staging = r;
  // downloaded charts go through staging like RockWizard's own; "My charts" is for hand charts
  const made = r.songs.filter((s) => s.ours || s.downloaded), hand = r.songs.filter((s) => !s.ours && !s.downloaded);
  const songs = sortSongs(stagingFilter === "mine" ? hand : made, sortKey("staging")).filter((s) => stagingFilter === "all" || stagingFilter === "mine" || s.status === stagingFilter);
  const counts = { all: made.length, draft: made.filter((s) => s.status === "draft").length, reviewed: made.filter((s) => s.status === "reviewed").length, mine: hand.length };
  $("#main").querySelector(".empty").outerHTML = `
    <div class="row spread wrap" style="margin-bottom:14px">
      <div class="tabs">${[["all", "All"], ["draft", "To review"], ["reviewed", "Reviewed"], ["mine", "My charts"]].map(([k, l]) =>
        `<button class="${stagingFilter === k ? "on" : ""}" data-filter="${k}">${l} <span class="faint">${counts[k]}</span></button>`).join("")}</div>
      <div class="row" style="gap:12px;min-width:0">${sortSelect("staging")}</div>
    </div>
    ${songs.length ? `<div class="songs">${songs.map((s) => {
      const v = s.verdict && VERDICT[s.verdict];
      const staged = s.ours || s.downloaded;
      return `<div class="song" data-open="${esc(s.folder)}" ${staged ? "" : `data-hand="1"`}>${coverHTML(s)}
        <div class="meta"><div class="t ellipsis">${esc(s.title || s.name)}</div>
          <div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div>
          <div class="row wrap" style="margin-top:8px;gap:6px">
            ${s.downloaded ? DL_CHIP : ""}${!staged ? (s.mine ? MY_CHIP : `<span class="chip">Not marked yet</span>`) : v ? `<span class="chip ${v[0]}">${v[0] === "green" ? "✓" : v[0] === "yellow" ? "!" : "✕"} ${v[0] === "green" ? "OK" : v[0] === "yellow" ? "Check" : "Problems"}</span>` : `<span class="chip">Not checked</span>`}
            ${s.status === "reviewed" && staged ? `<span class="chip accent">Reviewed</span>` : ""}${byChip(s)}
            ${owner() && staged ? `<button class="btn small danger" data-del="${esc(s.folder)}" data-title="${esc(s.title || s.name)}" style="margin-left:auto">Delete</button>` : ""}
          </div></div></div>`;
    }).join("")}</div>` : `<div class="card empty">No songs here yet.</div>`}`;
  $$("[data-filter]").forEach((b) => b.onclick = () => { stagingFilter = b.dataset.filter; renderStaging(); });
  wireSort("staging", () => renderStaging());
  $$("[data-open]").forEach((c) => c.onclick = () => openReview(c.dataset.open, !!c.dataset.hand));
  $$("[data-del]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); deleteFromStaging(b.dataset.del, b.dataset.title); });
}

async function deleteFromStaging(folder, title) {
  if (!confirm(`Delete “${title}” from staging?\n\nIt goes to the Recycle Bin, so you can still get it back.`)) return;
  try { await post("/api/staging/remove", { folder }); toast("Moved to the Recycle Bin"); closeDrawer(); renderStaging(); } catch (e) { toast(e.message); }
}

function closeDrawer() { stopListening(); $$(".scrim, .drawer").forEach((e) => e.remove()); }

// ---------- checks: what each one suggests doing ----------
const SUGGEST = {
  phantom: (f) => `Probably another instrument bleeding through. Listen with only the ${f.inst} on; if there's nothing there, take the notes out.`,
  missed: () => "The model can listen to just that stretch again, more closely, and fill it in.",
  tempo: () => "No automatic fix. Watch it there: if the notes drift off the music, convert the song again.",
  levels: () => "Rechart (under More) can make the easier levels again.",
};
function findingHTML(f, canFix) {
  const acts = !canFix || f.level === "info" ? "" : [
    f.times.length ? `<button class="btn small" data-show="${f.key}">Show me</button>` : "",
    f.kind === "phantom" ? `<button class="btn small" data-checkfix="${f.key}">Remove those notes</button>` : "",
    f.kind === "missed" ? `<button class="btn small" data-checkfix="${f.key}">Fill it in</button>` : "",
    `<button class="btn small" data-checkok="${f.key}">It's fine</button>`].join("");
  return `<div class="finding"><span class="lv ${f.level}"></span><div class="grow">${esc(f.text)}
    ${acts && SUGGEST[f.kind] ? `<div class="faint">${esc(SUGGEST[f.kind](f))}</div>` : ""}
    ${acts ? `<div class="row wrap acts">${acts}</div>` : ""}</div></div>`;
}
function wireChecks(dr, s, findings, redraw) {
  const by = (key) => findings.find((f) => f.key === key);
  $$("[data-show]", dr).forEach((b) => b.onclick = () => {
    const f = by(b.dataset.show);
    openHighway(s, { part: f.inst, from: f.times[0][0], to: f.times[0][1], review: f.kind === "phantom" });
  });
  $$("[data-checkfix]", dr).forEach((b) => b.onclick = async () => {
    const f = by(b.dataset.checkfix);
    if (!confirm(f.kind === "phantom" ? `Remove the ${f.inst} notes in the flagged stretch?\n\nThe old chart is backed up first.`
      : `Have the model listen again and fill in ${f.inst}?\n\nOnly the flagged stretch changes, and the old chart is backed up first.`)) return;
    b.disabled = true;
    try {
      const r = await post("/api/check/fix", { folder: s.folder, key: f.key });
      if (r.job) { toast("In the queue. It takes a minute or two."); closeDrawer(); location.hash = "queue"; return; }
      toast(`Removed ${plural(r.removed, "note")}`); redraw();
    } catch (e) { toast(e.message); b.disabled = false; }
  });
  $$("[data-checkok]", dr).forEach((b) => b.onclick = async () => {
    try { await post("/api/check/ok", { folder: s.folder, key: b.dataset.checkok }); redraw(); } catch (e) { toast(e.message); }
  });
}

// ---------- Listen: the whole song from a song's panel ----------
// One file, mixed by the server from the ticked instruments, so nothing drifts apart.
let listening = null;
function stopListening() {
  if (!listening) return;
  const a = listening; listening = null;
  a.pause(); a.removeAttribute("src"); a.load();
}
function listenHTML(s, stems) {
  const names = { song: "Song", guitar: s.ours ? "Guitar & others" : "Guitar", rhythm: "Rhythm", bass: "Bass", drums: "Drums", vocals: "Vocals", keys: "Keys" };
  return `<div class="listen"><button class="btn" id="listen">${ICON.play} Listen</button>${stems.length < 2 ? "" : `
    <details class="pick"><summary class="btn" aria-label="Choose instruments" title="Choose instruments">&#9662;</summary><div class="pickmenu">
      ${stems.map((k) => `<label class="check"><input type="checkbox" data-stem="${esc(k)}" checked> ${esc(names[k] || k.replace(/_/g, " "))}</label>`).join("")}</div></details>`}</div>`;
}
function wireListen(dr, s) {
  const btn = $("#listen", dr), bar = $("#player", dr), seek = $("#lseek", dr), time = $("#ltime", dr);
  const boxes = $$("[data-stem]", dr), menu = $(".pick", dr);
  const show = () => {
    const a = listening;
    btn.innerHTML = !a || a.paused ? `${ICON.play} Listen` : a.readyState < 3 ? `<span class="spinner"></span> Loading` : "&#10074;&#10074; Pause";
  };
  const tick = () => {
    const a = listening; if (!a || !a.duration) return;
    seek.max = a.duration; seek.value = a.currentTime;
    time.textContent = `${mmss(a.currentTime) || "0:00"} / ${mmss(a.duration)}`;
  };
  const load = (from, play) => {
    stopListening(); stopPreview();
    const q = { folder: s.folder }, only = boxes.filter((b) => b.checked).map((b) => b.dataset.stem);
    if (only.length < boxes.length) q.only = only.join(",");
    const a = listening = new Audio("/api/chart/audio?" + qs(q));
    a.currentTime = from;
    a.onplaying = a.onpause = a.onwaiting = show;
    a.onloadedmetadata = a.ontimeupdate = tick;
    a.onended = () => { a.currentTime = 0; show(); };
    a.onerror = () => { if (a === listening) { toast("Couldn't load this song's audio"); stopListening(); show(); } };
    if (play) a.play().catch(() => {});
    bar.hidden = false; show();
  };
  btn.onclick = () => {
    if (!listening) load(Number(seek.value) || 0, true);
    else if (listening.paused) listening.play().catch(() => {});
    else listening.pause();
  };
  seek.oninput = () => { if (listening) listening.currentTime = Number(seek.value); };
  boxes.forEach((b) => b.onchange = () => {
    if (!boxes.some((x) => x.checked)) { b.checked = true; toast("Keep at least one instrument on"); return; }
    if (listening) load(listening.currentTime, !listening.paused);  // same spot, new mix
  });
  if (menu) dr.addEventListener("click", (e) => { if (menu.open && !menu.contains(e.target)) menu.open = false; });
}

// how a chart plays, rated per part after playing it (friends too); the training runs read these
const RATE = [["good", "Good"], ["ok", "OK"], ["bad", "Bad"]];
const ISSUE_TEXT = { notes: ["Too many notes", "Too few notes"], chords: ["Too many chords", "Too few chords"],
  sustains: ["Holds too long", "Holds too short"], hopos: ["Too many hammer-ons", "Too few hammer-ons"] };
const flagged = (s, k) => s.ratings[k] === "ok" || s.ratings[k] === "bad";  // tags are for parts with something wrong
function issuesHTML(s, k) {
  const opts = owner() && s.issue_options[k];
  if (!opts) return "";
  return `<div class="issues ${flagged(s, k) ? "" : "hidden"}" data-issues="${k}">${opts.flatMap((i) => ["+", "-"].map((sg, n) =>
    `<button class="issue ${s.issues[k].includes(i + sg) ? "on" : ""}" data-issue="${i + sg}" data-inst="${k}">${ISSUE_TEXT[i][n]}</button>`)).join("")}</div>`;
}

function rateHTML(s) {
  const parts = ["guitar", "bass", "drums", "vocals"].filter((k) => s.tiers[k] !== "-1" && (s.tiers[k] || (k !== "vocals" && s.stems.includes(k))));
  if (!parts.length) return "";
  return `<details class="fold"><summary><h2>How does it play?</h2> <span class="faint" id="ratesum">${esc(rateSummary(s))}</span></summary>
    <p class="faint" style="margin-top:0">Played it? Rate each part. If something's off, tap what. Once two charts agree, new charts adjust.</p>
    ${parts.map((k) => `<div class="row spread rate"><span>${k}</span><div class="tabs">${RATE.map(([v, l]) =>
      `<button class="${s.ratings[k] === v ? "on" : ""}" data-rate="${k}" data-v="${v}">${l}</button>`).join("")}</div></div>${issuesHTML(s, k)}`).join("")}
    <div class="row" style="margin-top:12px;gap:8px"><input id="ratenote" class="grow" placeholder="What's off? e.g. solo too sparse, chorus wrong" value="${esc(s.rating_note || "")}">
      <button class="btn small" id="savenote">Save</button></div>
    <div class="faint" id="ratedby" style="margin-top:6px">${s.rated_by ? `Last rated by ${esc(s.rated_by)}` : ""}</div></details>`;
}
const rateSummary = (s) => ["guitar", "bass", "drums", "vocals"].filter((k) => (s.ratings || {})[k]).map((k) => `${k} ${s.ratings[k] === "ok" ? "OK" : s.ratings[k]}`).join(" · ") || "Not rated";

function wireRating(dr, s) {
  const send = async (body) => {
    const r = await post("/api/song/rating", { folder: s.folder, ...body });
    Object.assign(s, { ratings: r.ratings, issues: r.issues, rating_note: r.rating_note, rated_by: r.rated_by });
    $$("[data-rate]", dr).forEach((b) => b.classList.toggle("on", s.ratings[b.dataset.rate] === b.dataset.v));
    $$("[data-issues]", dr).forEach((b) => b.classList.toggle("hidden", !flagged(s, b.dataset.issues)));
    $$("[data-issue]", dr).forEach((b) => b.classList.toggle("on", s.issues[b.dataset.inst].includes(b.dataset.issue)));
    $("#ratedby", dr).textContent = s.rated_by ? `Last rated by ${s.rated_by}` : "";
    $("#ratesum", dr).textContent = rateSummary(s);
  };
  $$("[data-issue]", dr).forEach((b) => b.onclick = async () => {
    const k = b.dataset.inst, t = b.dataset.issue, had = s.issues[k].includes(t);
    const tags = s.issues[k].filter((x) => x.slice(0, -1) !== t.slice(0, -1)).concat(had ? [] : [t]);  // one direction per issue
    try { await send({ inst: k, tags }); } catch (e) { toast(e.message); }
  });
  $$("[data-rate]", dr).forEach((b) => b.onclick = async () => {
    const k = b.dataset.rate, v = s.ratings[k] === b.dataset.v ? "" : b.dataset.v;  // tap again to clear
    try { await send({ inst: k, rating: v }); toast(v ? `${k}: ${v === "ok" ? "OK" : v}` : `${k} rating cleared`); } catch (e) { toast(e.message); }
  });
  const note = $("#ratenote", dr);
  if (!note) return;
  const saveNote = async () => { try { await send({ note: note.value }); toast("Note saved"); } catch (e) { toast(e.message); } };
  $("#savenote", dr).onclick = saveNote;
  note.onkeydown = (e) => { if (e.key === "Enter") saveNote(); };
}

// keep or redo a song part by part
const RC_LEVEL = { expert: "Expert", hard: "Hard", medium: "Medium", easy: "Easy" };
function rcLabel(v, c) {
  return { keep: c.by === "ai" ? "Keep (AI)" : "Keep (yours)", ai: c.have ? "Redo with AI" : "Make with AI", make: "From Expert",
    words: "AI melody, your words", empty: c.have ? "Remove" : "Leave empty", none: c.have ? "Remove" : "Leave empty" }[v];
}
const rcSelect = (c, attrs) => `<select ${attrs}>${c.choices.map((v) => `<option value="${v}"${v === c.pick ? " selected" : ""}>${rcLabel(v, c)}</option>`).join("")}</select>`;

function rechartHTML(o) {
  if (o.blocked) return `<details class="fold"><summary><h2>Rechart</h2> <span class="faint">Not possible</span></summary><p class="faint" style="margin:0">Can't rechart this song: ${esc(o.blocked)}.</p></details>`;
  return `<details class="fold"><summary><h2>Rechart</h2></summary>
    <p class="faint">Choose what stays and what gets redone. Anything you keep stays note for note.</p>
    ${o.ai ? `<button class="btn small" id="rc-full">Full rechart: set everything to AI</button>` : ""}
    ${Object.entries(o.parts).map(([inst, row]) => `<div class="rc-row"><div class="rc-name">${inst}</div><div class="rc-levels">
      ${o.levels.map((lv) => `<label><span class="faint">${RC_LEVEL[lv]}</span>${rcSelect(row[lv], `data-rc="${inst}" data-lv="${lv}"`)}</label>`).join("")}</div></div>`).join("")}
    <div class="rc-row"><div class="rc-name">vocals</div><div class="rc-levels"><label><span class="faint">${o.vocals.have === "words" ? "Your lyrics" : "Part"}</span>${rcSelect(o.vocals, `data-rc="vocals"`)}</label></div></div>
    <div class="rc-row rc-levels" id="rc-more">
      <label id="rc-stylebox"><span class="faint">AI guitar style</span><select id="rc-style">${o.styles.map((v) => `<option value="${v}">${{ normal: "Normal", cleaner: "Cleaner (fewer notes)", busier: "Busier (more notes)" }[v]}</option>`).join("")}</select></label>
      ${o.sections.length ? `<label id="rc-sectionbox"><span class="faint">Redo with AI in</span><select id="rc-section"><option value="">Whole song</option>${o.sections.map((x) => `<option value="${x.from}">${esc(x.name)} only</option>`).join("")}</select></label>` : ""}
    </div>
    <div class="row wrap" style="margin-top:12px"><button class="btn primary" id="rc-go" disabled>Rechart</button><span class="faint" id="rc-sum"></span></div>
    ${o.ai ? "" : `<p class="faint" style="margin-bottom:0">AI parts need one whole-song audio file, and this song's audio is split up or missing.</p>`}</details>`;
}

function wireRechart(dr, s) {
  const o = s.rechart;
  if (!o || o.blocked) return;
  const go = $("#rc-go", dr), sum = $("#rc-sum", dr), picks = $$("[data-rc]", dr);
  const sel = (inst, lv) => picks.find((p) => p.dataset.rc === inst && p.dataset.lv === lv);
  const allow = (p, v, ok, fallback) => {
    const opt = [...p.options].find((x) => x.value === v);
    if (!opt) return;
    opt.disabled = !ok;
    if (!ok && p.value === v) p.value = fallback;
  };
  const onePart = () => { const x = $("#rc-section", dr); return x && x.value !== "" && Object.keys(o.parts).some((inst) => sel(inst, "expert").value === "ai") ? x.selectedOptions[0].text : ""; };
  const changes = () => picks.flatMap((p) => {
    const inst = p.dataset.rc, lv = p.dataset.lv, c = lv ? o.parts[inst][lv] : o.vocals;
    if (onePart() && !lv) return [];  // vocals stay out of a one-section redo
    if (p.value === "keep" || ((p.value === "empty" || p.value === "none") && !c.have)) return [];
    return [`${inst}${lv ? " " + RC_LEVEL[lv] : ""}: ${rcLabel(p.value, c)}`];
  });
  const update = () => {
    Object.keys(o.parts).forEach((inst) => {
      const top = sel(inst, "expert").value;
      o.levels.slice(1).forEach((lv) => {
        allow(sel(inst, lv), "make", top !== "empty", "empty");
        if (inst === "drums") allow(sel(inst, lv), "keep", top === "keep", top === "empty" ? "empty" : "make");  // cymbals and toms are shared
      });
    });
    const anyAi = Object.keys(o.parts).some((inst) => sel(inst, "expert").value === "ai");
    $("#rc-more", dr).style.display = anyAi ? "" : "none";
    $("#rc-stylebox", dr).style.display = sel("guitar", "expert").value === "ai" ? "" : "none";
    const n = changes().length;
    go.disabled = !n;
    sum.textContent = n ? `${n} change${n === 1 ? "" : "s"}` : "Nothing to change yet";
  };
  picks.forEach((p) => p.onchange = update);
  if ($("#rc-section", dr)) $("#rc-section", dr).onchange = update;
  const full = $("#rc-full", dr);
  if (full) full.onclick = () => {
    Object.keys(o.parts).forEach((inst) => o.levels.forEach((lv) => { sel(inst, lv).value = lv === "expert" ? "ai" : "make"; }));
    const sung = picks.find((p) => p.dataset.rc === "vocals");
    if ([...sung.options].some((x) => x.value === "ai")) sung.value = "ai";
    if ($("#rc-section", dr)) $("#rc-section", dr).value = "";
    update();
    toast("Everything is set to AI. Press Rechart to start");
  };
  update();
  go.onclick = async () => {
    const where = onePart() ? `${onePart()}: AI parts change only there, and their lower levels are rebuilt to match.\n\n` : "";
    if (!confirm(`${where}${changes().join("\n")}\n\nEverything else stays exactly as it is. Your original chart is backed up first.`)) return;
    const plan = { vocals: picks.find((p) => p.dataset.rc === "vocals").value };
    Object.keys(o.parts).forEach((inst) => { plan[inst] = Object.fromEntries(o.levels.map((lv) => [lv, sel(inst, lv).value])); });
    plan.guitar_style = $("#rc-style", dr).value;
    const part = $("#rc-section", dr);
    if (part && part.value !== "" && Object.keys(o.parts).some((inst) => sel(inst, "expert").value === "ai")) plan.section = Number(part.value);
    try { await post("/api/jobs/rechart", { folder: s.folder, plan }); toast("Recharting"); closeDrawer(); location.hash = "queue"; } catch (e) { toast(e.message); }
  };
}

async function openReview(folder, live = false) {
  closeDrawer();
  const scrim = document.createElement("div"); scrim.className = "scrim"; scrim.onclick = closeDrawer;
  const dr = document.createElement("div"); dr.className = "drawer";
  dr.innerHTML = `<div class="empty"><span class="spinner"></span><div>${live ? "Loading…" : "Checking the chart…"}</div></div>`;
  document.body.append(scrim, dr);
  let s;
  try { s = await api(live ? "/api/live/song?" + qs({ folder }) : "/api/staging/review?" + qs({ folder })); }
  catch (e) { dr.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
  const v = live ? null : VERDICT[s.verdict];
  const order = { red: 0, yellow: 1, info: 2 };
  const findings = live ? [] : [...s.findings].sort((a, b) => order[a.level] - order[b.level]);
  const editable = owner() && (!live || s.ours || s.mine);  // other people's charts are only viewed, never changed
  const allClear = !findings.some((f) => f.level !== "info");
  const canFix = !live && owner() && s.ours;
  const findingsHTML = findings.map((f) => findingHTML(f, canFix)).join("");
  const order2 = ["song", "guitar", "rhythm", "bass", "drums", "vocals"];
  const stems = s.stems.filter((k) => !/^(preview|crowd)/i.test(k)).sort((a, b) => (order2.indexOf(a) + 1 || 9) - (order2.indexOf(b) + 1 || 9));
  const local = S.settings.local, faved = S.hearts.mine.has(s.key);
  const watchLabel = owner() && s.ours ? "Watch / edit chart" : "Watch chart";  // notes can be fixed on our own charts
  const note = !live || !owner() ? "" : s.ours ? "Changes here reach the Deck with the next Syncthing sync." : s.rechart ? "Only the parts you pick in Rechart ever change." : "Human-made charts are view-only here, so they're never changed by accident.";
  dr.innerHTML = `
    <div class="row spread"><span class="faint">${s.mine ? "My chart" : live ? "Quickplay" : "Review"}</span>
      <div class="row" style="gap:8px"><button class="btn small heartbtn${faved ? " hearted" : ""}" id="heartbtn" aria-label="Favourite" title="${faved ? "Favourite" : "Add to favourites"}">${HEART}</button><button class="btn small" id="x">Close</button></div></div>
    <div class="head" style="margin:14px 0 16px">${coverHTML(s, s.has_cover ? "" : "ph cover", 0)}
      <div class="grow"><h2 style="margin:0">${esc(s.title || s.name)}</h2>
        <div class="muted">${esc(s.artist)}${s.album ? ` · ${esc(s.album)}` : ""}${s.year ? ` · ${esc(s.year)}` : ""}</div>
        <div class="row wrap" style="margin-top:8px;gap:6px">${live
          ? (s.ours ? `<span class="chip accent">RockWizard</span>` : s.mine ? MY_CHIP : `<span class="chip">Human chart</span>`)
          : `<span class="chip ${v[0]}">${v[1]}</span><span class="chip">${esc(s.status)}</span>`}${byChip(s)}</div>
        <div class="tiers" style="margin-top:8px">${["guitar", "bass", "drums"].filter((k) => s.tiers[k] !== "-1").map((k) => `<span>${k} <b>${esc(s.tiers[k] || "–")}</b></span>`).join("")}</div>
      </div></div>
    <div class="actions">
      ${owner() && !live ? `<button class="btn primary wide" id="pub" title="Moves the song into your live folder; Syncthing takes it to the Deck">${ICON.rocket} Publish to live</button>` : ""}
      ${stems.length ? listenHTML(s, stems) : ""}
      <button class="btn" id="watch">${ICON.play} ${watchLabel}</button>
      ${owner() && local ? playHTML() : ""}
      ${live ? `<button class="btn" id="setadd">+ Tonight's setlist</button><button class="btn" id="bandadd">+ Band set list</button>` : ""}
    </div>
    <div class="player" id="player" hidden><input type="range" id="lseek" min="0" max="1" step="0.1" value="0" aria-label="Position in the song"><span class="faint" id="ltime"></span></div>
    ${note ? `<p class="faint note">${note}</p>` : ""}
    ${owner() && s.ours && !s.mine ? `<div class="card fixbox" id="fixbox" hidden></div>` : ""}
    <div class="card folds">
      <details class="fold" open><summary><h2>Song details</h2></summary>
        <div id="det"><div class="kv pairs">${[["Title", s.title], ["Artist", s.artist], ["Album", s.album], ["Year", s.year], ["Genre", s.genre], ["Charter", s.charter]]
          .map(([k, val]) => `<span class="faint">${k}</span><span>${esc(val || "–")}</span>`).join("")}</div></div>
        ${editable ? `<div class="row wrap det-tools"><button class="btn small" id="editdet">Edit details</button><button class="btn small" id="findcover">${s.has_cover ? "Change cover" : "Find cover art"}</button>
          <button class="btn small" id="upcover">Upload image</button><input type="file" id="coverfile" accept="image/*" hidden></div>
          <div id="covers"></div>` : ""}
        ${s.version ? versionHTML(s) : ""}</details>
      ${live || allClear ? "" : `<details class="fold"><summary><h2>Checks</h2> <span class="chip ${findings.some((f) => f.level === "red") ? "red" : "yellow"}">${findings.filter((f) => f.level !== "info").length} to check</span></summary>${findingsHTML}</details>`}
      ${live ? `<details class="fold" id="scorefold"><summary><h2>Scores</h2> <span class="faint" id="scoresum"></span></summary><div id="scorelist"><div class="empty"><span class="spinner"></span></div></div></details>` : ""}
      ${(!live || s.ours) && !s.downloaded ? rateHTML(s) : ""}
      ${owner() ? moreHTML(s, live, local, (live || !allClear ? "" : `<details class="fold"><summary><h2>Checks</h2> <span class="faint">All good</span></summary>${findingsHTML}</details>`)
        + (s.rechart ? rechartHTML(s.rechart) : "")) : ""}
    </div>`;
  $("#x", dr).onclick = closeDrawer;
  const aside = $("#toshelf", dr);
  if (aside) aside.onclick = async () => {
    if (!confirm("Move this song to the shelf?\n\nIt leaves the game, and the Deck at the next sync. Library → Shelf brings it back.")) return;
    try {
      const q = await post("/api/shelf/move", { folders: [s.folder], to: "shelf" });
      if (!q.moved) { toast(q.errors[0] || "Couldn't move it"); return; }
      toast("On the shelf"); closeDrawer(); if (view() === "live") renderLive();
    } catch (e) { toast(e.message); }
  };
  if (stems.length) wireListen(dr, s);
  if (canFix) wireChecks(dr, s, findings, () => refreshAfter(s.folder));
  $("#watch", dr).onclick = () => openHighway(s);
  if ($("#fixbox", dr)) fixBox($("#fixbox", dr), s);
  $("#heartbtn", dr).onclick = async (e) => {
    try {
      const b = e.currentTarget, r = await toggleHeart(s.folder);
      b.classList.toggle("hearted", r.on); b.title = r.on ? "Favourite" : "Add to favourites";
      toast(r.on ? "Added to favourites" : "Removed from favourites");
      if (view() === "live") renderLive();
    } catch (err) { toast(err.message); }
  };
  const setadd = $("#setadd", dr);
  if (setadd) setadd.onclick = async () => {
    try { await post("/api/setlist/add", { folder: s.folder }); toast("Added to tonight's setlist"); setadd.disabled = true; setadd.textContent = "On tonight's setlist"; }
    catch (err) { toast(err.message); }
  };
  const bandadd = $("#bandadd", dr);
  if (bandadd) bandadd.onclick = () => pickSetlist(s);
  const loadScores = async () => {
    const box = $("#scorelist", dr); if (!box) return;
    try { box.innerHTML = await songScoresHTML(s.folder); } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
    const n = $$(".scorerow", box).length, sum = $("#scoresum", dr);
    if (sum) sum.textContent = n ? plural(n, "score") : "None yet";
  };
  loadScores();
  const refreshAfter = (folder2) => { openReview(folder2, live); if (view() === "staging") renderStaging(); if (view() === "live") renderLive(); };
  const lrm = $("#liveremove", dr);
  if (lrm) lrm.onclick = async () => {
    const title = s.title || s.name;
    if (!confirm(`Remove “${title}” from Quickplay?

It goes to the Recycle Bin, so you can still get it back. The Deck drops it on the next sync.`)) return;
    try { await post("/api/live/remove", { folder: s.folder }); toast(`Removed ${title} from Quickplay`); closeDrawer(); render(); } catch (e) { toast(e.message); }
  };
  const unpub = $("#unpub", dr);
  if (unpub) unpub.onclick = async () => {
    if (!confirm("Move this song back to staging? It leaves your live library (and the Deck after the next sync).")) return;
    try { await post("/api/live/unpublish", { folder: s.folder }); toast("Moved back to staging"); closeDrawer(); renderLive(); } catch (e) { toast(e.message); }
  };
  if ((!live || s.ours) && !s.downloaded) wireRating(dr, s);
  if (owner()) wireRechart(dr, s);
  $$("[data-rmpart]", dr).forEach((b) => b.onclick = async () => {
    const k = b.dataset.rmpart;
    if (!confirm(`Remove ${k} from this chart?\n\nThe audio stays as it is. The old chart is backed up, and Rechart can make the part again.`)) return;
    try { await post("/api/song/remove_part", { folder: s.folder, part: k }); toast(`Removed ${k}`); refreshAfter(s.folder); }
    catch (e) { toast(e.message); }
  });
  const mine = $("#mine", dr);
  if (mine) mine.onchange = async () => {
    try { await post("/api/song/mine", { folder: s.folder, mine: mine.checked }); refreshAfter(s.folder); }
    catch (e) { mine.checked = !mine.checked; toast(e.message); }
  };
  if (owner()) wireOpenPC(dr, s);
  if (owner() && !live) wireStaging(dr, s, folder);
  if (!editable) return;
  $("#editdet", dr).onclick = () => {
    const f = (id, label, val, type = "text") => `<div><label class="field">${label}</label><input id="${id}" type="${type}" value="${esc(val || "")}"></div>`;
    $("#det", dr).innerHTML = `<div class="form2">
        ${f("d_name", "Title", s.title)}${f("d_artist", "Artist", s.artist)}${f("d_album", "Album", s.album)}
        ${f("d_year", "Year", s.year)}${f("d_genre", "Genre", s.genre)}${f("d_charter", "Charter", s.charter)}</div>
      <label class="item check" style="border:0;padding:10px 0 0"><input type="checkbox" id="d_rename" checked>
        <div class="grow">Tidy it like Tidy names<div class="faint">Fixes capitals, removes (…) and […] tags from the title, and renames the folder “Artist - Song Title”</div></div></label>
      <div class="row" style="margin-top:12px"><button class="btn primary" id="d_save">Save</button><button class="btn" id="d_cancel">Cancel</button></div>`;
    $(".det-tools", dr).remove(); $("#covers", dr).innerHTML = "";
    $("#d_cancel", dr).onclick = () => openReview(s.folder, live);
    $("#d_save", dr).onclick = async () => {
      const fields = {}; ["name", "artist", "album", "year", "genre", "charter"].forEach((k) => fields[k] = $("#d_" + k, dr).value);
      try { const r = await post("/api/song/details", { folder: s.folder, fields, rename: $("#d_rename", dr).checked }); toast("Saved to the song folder"); refreshAfter(r.folder); }
      catch (e) { toast(e.message); }
    };
  };
  $("#findcover", dr).onclick = async () => {
    const box = $("#covers", dr);
    box.innerHTML = `<div class="empty"><span class="spinner"></span></div>`;
    try {
      const r = await api("/api/cover/search?" + qs({ folder: s.folder }));
      box.innerHTML = r.covers.length ? `<div class="covergrid">${r.covers.map((c, i) => `<button class="coverpick" data-i="${i}" title="${esc(c.album)}">
          <img src="${esc(c.thumb)}" alt="" loading="lazy"><div class="ellipsis">${esc(c.album || "Unknown album")}</div>
          <div class="faint ellipsis">${esc(c.year)} · ${esc(c.source)}${c.best ? " · best match" : ""}</div></button>`).join("")}</div>`
        : `<p class="muted">No covers found. Check the artist and title in Song details, or upload an image.</p>`;
      $$(".coverpick", box).forEach((b) => b.onclick = async () => {
        b.disabled = true;
        try { await post("/api/cover/set", { folder: s.folder, url: r.covers[b.dataset.i].url }); toast("Cover saved"); refreshAfter(s.folder); }
        catch (e) { toast(e.message); b.disabled = false; }
      });
    } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; }
  };
  $("#upcover", dr).onclick = () => $("#coverfile", dr).click();
  $("#coverfile", dr).onchange = async (e) => {
    const file = e.target.files[0]; if (!file) return;
    const fd = new FormData(); fd.append("folder", s.folder); fd.append("file", file);
    try { await api("/api/cover/upload", { method: "POST", body: fd }); toast("Cover saved"); refreshAfter(s.folder); }
    catch (err) { toast(err.message); }
  };
}

function wireStaging(dr, s, folder) {
  $("#pub", dr).onclick = async () => {
    let r = await post("/api/staging/publish", { folder: s.folder });
    if (!r.ok && confirm(`${r.message}.\n\nPublish anyway?`)) r = await post("/api/staging/publish", { folder: s.folder, force: true });
    toast(r.message);
    if (r.ok) { closeDrawer(); if (view() === "staging") renderStaging(); }
  };
  const rev = $("#rev", dr);
  if (rev) rev.onclick = async () => { await post("/api/staging/status", { folder: s.folder, status: "reviewed" }); toast("Marked as reviewed"); openReview(folder); if (view() === "staging") renderStaging(); };
  $("#remove", dr).onclick = () => deleteFromStaging(s.folder, s.title || s.name);
}

const GAMES = [["yarg", "YARG"]];  // Clone Hero is hidden for now (the server can still open it)
const savedGame = () => { try { const g = localStorage.getItem("play_game"); return GAMES.some(([k]) => k === g) ? g : GAMES[0][0]; } catch (e) { return GAMES[0][0]; } };
const playHTML = () => `<div class="play"><button class="btn" id="play">${ICON.play} Play${GAMES.length === 1 ? ` in ${GAMES[0][1]}` : ""}</button>
  <select id="game" aria-label="Game to play in" ${GAMES.length === 1 ? "hidden" : ""}>${GAMES.map(([k, l]) => `<option value="${k}" ${savedGame() === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>`;

// parts a RockWizard chart has that can be taken out; the last of guitar/bass/drums stays
function removable(s) {
  const has = ["guitar", "bass", "drums", "vocals"].filter((k) => s.tiers[k] && s.tiers[k] !== "-1");
  const played = has.filter((k) => k !== "vocals").length;
  return s.ours ? has.filter((k) => k === "vocals" || played > 1) : [];
}

function moreHTML(s, live, local, extra) {
  const gone = removable(s).map((k) => `<button class="btn small" data-rmpart="${k}">Remove ${k}</button>`).join("");
  const items = [
    live && s.ours ? `<button class="btn small" id="unpub">Move back to staging</button>` : "",
    live && owner() ? `<button class="btn small" id="toshelf" title="Out of the game, kept for training">Move to the shelf</button>` : "",
    !live && s.status !== "reviewed" ? `<button class="btn small" id="rev">Mark reviewed</button>` : "",
    local ? `<button class="btn small" data-open-pc="moonscraper">Open in Moonscraper</button>` : "",
    local ? `<button class="btn small" data-open-pc="folder">${ICON.folder} Folder</button>` : "",
    live ? (s.ours || s.mine || s.downloaded ? `<button class="btn small danger" id="liveremove">Remove from Quickplay</button>` : "")
      : `<button class="btn small danger" id="remove">Delete</button>`,
  ].join("");
  const mine = (s.ours && !s.mine) || s.downloaded ? "" : `<label class="check"><input type="checkbox" id="mine" ${s.mine ? "checked" : ""}> I charted this myself</label>`;
  const parts = gone ? `<div class="rmparts"><div class="faint">Song doesn't have an instrument?</div><div class="row wrap">${gone}</div></div>` : "";
  return items || mine || extra || parts ? `<details class="fold"><summary><h2>More</h2></summary>${parts}${extra}${mine}<div class="row wrap" style="margin-top:12px">${items}</div></details>` : "";
}

function wireOpenPC(dr, s) {
  $$("[data-open-pc]", dr).forEach((b) => b.onclick = async () => {
    try { await post("/api/open", { what: b.dataset.openPc, folder: s.folder }); } catch (e) { toast(e.message); }
  });
  const play = $("#play", dr), game = $("#game", dr);
  if (!play) return;
  game.onchange = () => { try { localStorage.setItem("play_game", game.value); } catch (e) { /* not kept */ } };
  play.onclick = async () => {
    try { await post("/api/open", { what: game.value, folder: s.folder }); toast(`Opening ${game.selectedOptions[0].text}`); } catch (e) { toast(e.message); }
  };
}

// ---------- live library (Quickplay) ----------
let liveFilter = "all", liveQuery = "", liveShown = 120;
async function renderLive() {
  page("Quickplay", "Your live library: everything here syncs to the Deck.",
    `<div class="empty"><span class="spinner"></span></div>`);
  let r;
  try { [r] = await Promise.all([api("/api/live"), loadHearts()]); } catch (e) { $("#main").innerHTML += `<p class="chip red">${esc(e.message)}</p>`; return; }
  S.live = r;
  let shelving = false, info = new Map();  // info: folder -> plays, read when shelve mode starts
  const moved = new Map(), busy = new Set();
  const playsNote = (folder) => {
    const p = info.get(folder);
    if (!p) return "";
    const n = p.pc + p.deck + p.ch;
    return n ? `played ${n}×` : p.artist_plays ? `artist played ${p.artist_plays}×` : "never played";
  };
  if (!$("#main .empty")) return;  // drawn again meanwhile
  $("#main").querySelector(".empty").outerHTML = `
    <div class="row wrap" style="margin-bottom:14px;gap:10px">
      <input id="lq" type="search" class="grow" placeholder="Search ${r.songs.length} songs by title, artist or album" value="${esc(liveQuery)}" style="min-width:200px">
      <div class="tabs">${[["all", "All"], ["fav", "Favourites"], ["ours", "RockWizard"], ["rate", "To rate"], ["mine", "My charts"], ["human", "Human charts"], ["nocover", "No cover"]].map(([k, l]) =>
        `<button class="${liveFilter === k ? "on" : ""}" data-lf="${k}">${l}</button>`).join("")}</div>
      ${sortSelect("live")}
      ${owner() ? `<button class="btn small" id="lsuggest">Suggested to shelve</button><button class="btn small" id="lshelf">Shelve mode</button>` : ""}
    </div>
    <div class="shbanner" id="lshbar" hidden>Tap a song to move it to the shelf. Tap it again to bring it back.</div>
    <div id="livegrid"></div>`;
  const draw = () => {
    const q = liveQuery.toLowerCase().trim();
    const songs = sortSongs(r.songs, sortKey("live")).filter((s) => (liveFilter === "all" || (liveFilter === "fav" ? S.hearts.mine.has(s.key) : liveFilter === "ours" ? s.ours : liveFilter === "rate" ? s.ours && !Object.keys(s.ratings || {}).length
        : liveFilter === "mine" ? s.mine : liveFilter === "human" ? !s.ours : !s.has_cover))
      && (!q || `${s.title} ${s.artist} ${s.album} ${s.name}`.toLowerCase().includes(q)));
    $("#livegrid").innerHTML = songs.length ? `<div class="faint" style="margin-bottom:10px">${songs.length} song${songs.length === 1 ? "" : "s"}</div>
      <div class="songs">${songs.slice(0, liveShown).map((s) => `<div class="song${moved.has(s.folder) ? " gone" : ""}" data-live="${esc(s.folder)}">${shelving ? "" : heartHTML(s)}${coverHTML(s)}
        <div class="meta"><div class="t ellipsis">${esc(s.title || s.name)}</div>
          <div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div>
          ${s.ours || s.mine || s.added_by ? `<div class="row wrap" style="margin-top:8px;gap:6px">${s.ours ? `<span class="chip accent">RockWizard</span>` : s.mine ? MY_CHIP : ""}${byChip(s)}</div>` : ""}
          ${shelving ? `<div class="row spread shtap"><span class="faint">${playsNote(s.folder)}</span><span class="chip ${moved.has(s.folder) ? "yellow" : "accent"}">${moved.has(s.folder) ? "Undo" : "Shelve"}</span></div>` : ""}</div></div>`).join("")}</div>
      ${songs.length > liveShown ? `<div style="text-align:center;margin:18px 0"><button class="btn" id="more">Show more (${songs.length - liveShown} left)</button></div>` : ""}`
      : `<div class="card empty">${liveFilter === "fav" && !q ? "No favourites yet. Tap the heart on a song." : "No songs match."}</div>`;
    $$("[data-live]").forEach((c) => c.onclick = async () => {
      const folder = c.dataset.live;
      if (!shelving) return openReview(folder, true);
      if (busy.has(folder)) return;
      busy.add(folder);
      const gone = moved.get(folder), to = await shelfMove(gone || folder, gone ? "live" : "shelf");
      busy.delete(folder);
      if (!to) return;
      gone ? moved.delete(folder) : moved.set(folder, to);
      c.classList.toggle("gone", !gone);  // only this card changes, so nothing jumps under your finger
      const chip = $(".shtap .chip", c);
      if (chip) { chip.textContent = gone ? "Shelve" : "Undo"; chip.className = `chip ${gone ? "accent" : "yellow"}`; }
    });
    $$("[data-heart]", $("#livegrid")).forEach((b) => b.onclick = async (e) => {
      e.stopPropagation();
      try { await toggleHeart(b.dataset.heart); } catch (err) { toast(err.message); }
      draw();
    });
    const m = $("#more"); if (m) m.onclick = () => { liveShown += 120; draw(); };
  };
  let t;
  $("#lq").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { liveQuery = e.target.value; liveShown = 120; draw(); }, 150); };
  $$("[data-lf]").forEach((b) => b.onclick = () => { liveFilter = b.dataset.lf; liveShown = 120; $$("[data-lf]").forEach((x) => x.classList.toggle("on", x === b)); draw(); });
  wireSort("live", () => { liveShown = 120; draw(); });
  if ($("#lsuggest")) $("#lsuggest").onclick = () => { libTab = "shelf"; shelfView = "suggest"; location.hash = "library"; };
  const shelve = $("#lshelf");
  if (shelve) shelve.onclick = async () => {
    if (shelving) return renderLive();  // done: read the library again without what was shelved
    shelving = true;
    shelve.textContent = "Done shelving"; shelve.classList.add("primary");
    $("#lshbar").hidden = false;
    draw();
    try { info = new Map((await api("/api/shelf")).songs.map((s) => [s.folder, s])); if (shelving && view() === "live") draw(); }
    catch (e) { /* no play counts, shelving still works */ }
  };
  draw();
}

// ---------- library ----------
let libTab = "update";
function folderField(id, value) {
  return `<div class="row"><input id="${id}" value="${esc(value)}" class="grow">
    ${desk() ? `<button class="btn" data-browse="${id}">${ICON.folder}</button>` : ""}
    <button class="btn primary" data-load="${id}">Load</button></div>`;
}
function wireFolder(load) {
  $$("[data-browse]").forEach((b) => b.onclick = async () => {
    const d = await desk().pick_folder(); if (d) { $("#" + b.dataset.browse).value = d; load(); }
  });
  $$("[data-load]").forEach((b) => b.onclick = load);
}

function renderLibrary() {
  page("Tidy", "Keep your songs tidy and up to date.", `
    <div class="tabs subtabs" style="margin-bottom:14px;flex-wrap:wrap">${[["update", "Update charts"], ["tidy", "Tidy names"], ["dupes", "Duplicates"], ["shelf", "Shelf"], ["fixes", "Song fixes"]].map(([k, l]) =>
      `<button class="${libTab === k ? "on" : ""}" data-lib="${k}">${l}</button>`).join("")}</div>
    <div id="lib"></div>`);
  $$("[data-lib]").forEach((b) => b.onclick = () => { libTab = b.dataset.lib; renderLibrary(); });
  ({ update: libUpdate, tidy: libTidy, dupes: libDupes, shelf: libShelf, fixes: libFixes })[libTab]();
}

// ---------- song fixes: say what's off with a chart, and Claude fixes it (chc/songfixes.py, chc/fixbot.py) ----------
// The box and its answers are on the song's own page (fixBox) and in the chart view; Tidy > Song fixes lists them all.
const FIX_STATE = { waiting: ["yellow", "Waiting"], working: ["accent", "Working on it"], undone: ["", "Undone"], fixed: ["green", "Fixed"], cant: ["red", "Not changed"], closed: ["", "Closed"] };
const fixBusy = (r) => r.state === "waiting" || r.state === "working";
const fixNote = (r, auto) => r.state === "working" ? "Claude is measuring the recording and fixing the chart. This can take a few minutes."
  : r.state !== "waiting" ? "" : r.error ? `Couldn't start: ${r.error}. It tries again later.` : !auto.on ? "Turn on Claude under Songs, Tidy, Song fixes to have this worked on."
  : !auto.signed_in ? "Waiting for Claude Code to be signed in on the PC." : auto.resting ? "That's the most for one day. It carries on tomorrow." : "Up next. It waits while a game is on.";
function fixCardHTML(r, auto, named) {
  const [cc, ct] = FIX_STATE[r.state] || ["", r.state], whole = r.from < 1 && r.to - r.from > 60, note = fixNote(r, auto);
  const about = `${esc(r.part)}${whole ? "" : ` · ${mmss(r.from) || "0:00"}–${mmss(r.to)}`} · ${since(r.at)}`;
  return `<div class="fixreq"><div class="row spread" style="gap:10px"><div class="grow" style="min-width:0">${named ? `<b class="ellipsis" style="display:block">${esc(r.title || "A song")}</b>` : ""}
      <div class="faint">${named && r.artist ? `${esc(r.artist)} · ` : ""}${about}</div></div><span class="chip ${cc}">${r.state === "working" ? `<span class="spinner"></span> ` : ""}${ct}</span></div>
    <p class="said">${esc(r.text)}</p>${r.more ? `<p class="said">${esc(r.more)}</p>` : ""}
    ${r.reply && !fixBusy(r) ? `<div class="answer">${esc(r.reply)}${r.change && r.state === "fixed" ? `<div class="faint">${esc(r.change)}</div>` : ""}</div>` : ""}
    ${note ? `<div class="faint">${esc(note)}</div>` : ""}
    <div class="row wrap" style="gap:8px">${!r.here ? `<span class="faint">This song has moved or gone.</span>`
      : `${named || r.state === "fixed" ? `<button class="btn small" data-fxopen="${r.id}">${r.state === "fixed" ? "See it" : "Open the chart"}</button>` : ""}${(r.state === "fixed" || r.state === "cant") && r.backup ? `<button class="btn small" data-fxundo="${r.id}">${r.state === "fixed" ? "Undo" : "Undo the earlier fix"}</button>` : ""}`}
      ${fixBusy(r) ? `<button class="btn small" data-fxset="${r.id}">Never mind</button>` : r.here ? `<button class="btn small" data-fxagain="${r.id}">${r.state === "fixed" ? "Still not right" : "Ask again"}</button>` : ""}
      ${r.state === "fixed" && r.here ? (r.good ? `<span class="faint">Sounds right. RockWizard learns from it.</span>` : `<button class="btn small" data-fxgood="${r.id}" title="RockWizard learns more from fixes you've confirmed">Sounds right</button>`) : ""}</div></div>`;
}
function wireFixCards(root, list, redraw, again) {
  const by = (id) => list.find((r) => r.id === id);
  const act = (b, f) => async () => { b.disabled = true; try { await f(); } catch (e) { toast(e.message); } redraw(); };
  $$("[data-fxopen]", root).forEach((b) => b.onclick = () => { const r = by(b.dataset.fxopen); openHighway({ folder: r.folder, title: r.title, artist: r.artist }, { part: r.part, from: r.from, to: r.to }); });
  $$("[data-fxundo]", root).forEach((b) => b.onclick = act(b, async () => { await post(`/api/songfixes/${b.dataset.fxundo}/undo`, {}); toast("The old chart is back"); }));
  $$("[data-fxset]", root).forEach((b) => b.onclick = act(b, () => post("/api/songfixes/" + b.dataset.fxset, { state: "closed" })));
  $$("[data-fxgood]", root).forEach((b) => b.onclick = act(b, async () => { await post("/api/songfixes/" + b.dataset.fxgood, { good: true }); toast("Thanks. The next models learn from it"); }));
  $$("[data-fxagain]", root).forEach((b) => b.onclick = () => again(by(b.dataset.fxagain)));
}
// after something is sent: look in on it until it's answered, tell whoever is showing it, and say so anywhere in the app
const fixWatching = new Set(), fixSeen = new Set();  // request ids; functions called with the new list
let fixTicking = false;
async function fixWatch(id) {
  if (id) fixWatching.add(id);
  if (fixTicking) return;
  fixTicking = true;
  while (fixWatching.size) {
    await new Promise((r) => setTimeout(r, 3000));
    let got;
    try { got = await api("/api/songfixes"); } catch (e) { continue; }  // server busy or restarting
    for (const w of [...fixWatching]) {
      const r = got.requests.find((x) => x.id === w);
      if (r && fixBusy(r)) continue;
      fixWatching.delete(w);
      if (r && (r.state === "fixed" || r.state === "cant")) toast(`${r.title}, ${r.part}: ${r.state === "fixed" ? "fixed" : "left as it was. The song's page says why"}`);
    }
    for (const f of [...fixSeen]) f(got);
  }
  fixTicking = false;
}
const FIX_WORDS = [["drums", /drum|snare|kick|cymbal|hi-?hat|\btoms?\b|shaker|tamb|crash|\bride\b|\bpads?\b/i], ["bass", /\bbass(?!\s*(?:drum|pedal))/i], ["guitar", /guitar|riff|solo|strum|hopo|hammer|chord/i]];
// the box on a song's page: what's off, for which part, and what became of it
async function fixBox(box, s) {
  let got;
  try { got = await api("/api/songfixes?" + qs({ folder: s.folder })); } catch (e) { return; }
  if (!box.isConnected || (!got.auto.installed && !got.requests.length)) return;  // no Claude Code on this PC: nothing to offer
  const parts = ["guitar", "bass", "drums"].filter((k) => s.tiers[k] !== "-1");
  let part = parts.length === 1 ? parts[0] : "", chosen = false, again = null, all = false;
  box.hidden = false;
  box.innerHTML = `<h2>Something off?</h2>
    <textarea id="fxtext" rows="2" maxlength="600" aria-label="What's off with this chart"></textarea>
    <div class="row wrap" style="gap:6px"><span class="row wrap" id="fxparts" style="gap:6px">${parts.map((k) => `<button class="chipbtn" data-fxpart="${k}">${k[0].toUpperCase() + k.slice(1)}</button>`).join("")}</span><span class="grow"></span>
      <button class="btn small" id="fxcancel" hidden>Cancel</button><button class="btn small primary" id="fxsend">Fix it</button></div>
    <div id="fxlist"></div>`;
  const tx = $("#fxtext", box), pick = () => $$("[data-fxpart]", box).forEach((b) => { b.classList.toggle("on", b.dataset.fxpart === part); b.disabled = !!again; });
  const mode = (r) => {
    again = r; $("#fxcancel", box).hidden = !r; if (r) part = r.part;
    tx.placeholder = r ? "What's still off?" : "Say it like you'd tell a friend: the shaker is on red with the snare, or the solo at 2:10 has too many notes";
    pick(); if (r) { tx.value = ""; tx.focus(); }
  };
  const draw = () => {
    const l = $("#fxlist", box), shown = all ? got.requests : got.requests.filter((r) => fixBusy(r)).concat(got.requests.filter((r) => !fixBusy(r) && r.state !== "closed")).slice(0, 2);
    l.innerHTML = shown.map((r) => fixCardHTML(r, got.auto, false)).join("") + (got.requests.length > shown.length ? `<button class="btn small" id="fxall">Earlier ones (${got.requests.length - shown.length})</button>` : "");
    wireFixCards(l, got.requests, load, mode);
    if ($("#fxall", l)) $("#fxall", l).onclick = () => { all = true; draw(); };
  };
  const load = async () => {
    try { got = await api("/api/songfixes?" + qs({ folder: s.folder })); } catch (e) { return; }
    if (box.isConnected) { draw(); got.requests.filter(fixBusy).forEach((r) => fixWatch(r.id)); }
  };
  const seen = () => { if (box.isConnected) load(); else fixSeen.delete(seen); };
  fixSeen.add(seen);
  tx.oninput = () => { if (chosen || again) return; const w = FIX_WORDS.find(([k, re]) => parts.includes(k) && re.test(tx.value)); part = w ? w[0] : parts.length === 1 ? parts[0] : ""; pick(); };
  $$("[data-fxpart]", box).forEach((b) => b.onclick = () => { part = b.dataset.fxpart; chosen = true; pick(); });
  $("#fxcancel", box).onclick = () => mode(null);
  $("#fxsend", box).onclick = async (e) => {
    const text = tx.value.trim(), b = e.currentTarget;
    if (!text) { toast(again ? "Say what's still off first" : "Say what's off first"); tx.focus(); return; }
    if (!part) { toast("Pick guitar, bass or drums"); return; }
    b.disabled = true;
    try {
      const id = again ? (await post("/api/songfixes/" + again.id, { state: "waiting", more: text })).id : (await post("/api/songfixes", { folder: s.folder, part, text })).id;
      tx.value = ""; chosen = false; if (parts.length > 1) part = ""; mode(null); await load(); fixWatch(id);
    } catch (err) { toast(err.message); }
    b.disabled = false;
  };
  mode(null); draw(); got.requests.filter(fixBusy).forEach((r) => fixWatch(r.id));
}
async function libFixes() {
  if (!$("#lib [data-fxauto]")) $("#lib").innerHTML = `<div class="card empty"><span class="spinner"></span></div>`;
  let list, auto;
  try { ({ requests: list, auto } = await api("/api/songfixes")); } catch (e) { $("#lib").innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
  if (view() !== "library" || libTab !== "fixes") return;
  $("#lib").innerHTML = `<p class="muted" style="margin-top:0">Every fix you've asked for. To ask for one, open a song and use "Something off?".</p>
    <div class="card" style="margin-bottom:14px"><label class="item check" style="padding:0"><input type="checkbox" data-fxauto ${auto.on ? "checked" : ""}${auto.installed ? "" : " disabled"}>
      <span class="grow">Let Claude fix these on its own<span class="faint" style="display:block">${!auto.installed ? "Needs Claude Code installed on this PC."
        : !auto.signed_in ? "Claude Code isn't signed in on this PC yet, so requests are waiting."
        : auto.resting ? "That's the most for one day. It carries on tomorrow."
        : "Starts by itself on this PC, not during a game, and uses your Claude plan. The old chart is always backed up."}</span></span></label></div>
    ${list.length ? `<div class="stack">${list.map((r) => `<div class="card">${fixCardHTML(r, auto, true)}</div>`).join("")}</div>` : `<div class="card empty">Nothing here yet.</div>`}`;
  const again = async (r) => {
    const more = (prompt("What's still off?", "") || "").trim();
    if (!more) return;
    try { await post("/api/songfixes/" + r.id, { state: "waiting", more }); fixWatch(r.id); } catch (e) { toast(e.message); }
    libFixes();
  };
  wireFixCards($("#lib"), list, libFixes, again);
  $("#lib [data-fxauto]").onchange = async (e) => { try { await post("/api/songfixes/auto", { on: e.target.checked }); } catch (err) { toast(err.message); } libFixes(); };
  if (!fixSeen.has(fixListSeen)) fixSeen.add(fixListSeen);
  list.filter(fixBusy).forEach((r) => fixWatch(r.id));
}
const fixListSeen = () => { if (view() === "library" && libTab === "fixes" && !hw) libFixes(); };

// ---------- the shelf: songs kept for training but out of the game ----------
// one song, at once (the callers offer Undo): its new folder, or null when it couldn't move
async function shelfMove(folder, to) {
  try {
    const q = await post("/api/shelf/move", { folders: [folder], to });
    if (q.moved) return q.moves[folder];
    toast(q.errors[0] || "Couldn't move it");
  } catch (e) { toast(e.message); }
  return null;
}
let shelfView = "suggest", shelfShow = "all", shelfArtist = 2, shelfQuery = "";
async function libShelf() {
  $("#lib").innerHTML = `<div class="card empty"><span class="spinner"></span></div>`;
  let r;
  try { r = await api("/api/shelf"); } catch (e) { $("#lib").innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
  if (view() !== "library" || libTab !== "shelf") return;
  const picked = new Set();
  const moved = new Map();  // rows moved one at a time: folder shown here -> where it went
  const kept = new Set();   // rows just told to stay, so they stay put with an Undo
  $("#lib").innerHTML = `<div class="card">
    <p class="muted" style="margin-top:0">Songs you keep for training the models but don't want in the game. Shelving moves the folder out of the game, and the Deck drops it at the next sync. Bring it back any time; nothing is deleted.</p>
    <div class="tabs" style="margin-bottom:10px;flex-wrap:wrap">${[["suggest", "Suggested"], ["live", "In the game"], ["shelf", "On the shelf"]].map(([k, l]) =>
      `<button data-sv="${k}">${l} <span class="faint" data-n="${k}"></span></button>`).join("")}</div>
    <div class="row wrap" style="gap:10px;margin-bottom:10px">
      <input id="shq" type="search" class="grow" placeholder="Search by artist or title" value="${esc(shelfQuery)}" style="min-width:180px">
      <div class="shfilters">
        <select id="shart" aria-label="Which artists to keep">${[1, 2, 3, 5, 10].map((n) => `<option value="${n}" ${shelfArtist === n ? "selected" : ""}>Keep artists played ${n}+ times</option>`).join("")}</select>
        <select id="shshow" aria-label="Which songs to show">${[["all", "All, most played first"], ["unplayed", "Never played"]].map(([k, l]) => `<option value="${k}" ${shelfShow === k ? "selected" : ""}>${l}</option>`).join("")}</select>
      </div>
      <button class="btn small" id="shall">Tick everything shown</button><button class="btn small" id="shnone">Untick all</button>
    </div>
    <p class="faint" id="shwhy" style="margin:0 0 6px"></p>
    ${r.score_files ? "" : `<p class="chip yellow">No YARG score files found, so songs played there look unplayed</p>`}
    <div id="shlist"></div>
    <div class="shelfbar"><button class="btn primary" id="shgo"></button></div></div>`;
  const all = () => (shelfView === "shelf" ? r.shelved : r.songs);
  const plays = (s) => s.pc + s.deck + s.ch;
  const playsText = (s) => [s.pc && `PC ${s.pc}`, s.deck && `Deck ${s.deck}`, s.ch && `Clone Hero ${s.ch}`].filter(Boolean).join(" · ");
  // ticking a whole artist or everything leaves these alone (bringing back takes them all)
  const wanted = (s) => shelfView !== "shelf" && (s.played || s.fav || s.listed || s.requested || s.new || s.kept);
  const suggested = (s) => !s.played && !s.fav && !s.listed && !s.requested && !s.new && !s.kept && s.artist_plays < shelfArtist;
  const listed = (s) => (shelfView === "suggest" ? suggested(s) || kept.has(s.folder) : shelfView === "shelf" || shelfShow === "all" || !s.played);
  const shown = () => {
    const q = shelfQuery.toLowerCase().trim();
    return all().filter((s) => listed(s) && (!q || `${s.artist} ${s.title} ${s.name}`.toLowerCase().includes(q)));
  };
  const free = (s) => !moved.has(s.folder) && !kept.has(s.folder);  // still here to act on
  const count = () => {
    const n = picked.size, b = $("#shgo"), back = shelfView === "shelf";
    b.disabled = !n;
    b.textContent = n ? (back ? `Bring back ${plural(n, "song")}` : `Move ${plural(n, "song")} to the shelf`) : `Tick songs to ${back ? "bring back" : "shelve"}`;
    $('[data-n="suggest"]').textContent = r.songs.filter((s) => suggested(s) && !moved.has(s.folder)).length;
    $('[data-n="live"]').textContent = r.songs.length;
    $('[data-n="shelf"]').textContent = r.shelved.length;
  };
  const rowHTML = (s) => {
    const gone = moved.has(s.folder), stay = kept.has(s.folder);
    const buttons = stay ? `<span class="chip accent">kept</span><button class="btn small shone" data-unkeep="${esc(s.folder)}">Undo</button>`
      : `${shelfView === "suggest" && !gone ? `<button class="btn small" data-keep="${esc(s.folder)}">Keep</button>` : ""}<button class="btn small shone" data-one="${esc(s.folder)}">${gone ? "Undo" : shelfView === "shelf" ? "Bring back" : "Shelve"}</button>`;
    return `<label class="check shsong${gone ? " gone" : ""}"><input type="checkbox" data-song="${esc(s.folder)}" ${picked.has(s.folder) ? "checked" : ""} ${gone || stay ? "disabled" : ""}>
      <span class="shname ellipsis">${esc(s.title || s.name)}</span>
      ${plays(s) ? `<span class="faint shplays">${playsText(s)}</span>` : ""}${s.fav ? `<span class="chip accent">favourite</span>` : ""}${s.listed ? `<span class="chip accent">set list</span>` : ""}${s.requested ? `<span class="chip">from ${esc(s.requested)}</span>` : ""}${s.new ? `<span class="chip">new</span>` : ""}${s.chart === "ours" ? `<span class="chip">RockWizard</span>` : ""}${s.kept && !stay && shelfView === "live" ? `<button class="chip accent" data-unkeep="${esc(s.folder)}" title="Let it be suggested again">kept &#10005;</button>` : ""}
      <span class="shacts">${buttons}</span></label>`;
  };
  const draw = () => {
    $$("[data-sv]").forEach((b) => b.classList.toggle("on", b.dataset.sv === shelfView));
    $("#shart").hidden = shelfView !== "suggest";
    $("#shshow").hidden = shelfView !== "live";
    const songs = shown();
    $("#shwhy").textContent = shelfView === "suggest"
      ? `Never played, by an artist you've played fewer than ${shelfArtist} times, and not a favourite, on a set list, asked for by a friend or added in the last ${r.new_days} days. Keep stops suggesting a song.` : "";
    const groups = new Map();
    songs.forEach((s) => { const k = s.artist || "Unknown artist"; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(s); });
    // suggestions: the artists taking up the most room first; in the game: the most played first
    const rank = (list) => (shelfView === "suggest" ? list.length : shelfView === "live" && shelfShow === "all" ? list[0].artist_plays : 0);
    $("#shlist").innerHTML = groups.size ? [...groups].sort((a, b) => rank(b[1]) - rank(a[1]) || a[0].localeCompare(b[0])).map(([artist, list]) => `
      <div class="shgroup"><div class="row wrap shhead"><label class="check shartist"><input type="checkbox" data-artist="${esc(artist)}"> <b>${esc(artist)}</b>
        <span class="faint">${plural(list.length, "song")}${list[0].artist_plays ? ` · artist played ${list[0].artist_plays}×` : ""}</span></label>
        ${shelfView === "suggest" && list.length > 1 ? `<span class="shacts"><button class="btn small" data-keepall="${esc(artist)}">Keep all</button><button class="btn small" data-shelveall="${esc(artist)}">Shelve all</button></span>` : ""}</div>
      ${list.sort((a, b) => (shelfView === "live" && shelfShow === "all" ? plays(b) - plays(a) : 0) || a.title.localeCompare(b.title)).map(rowHTML).join("")}</div>`).join("")
      : `<div class="empty">${shelfView === "shelf" && !r.shelved.length ? "Nothing is on the shelf yet." : shelfView === "suggest" && !shelfQuery ? "Nothing to suggest." : "No songs match."}</div>`;
    wire(groups);
    count();
  };
  // Shelve, Keep and their undos change one row where it is, so the list doesn't jump
  const redraw = () => { const y = window.scrollY; draw(); window.scrollTo(0, y); };
  const move = async (list) => {  // shelve (or bring back, on the shelf list) without asking: each row gets an Undo
    const to = shelfView === "shelf" ? "live" : "shelf";
    try {
      const q = await post("/api/shelf/move", { folders: list.map((s) => s.folder), to });
      Object.entries(q.moves).forEach(([from, now]) => { moved.set(from, now); picked.delete(from); });
      if (q.errors.length) toast(q.errors[0]);
    } catch (e) { toast(e.message); }
    redraw();
  };
  const keep = async (list, on) => {
    try {
      await post("/api/shelf/keep", { keys: list.map((s) => s.key), keep: on });
      list.forEach((s) => { s.kept = on; picked.delete(s.folder); on ? kept.add(s.folder) : kept.delete(s.folder); });
    } catch (e) { toast(e.message); }
    redraw();
  };
  const wire = (groups) => {
    const by = (folder) => all().find((s) => s.folder === folder);
    const on = (attr, act) => $$(`[data-${attr}]`, $("#shlist")).forEach((b) => b.onclick = async (e) => {
      e.preventDefault(); b.disabled = true; await act(b.dataset[attr]);
    });
    $$("[data-song]").forEach((c) => c.onchange = () => { c.checked ? picked.add(c.dataset.song) : picked.delete(c.dataset.song); count(); });
    on("one", async (folder) => {
      const now = moved.get(folder);
      if (!now) return move([by(folder)]);
      if (await shelfMove(now, shelfView === "shelf" ? "shelf" : "live")) moved.delete(folder);
      redraw();
    });
    on("keep", (folder) => keep([by(folder)], true));
    on("unkeep", (folder) => keep([by(folder)], false));
    on("keepall", (artist) => keep(groups.get(artist).filter(free), true));
    on("shelveall", (artist) => move(groups.get(artist).filter(free)));
    $$("[data-artist]").forEach((c) => c.onchange = () => {
      const mine = groups.get(c.dataset.artist).filter((s) => free(s) && (!c.checked || !wanted(s)));
      mine.forEach((s) => (c.checked ? picked.add(s.folder) : picked.delete(s.folder)));
      $$("[data-song]", c.closest(".shgroup")).forEach((x) => x.checked = picked.has(x.dataset.song));
      count();
    });
  };
  $$("[data-sv]").forEach((b) => b.onclick = () => { shelfView = b.dataset.sv; picked.clear(); moved.size || kept.size ? libShelf() : draw(); });
  let t;
  $("#shq").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { shelfQuery = e.target.value; draw(); }, 200); };
  $("#shshow").onchange = (e) => { shelfShow = e.target.value; picked.clear(); draw(); };
  $("#shart").onchange = (e) => { shelfArtist = Number(e.target.value); picked.clear(); draw(); };
  $("#shall").onclick = () => { shown().filter((s) => !wanted(s) && free(s)).forEach((s) => picked.add(s.folder)); draw(); };
  $("#shnone").onclick = () => { picked.clear(); draw(); };
  $("#shgo").onclick = async () => {
    const to = shelfView === "shelf" ? "live" : "shelf", n = picked.size;
    if (!confirm(to === "shelf" ? `Move ${plural(n, "song")} to the shelf?\n\nThey leave the game, and the Deck at the next sync. You can bring them back.`
      : `Bring ${plural(n, "song")} back into the game?`)) return;
    $("#shgo").disabled = true;
    try {
      const q = await post("/api/shelf/move", { folders: [...picked], to });
      toast(`${to === "shelf" ? "Shelved" : "Brought back"} ${plural(q.moved, "song")}`);
      if (q.errors.length) alert(q.errors.slice(0, 12).join("\n"));
      libShelf();
    } catch (e) { toast(e.message); count(); }
  };
  draw();
}

// ---------- what charted a song (song.ini chc_models / chc_engine, chc.version) ----------
const BEHIND = { guitar: "new guitar model", bass: "new bass model", drums: "new drum model", beats: "new beat model", charting: "newer charting" };
const STEM_NAME = { sw: "BS-RoFormer guitar stem", s6: "Demucs 6-stem guitar", ft: "Demucs “everything else” stem" };
const BASS_STEM_NAME = { sw: "BS-RoFormer bass stem", ft: "Demucs bass stem" };
const behindChips = (v) => (v.upgrades && v.upgrades.length ? v.upgrades : v.outdated.map((k) => BEHIND[k] || k))
  .map((t) => `<span class="chip yellow">${esc(t)}</span>`).join(" ");

function versionHTML(s) {
  const v = s.version, m = v.models;
  const rows = [["Guitar", m.guitar && (m.guitar + (v.stems ? ` · ${STEM_NAME[v.stems] || v.stems}` : ""))], ["Bass", m.bass && (m.bass + (v.bass_stems ? ` · ${BASS_STEM_NAME[v.bass_stems] || v.bass_stems}` : ""))], ["Drums", m.drums],
    ["Beats", m.beats], ["Vocals", v.vocals], ["Charting", `version ${v.engine}${v.engine_note ? ` · ${v.engine_note}` : ""}`], ["Charted", v.charted]]
    .filter(([, val]) => val);
  return `<details class="charted"><summary>${v.charted ? `Charted ${esc(v.charted)}` : "How it was charted"} · ${v.outdated.length ? `<span class="chip yellow">behind</span>` : "up to date"}</summary>
    <div class="kv">${rows.map(([k, val]) => `<span class="faint">${k}</span><span>${esc(val)}</span>`).join("")}</div>
    ${v.outdated.length ? `<p class="faint" style="margin-bottom:0">The app today has: ${behindChips(v)}${s.edited ? `<br>This chart was changed by hand, so updating it would lose those changes.` : `<br>Library → Update charts remakes it (the old chart is backed up).`}</p>` : ""}</details>`;
}

function libUpdate() {
  $("#lib").innerHTML = `<div class="card"><p class="muted" style="margin-top:0">Remake charts with the newest models and charting, from the audio already in each song folder. The old chart is backed up first. Songs behind today's app are picked for you; charts changed by hand are left out unless you tick them, and charts you marked as your own are never remade. Each takes a few minutes on the graphics card.</p>
    ${folderField("uf", S.settings.live_dir || S.settings.songs_dir || "")}<div id="ulist" style="margin-top:12px"></div></div>`;
  const load = async () => {
    const box = $("#ulist"); box.innerHTML = `<span class="spinner"></span>`;
    try {
      const r = await api("/api/library/ours?" + qs({ folder: $("#uf").value }));
      const behind = r.songs.filter((s) => s.version.outdated.length);
      const pick = (s) => s.version.outdated.length && !s.edited && !s.mine;
      r.songs.sort((a, b) => b.version.outdated.length - a.version.outdated.length || a.name.localeCompare(b.name));
      box.innerHTML = r.songs.length ? `
        <div class="row wrap" style="margin-bottom:10px;gap:10px"><b>${behind.length} of ${r.songs.length} behind today's app</b><span class="grow"></span>
          <button class="btn small" id="ubehind">Pick the ones behind</button><button class="btn small" id="unone">Pick none</button></div>
        <div class="list">${r.songs.map((s) => `
        <label class="item check"><input type="checkbox" class="us" value="${esc(s.folder)}" ${pick(s) ? "checked" : ""} ${s.mine ? "disabled" : ""} data-behind="${pick(s) ? 1 : 0}">
          <div class="grow" style="min-width:0"><div class="ellipsis">${esc(s.name)}</div>
            <div class="row wrap" style="gap:6px;margin-top:4px">${s.version.outdated.length ? behindChips(s.version) : `<span class="faint">Up to date</span>`}
              ${s.edited ? `<span class="chip red">changed by hand</span>` : ""}${s.mine ? `<span class="chip">your own chart</span>` : ""}</div></div>
          <span class="faint">${s.version.charted || new Date(s.modified * 1000).toLocaleDateString()}</span></label>`).join("")}</div>
        <button class="btn primary" id="urun" style="margin-top:12px">Update selected</button>` : `<div class="empty">No RockWizard songs in that folder.</div>`;
      const count = () => { const n = $$(".us:checked").length; const b = $("#urun"); if (b) { b.disabled = !n; b.textContent = n ? `Update ${n} song${n > 1 ? "s" : ""}` : "Update selected"; } };
      $$(".us").forEach((c) => c.onchange = count); count();
      const all = (on) => $$(".us:not(:disabled)").forEach((c) => c.checked = on && c.dataset.behind === "1");
      if ($("#ubehind")) { $("#ubehind").onclick = () => { all(true); count(); }; $("#unone").onclick = () => { all(false); count(); }; }
      const run = $("#urun"); if (run) run.onclick = async () => {
        const folders = $$(".us:checked").map((c) => c.value);
        const edited = r.songs.filter((s) => s.edited && folders.includes(s.folder)).length;
        if (edited && !confirm(`${edited} of these were changed by hand. Updating them replaces those changes (the old chart is backed up). Go ahead?`)) return;
        const q = await post("/api/jobs/update", { folders }); toast(`${q.length} chart${q.length === 1 ? "" : "s"} queued`); location.hash = "queue";
      };
    } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; }
  };
  wireFolder(load); load();
}

function libTidy() {
  const o = S.tidyOpts || (S.tidyOpts = { ini: true, parens: true, brackets: true, caps: true });
  $("#lib").innerHTML = `<div class="card"><p class="muted" style="margin-top:0">Give every song the same “Artist - Song Title” name. Nothing changes until you press Tidy selected, and it can be undone (song.ini too).</p>
    ${folderField("tf", S.settings.tidy_dir || S.settings.live_dir || S.settings.songs_dir || "")}
    <div class="row wrap" style="margin-top:12px;gap:18px">
      <label class="check"><input type="checkbox" id="oini" ${o.ini ? "checked" : ""}> Artist - Song Title (from song.ini)</label>
      <label class="check"><input type="checkbox" id="opar" ${o.parens ? "checked" : ""}> Remove (parentheses)</label>
      <label class="check"><input type="checkbox" id="obra" ${o.brackets ? "checked" : ""}> Remove [brackets]</label>
      <label class="check"><input type="checkbox" id="ocap" ${o.caps ? "checked" : ""}> Fix capitals and band spellings</label></div>
    <div id="tlist" style="margin-top:12px"></div></div>`;
  const opts = () => ({ ini: $("#oini").checked, parens: $("#opar").checked, brackets: $("#obra").checked, caps: $("#ocap").checked });
  const load = async () => {
    Object.assign(o, opts());
    const box = $("#tlist"); box.innerHTML = `<span class="spinner"></span>`;
    try {
      const r = await api("/api/tidy?" + qs({ folder: $("#tf").value, ...o }));
      box.innerHTML = (r.proposals.length ? `<div class="list">${r.proposals.map((p) => `
        <label class="item check"><input type="checkbox" class="tp" value="${esc(p.path)}" ${p.note ? "disabled" : p.check ? "" : "checked"}>
          <div class="grow"><div class="faint ellipsis">${esc(p.name)}</div><div class="ellipsis">→ ${p.ini_only ? `<span class="muted">${esc(p.changes || "fixes the title/artist in song.ini")}</span>` : esc(p.new_name)}${p.note ? ` <span style="color:var(--warn)">(skipped: ${esc(p.note)})</span>` : ""}${p.check ? ` <span style="color:var(--warn)">(${esc(p.check)})</span>` : ""}</div></div></label>`).join("")}</div>`
        : `<div class="empty">All names are already tidy.</div>`) + `
        <div class="row" style="margin-top:12px"><button class="btn primary" id="tapply" ${r.proposals.length ? "" : "disabled"}>Tidy selected</button>
        <button class="btn" id="tundo" ${r.can_undo ? "" : "disabled"}>Undo last rename</button></div>`;
      $("#tapply").onclick = async () => {
        const res = await post("/api/tidy/apply", { folder: r.folder, paths: $$(".tp:checked").map((c) => c.value), ...o });
        toast(`Tidied ${res.renamed}` + (res.errors.length ? ` · ${res.errors[0]}` : "")); load();
      };
      $("#tundo").onclick = async () => { const res = await post("/api/tidy/undo", { folder: r.folder }); toast(`Restored ${res.restored}`); load(); };
    } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; }
  };
  $$("#oini, #opar, #obra, #ocap").forEach((c) => c.onchange = load);
  wireFolder(load); load();
}

function libDupes() {
  $("#lib").innerHTML = `<div class="card"><p class="muted" style="margin-top:0">The same song more than once. With your game folder picked, staging and the shelf are checked too. Copies with exactly the same chart are ticked for you; different versions (live, another charter…) are listed but left alone. Removed copies go to the Recycle Bin.</p>
    ${folderField("df", S.settings.tidy_dir || S.settings.live_dir || S.settings.songs_dir || "")}<div id="dlist" style="margin-top:12px"></div></div>`;
  const load = async () => {
    const box = $("#dlist"); box.innerHTML = `<span class="spinner"></span>`;
    try {
      const r = await api("/api/dupes?" + qs({ folder: $("#df").value }));
      const others = r.groups.some((g) => g.some((c) => c.where));
      box.innerHTML = r.groups.length ? r.groups.map((g) => `<div style="margin-top:12px"><b>${esc(g[0].artist ? g[0].artist + " - " : "")}${esc(g[0].title)}</b>
        ${g.map((c) => `<label class="item check"><input type="checkbox" class="dp" value="${esc(c.path)}" ${c.identical ? "checked" : ""}>
          <div class="grow"><div class="ellipsis">${esc(c.name)}</div>
          <div class="faint">${c.where ? `<b>${esc(c.where)}</b> · ` : others ? "<b>in the game</b> · " : ""}${c.keep ? `<span style="color:var(--good)">keep (suggested)</span>` : c.identical ? "same chart as the kept copy" : "different version"} · ${esc(c.charter)} · ${esc(c.parts.join(", ") || "parts not listed")} · ${c.size_mb} MB</div></div></label>`).join("")}</div>`).join("")
        + `<button class="btn primary" id="drm" style="margin-top:14px">Move ticked copies to the Recycle Bin</button>`
        : `<div class="empty">No duplicates found.</div>`;
      const b = $("#drm"); if (b) b.onclick = async () => {
        const paths = $$(".dp:checked").map((c) => c.value);
        if (!paths.length || !confirm(`Move ${paths.length} folder${paths.length === 1 ? "" : "s"} to the Recycle Bin?`)) return;
        const res = await post("/api/dupes/remove", { paths }); toast(`Moved ${res.removed} to the Recycle Bin` + (res.errors.length ? ` · ${res.errors[0]}` : "")); load();
      };
    } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; }
  };
  wireFolder(load); load();
}

// ---------- settings ----------
async function loadScoreboard() {
  const box = $("#board");
  let r;
  try { r = await api("/api/scoreboard"); } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
  if (!box.isConnected) return;
  const cell = (c, v) => v === undefined ? `<td class="faint">–</td>`
    : `<td class="${v === c.best ? "best" : ""}">${c.percent ? (v * 100).toFixed(1) + "%" : v.toFixed(3)}</td>`;
  const played = (x) => Object.keys(x).length ? `${x.good || 0} good · ${x.ok || 0} ok · ${x.bad || 0} bad` : "";
  box.innerHTML = r.insts.map((b) => `<h3 class="board-inst">${esc(b.inst)} <span class="faint">${b.songs} test songs</span></h3>
    <div class="board-wrap"><table class="board"><thead><tr><th>Run</th><th>What it tried</th>${b.columns.map((c) =>
      `<th title="${c.higher ? "Higher" : "Lower"} is better">${esc(c.label)} ${c.higher ? "↑" : "↓"}</th>`).join("")}<th>How it played</th></tr></thead>
    <tbody>${b.rows.map((x) => `<tr class="${x.in_app ? "inapp" : ""}"><td>${x.run || ""}</td>
      <td class="what">${esc(x.name)}${x.model ? ` <span class="chip">${esc(x.model)}</span>` : ""}${x.in_app ? ` <span class="chip accent">In the app</span>` : ""}</td>
      ${b.columns.map((c) => cell(c, x.values[c.key])).join("")}<td class="faint">${played(x.ratings)}</td></tr>`).join("")}</tbody></table></div>`).join("")
    + `<p class="faint" style="margin-bottom:0">↑ higher is better, ↓ lower is better. Human-or-AI is how often a detector tells our chart from a human's: two human studios score ${Math.round(r.studios * 100)}%, so that is the target.</p>`;
}

// asks once for browser alerts (song ready, song live); shown in Settings until answered
const alertsCard = () => (canNotify() && Notification.permission === "default" ? `<div class="card row spread wrap" style="gap:10px">
  <span>Get an alert on this computer when your song is ready.</span><button class="btn small" id="notifyon">Turn on alerts</button></div>` : "");
function wireAlerts() {
  const b = $("#notifyon");
  if (b) b.onclick = async () => { const p = await Notification.requestPermission(); toast(p === "granted" ? "Alerts are on" : "Alerts stay off"); render(); };
}

// ---------- your profile: who this RockWizard is to other people's (chc/identity.py) ----------
function showMyProfile(p) {
  const box = $("#myprof"); if (!box) return;
  const made = new Date(p.created * 1000).toLocaleDateString();
  box.innerHTML = `<h2>Card, hub and backup</h2>
    <div class="item" style="border:0;padding:0"><div class="grow"><b>${esc(p.name)}</b>
      <div class="faint">Profile ${esc(p.id.slice(0, 8))} · made ${esc(made)}${p.games.length ? ` · plays ${esc(p.games.join(" and "))}` : ""}</div></div>
      <span class="chip">${p.handle ? "@" + esc(p.handle) : "No @handle yet"}</span></div>
    <p class="muted">This is who your RockWizard is to other people's. Your @handle and card go online through the RockWizard hub, below.</p>
    <label class="field" style="margin-top:14px">Your card</label>
    <div id="mycard"><span class="spinner"></span></div>
    <label class="field" style="margin-top:14px">RockWizard hub</label>
    <div id="myhub"><span class="spinner"></span></div>
    <details style="margin-top:14px"><summary class="faint" style="cursor:pointer">Back up or restore your profile</summary>
      ${p.local ? `<div class="faint" style="margin:8px 0">The backup holds your profile's secret key. Keep it somewhere safe and don't share it: whoever has it can be you.</div>
        <div class="row wrap" style="gap:8px"><button class="btn small" id="pbackup">Back up profile</button>
        <label class="btn small">Restore from backup<input type="file" id="prestore" accept=".json,application/json" hidden></label></div>`
        : `<p class="faint">Back up your profile from the PC itself.</p>`}</details>`;
  api("/api/mycard").then(showMyCard).catch((e) => { const box = $("#mycard"); if (box) box.innerHTML = `<span class="chip red">${esc(e.message)}</span>`; });
  api("/api/hub").then(showMyHub).catch((e) => { const box = $("#myhub"); if (box) box.innerHTML = `<span class="chip red">${esc(e.message)}</span>`; });
  const bk = $("#pbackup");
  if (bk) bk.onclick = async () => {
    const folder = desk() ? await desk().pick_folder() : "";
    if (desk() && !folder) return;
    try { const r = await post("/api/myprofile/backup", { folder }); toast(`Saved to ${r.path}`); }
    catch (e) { toast(e.message); }
  };
  const rs = $("#prestore");
  if (rs) rs.onchange = async () => {
    const f = rs.files[0]; rs.value = ""; if (!f) return;
    let backup;
    try { backup = JSON.parse(await f.text()); } catch (e) { toast("That file isn't a profile backup"); return; }
    if (backup.id === p.id) { toast("That backup is this profile already"); return; }
    if (!confirm("Replace this app's profile with the one in the backup? Use this after reinstalling, to be the same person again. The profile here now is lost unless it's backed up.")) return;
    try { showMyProfile(await post("/api/myprofile/restore", { backup })); toast("Profile restored"); }
    catch (e) { toast(e.message); }
  };
}

// The card: what other people's RockWizards will see of you (chc/card.py), with a switch per part.
function showMyCard(c) {
  const box = $("#mycard"); if (!box) return;
  const kb = Math.max(1, Math.round(c.bytes / 1024));
  box.innerHTML = `<p class="muted" style="margin-top:0">What other people's RockWizards will see of you: your name, look and games, plus what you switch on here. Nothing is sent anywhere yet.</p>
    ${c.parts.map((x) => `<label class="item check" style="border:0;padding:4px 0"><input type="checkbox" data-cardpart="${x.part}" ${x.on ? "checked" : ""}>
      <div class="grow">${esc(x.label)} <span class="faint">· ${x.count}</span></div></label>`).join("")}
    <div class="row wrap" style="gap:8px;margin-top:8px;align-items:center">
      ${c.local ? `<button class="btn" id="cardsave">Save card file</button>` : ""}
      <span class="faint">About ${kb} KB${c.has_photo ? ", photo included" : ""}</span></div>`;
  $$("[data-cardpart]", box).forEach((cb) => cb.onchange = async () => {
    try { showMyCard(await post("/api/mycard/share", { [cb.dataset.cardpart]: cb.checked })); toast(cb.checked ? "On your card" : "Off your card"); }
    catch (e) { toast(e.message); cb.checked = !cb.checked; }
  });
  const sv = $("#cardsave");
  if (sv) sv.onclick = async () => {
    const folder = desk() ? await desk().pick_folder() : "";
    if (desk() && !folder) return;
    try { const r = await post("/api/mycard/save", { folder }); toast(`Saved to ${r.path}`); }
    catch (e) { toast(e.message); }
  };
}

// Reach your RockWizard from anywhere at <handle>.rockwizard.org, and let your guests visit it (chc/relay.py)
function showMyRelay(r) {
  const box = $("#myrelay"); if (!box) return;
  if (!r.handle) { box.innerHTML = `<div class="faint">Claim an @handle to reach your RockWizard from anywhere and to let your guests visit it.</div>`; return; }
  box.innerHTML = `<label class="item check" style="border:0;padding:4px 0"><input type="checkbox" id="relayon" ${r.on ? "checked" : ""}>
      <div class="grow">Reach my RockWizard from anywhere<div class="faint">${esc(r.address.replace(/^https:\/\//, ""))}: your paired phones, and friends who are your guests, can open it whenever this PC is on. Nothing is kept on the hub.</div></div></label>
    ${r.on ? `<div style="margin:2px 0 0 28px">${r.connected ? `<span class="chip green">Connected</span>` : r.error ? `<span class="chip red">${esc(r.error)}</span>` : `<span class="chip">Connecting&hellip;</span>`}</div>` : ""}`;
  $("#relayon", box).onchange = async (e) => {
    try { showMyRelay(await post("/api/relay", { on: e.target.checked })); setTimeout(() => api("/api/relay").then(showMyRelay).catch(() => {}), 2500); initPlaces(); }
    catch (err) { toast(err.message); e.target.checked = !e.target.checked; }
  };
}

// Places: home, and every RockWizard you're a guest on, with who's awake (chc/relay.py, hub/src/relay.js)
async function initPlaces() {
  const slots = ["#places-side", "#places-top"].map((s) => $(s)).filter(Boolean);
  if (!S.me.owner || S.me.visiting) { slots.forEach((el) => { el.innerHTML = ""; }); return; }
  let pl; try { pl = await api("/api/places"); } catch (e) { return; }
  S.places = pl;
  const show = pl.hub_on && pl.places.length;
  slots.forEach((el) => {
    el.innerHTML = show ? `<button class="placesbtn" data-places aria-haspopup="true"><span class="pdot ${pl.places.some((p) => p.awake) ? "on" : ""}"></span>Places</button>` : "";
    const b = $("[data-places]", el); if (b) b.onclick = (ev) => { ev.stopPropagation(); openPlaces(b); };
  });
}
async function openPlaces(anchor) {
  const open = $("#placesmenu"); if (open) { open.remove(); return; }
  const m = document.createElement("div"); m.id = "placesmenu"; m.className = "placesmenu";
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect();
  m.style.top = Math.round(r.bottom + 6) + "px"; m.style.left = Math.max(8, Math.min(Math.round(r.left), innerWidth - 300)) + "px";
  const draw = (pl) => {
    m.innerHTML = `<div class="plrow here"><span class="pdot on"></span><div class="grow"><b>Home</b><div class="faint">Your own RockWizard</div></div><span class="faint">You're here</span></div>
      ${pl.places.map((p) => `<button class="plrow" data-plid="${esc(p.id)}" ${!p.handle || p.awake === false ? "data-off" : ""}><span class="pdot ${p.awake ? "on" : ""}"></span>
        <div class="grow"><b>${esc(p.name)}</b><div class="faint">${!p.handle ? "No @handle yet" : p.awake ? "@" + esc(p.handle) : "Asleep: their PC is off"}</div></div></button>`).join("")}
      <div class="faint plnote">You're a guest at these: you can queue songs, heart and join their bands, and nothing you do there touches your own RockWizard.</div>`;
    $$("[data-plid]", m).forEach((b) => b.onclick = async () => {
      if (b.hasAttribute("data-off")) { toast(b.querySelector(".faint").textContent); return; }
      b.disabled = true;
      try {
        const v = await post("/api/places/visit", { id: b.dataset.plid });
        m.remove();
        if (!window.open(v.url, "_blank", "noopener")) location.href = v.url;
      } catch (e) { toast(e.message); b.disabled = false; }
    });
  };
  draw(S.places || { places: [] });
  api("/api/places").then((pl) => { S.places = pl; if (document.body.contains(m)) draw(pl); }).catch(() => {});
  setTimeout(() => document.addEventListener("click", function off(ev) { if (!m.contains(ev.target)) { m.remove(); document.removeEventListener("click", off); } }), 0);
}

// The hub (chc/hub.py): your card and @handle online, so friends with RockWizard can add you by invite.
function showMyHub(h) {
  const box = $("#myhub"); if (!box) return;
  if (!h.on) {
    box.innerHTML = `<p class="muted" style="margin-top:0">Link with friends who have a RockWizard of their own: you each see the other's card and songs. Inviting someone (Friends &rarr; People) turns this on by itself. Only your card goes online: never audio, folders or settings.</p>
      ${h.error ? `<p class="chip red">${esc(h.error)}</p>` : ""}
      <button class="btn" id="hubon">Use the hub</button>`;
    $("#hubon", box).onclick = async () => {
      if (!confirm(`Send your card to the RockWizard hub (${h.url.replace(/^https?:\/\//, "")})? Only people you invite, or whose invite you accept, ever see it.`)) return;
      try { showMyHub(await post("/api/hub", { on: true })); toast("Your card is on the hub"); } catch (e) { toast(e.message); }
    };
    return;
  }
  const ago = (t) => t ? since(t) : "not yet";
  box.innerHTML = `<div class="row wrap" style="gap:8px;align-items:center"><span class="chip green">On</span>
      <span class="faint">Card sent ${esc(ago(h.published))} · checked ${esc(ago(h.synced))}</span>
      <button class="btn small" id="hubsync">Sync now</button></div>
    ${h.error ? `<p class="chip red" style="margin-top:8px">${esc(h.error)}</p>` : ""}
    <div class="row" style="gap:8px;margin-top:10px"><input id="hubhandle" class="grow" maxlength="31" placeholder="@yourname" value="${h.handle ? "@" + esc(h.handle) : ""}">
      <button class="btn" id="hubclaim">${h.handle ? "Change" : "Claim"}</button></div>
    <div class="faint" style="margin-top:4px">Your @handle: how friends know it's you. 3 to 30 letters, numbers or _.</div>
    <div id="myrelay" style="margin-top:14px"></div>
    ${h.hosts.length ? `<label class="field" style="margin-top:12px">Linked with</label>${h.hosts.map((x) => `<div class="item"><div class="grow"><b>${esc(x.name)}</b>${x.handle ? ` <span class="faint">@${esc(x.handle)}</span>` : ""}<div class="faint">You each get the other's card</div></div>
      <button class="btn small" data-hubleave="${esc(x.id)}" data-hubname="${esc(x.name)}">Unlink</button></div>`).join("")}` : ""}
    ${h.invites.length ? `<label class="field" style="margin-top:12px">Invites waiting</label>${h.invites.map((x) => `<div class="item"><div class="grow"><b style="letter-spacing:2px">${esc(x.code)}</b>${x.for ? ` <span class="faint">for ${esc(x.for)}</span>` : ""}<div class="faint">Until ${esc(new Date(x.expires * 1000).toLocaleDateString())}</div></div>
      <button class="btn small" data-hubcancel="${esc(x.code)}">Cancel</button></div>`).join("")}` : ""}
    <details style="margin-top:12px"><summary class="faint" style="cursor:pointer">Stop using the hub</summary>
      <div class="row wrap" style="gap:8px;margin-top:8px"><button class="btn small" id="huboff">Stop syncing</button><button class="btn small danger" id="hubremove">Remove me from the hub</button></div>
      <div class="faint" style="margin-top:6px">Stop syncing leaves your last card there. Remove takes your card and @handle off the hub, and ends every guest link both ways.</div></details>`;
  const again = (p) => p.then(showMyHub).catch((e) => toast(e.message));
  api("/api/relay").then(showMyRelay).catch(() => {});
  $("#hubsync", box).onclick = () => again(post("/api/hub/sync", {}));
  $("#hubclaim", box).onclick = () => again(post("/api/hub/handle", { handle: $("#hubhandle", box).value }).then((r) => { toast(r.handle ? `You're @${r.handle}` : "Handle removed"); return r; }));
  $("#huboff", box).onclick = () => again(post("/api/hub", { on: false }));
  $("#hubremove", box).onclick = () => { if (confirm("Remove your card and @handle from the hub? Guests who came through the hub leave your app, and you leave theirs.")) again(post("/api/hub", { remove: true })); };
  $$("[data-hubleave]", box).forEach((b) => b.onclick = () => { if (confirm(`Unlink from ${b.dataset.hubname}? You both stop getting each other's card.`)) again(post("/api/hub/leave", { id: b.dataset.hubleave })); });
  $$("[data-hubcancel]", box).forEach((b) => b.onclick = () => again(api(`/api/hub/invite/${b.dataset.hubcancel}`, { method: "DELETE" })));
}

// A small dialog: returns [box, close]
function dialog(html) {
  const scrim = document.createElement("div"); scrim.className = "scrim pop";
  const m = document.createElement("div"); m.className = "modal card pop";
  m.innerHTML = html;
  document.body.append(scrim, m);
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close;
  $$("[data-close]", m).forEach((b) => b.onclick = close);
  return [m, close];
}

// An invite code from the hub: for someone already here (AJ), or for anyone ("")
async function showInvite(forName = "") {
  let inv;
  try { inv = await post("/api/hub/invite", { for: forName }); } catch (e) { toast(e.message); return; }
  if (inv.turned_on) toast("The RockWizard hub is on now");
  const [m] = dialog(`<h2 style="margin-top:0">${forName ? `Invite ${esc(forName)}` : "Invite someone"}</h2>
    <p class="muted" style="margin-top:0">Send ${forName ? esc(forName) : "them"} this link. When they open it on the PC that runs their RockWizard, it opens there and links your two apps${forName ? `: their card comes to ${esc(forName)} here, and yours goes to them` : " both ways"}.</p>
    <div style="font-size:30px;letter-spacing:5px;font-weight:700;text-align:center;margin:14px 0">${esc(inv.code)}</div>
    <div class="faint" style="text-align:center;word-break:break-all">${esc(inv.link)}</div>
    <p class="faint">Works once, for a week.</p>
    <div class="row" style="justify-content:flex-end;gap:8px"><button class="btn" id="invcopy">Copy link</button><button class="btn primary" data-close>Done</button></div>`);
  $("#invcopy", m).onclick = async () => { try { await navigator.clipboard.writeText(`Link up with my RockWizard: ${inv.link} (code ${inv.code})`); toast("Copied"); } catch (e) { toast("Couldn't copy: select the link instead"); } };
}

// Someone else's invite code: whose it is, who they are here, then link (both ways)
function joinSomeone(code = "") {
  const [m, close] = dialog(`<h2 style="margin-top:0">Link with someone's RockWizard</h2>
    <p class="muted" style="margin-top:0">Enter the invite code they sent you. Once you're linked, you each see the other's card and songs.</p>
    <input id="joincode" maxlength="20" placeholder="ABCD2345" value="${esc(code)}" style="width:100%;font-size:20px;letter-spacing:3px;text-transform:uppercase" autocomplete="off">
    <div id="joinwho" style="margin-top:10px"></div>
    <div class="row" style="margin-top:14px;justify-content:flex-end;gap:8px"><button class="btn" data-close>Cancel</button><button class="btn primary" id="joingo">Next</button></div>`);
  const inp = $("#joincode", m), go = $("#joingo", m), who = $("#joinwho", m);
  let ready = null, busy = false;
  inp.oninput = () => { ready = null; go.textContent = "Next"; who.innerHTML = ""; };
  inp.focus();
  go.onclick = async () => {
    if (busy) return;
    busy = true; go.disabled = true;
    try {
      if (!ready) {
        const r = await post("/api/hub/join", { code: inp.value });
        if (r.turned_on) toast("The RockWizard hub is on now");
        ready = inp.value;
        if (r.already) {
          who.innerHTML = `<p>You're already linked with <b>${esc(r.host.name)}</b>.</p>`;
          go.textContent = "Done"; go.onclick = close;
          return;
        }
        const [list] = await Promise.all([api("/api/guests"), loadPeople()]);
        const carded = new Set(list.map((g) => pkey(g.name)));
        const people = S.peopleList.filter((p) => !p.me && !carded.has(pkey(p.name)));
        const match = people.find((p) => pkey(p.name) === pkey(r.host.name));
        who.innerHTML = `<p style="margin-top:0">Link with <b>${esc(r.host.name)}</b>'s RockWizard${r.host.handle ? ` (@${esc(r.host.handle)})` : ""}?
            They'll see your card: your name, look and what you share in Me &rarr; Account.</p>
          ${people.length ? `<label class="field">Who is ${esc(r.host.name)} here?</label>
            <select id="joinas" style="width:100%;background:var(--surface);color:var(--text);border:1px solid var(--border);border-radius:10px;padding:10px;font:inherit">${people.map((p) => `<option value="${esc(p.name)}" ${p === match ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
              <option value="" ${match ? "" : "selected"}>Someone new: ${esc(r.host.name)}</option></select>
            <div class="faint" style="margin-top:4px">Pick them if they've used your RockWizard on their phone, so they aren't here twice.</div>` : ""}`;
        go.textContent = "Link";
        return;
      }
      const sel = $("#joinas", m);
      const r = await post("/api/hub/join", { code: ready, accept: true, as: sel ? sel.value : "" });
      close();
      await loadPeople();
      toast(r.needs_who ? `Linked. Pick who ${r.host.name} is in Friends > People` : `You're linked with ${r.name}`);
      initPlaces();
      if (view() === "party") render();
    } catch (e) { toast(e.message); }
    finally { busy = false; go.disabled = false; }
  };
  inp.onkeydown = (e) => { if (e.key === "Enter") go.onclick(); };
  if (code) go.onclick();
}

// Guests: someone's own RockWizard, added from the card file they send you (chc/guests.py).
// You pick who they are here first, so someone whose phone was here already isn't here twice.
async function placePending(x) {  // someone who accepted a general invite: who are they here?
  const [list] = await Promise.all([api("/api/guests"), loadPeople()]);
  const carded = new Set(list.map((g) => pkey(g.name)));
  const as = await askWhoIs(x.name, S.peopleList.filter((p) => !p.me && !carded.has(pkey(p.name))));
  if (as === null) return false;
  try { const r = await post("/api/guests", { pending: x.id, as }); await loadPeople(); toast(`${r.name} is a guest now`); return true; }
  catch (e) { toast(e.message); return false; }
}
async function addGuestFromFile(f) {
  let c;
  try { c = JSON.parse(await f.text()); } catch (e) { c = null; }
  if (!c || typeof c.name !== "string" || !c.id) { toast("That file isn't a RockWizard profile card"); return false; }
  const [list] = await Promise.all([api("/api/guests"), loadPeople()]);
  const old = list.find((g) => g.id === c.id);
  let as = old ? old.name : null;
  if (!old) {
    const carded = new Set(list.map((g) => pkey(g.name)));
    as = await askWhoIs(c.name, S.peopleList.filter((p) => !p.me && !carded.has(pkey(p.name))));
    if (as === null) return false;
  }
  try {
    const r = await post("/api/guests", { card: c, as });
    await loadPeople();
    toast(r.updated ? `${r.name}'s card is up to date` : `${r.name}'s card is added`);
    return true;
  } catch (e) { toast(e.message); return false; }
}
function askWhoIs(cardName, people) {
  return new Promise((done) => {
    const match = people.find((p) => pkey(p.name) === pkey(cardName));
    const scrim = document.createElement("div"); scrim.className = "scrim pop";
    const m = document.createElement("div"); m.className = "modal card pop";
    const opt = (value, on, inner) => `<label class="item check" style="padding:6px 0"><input type="radio" name="whois" value="${esc(value)}" ${on ? "checked" : ""}>${inner}</label>`;
    m.innerHTML = `<h2 style="margin-top:0">Who is ${esc(cardName)}?</h2>
      <p class="muted" style="margin-top:0">If they've used your RockWizard on their phone, pick them so they aren't here twice. They keep the name you know them by.</p>
      <div style="max-height:50vh;overflow:auto">${people.map((p) => opt(p.name, p === match, `${avatar(p.name, p.color, "", false)}<div class="grow"><b>${esc(p.name)}</b><div class="faint">${p.last ? `Last here ${since(p.last)}` : "Has a phone here"}</div></div>`)).join("")}
        ${opt("", !match, `<div class="grow"><b>Someone new</b><div class="faint">Adds ${esc(cardName)} as a new person</div></div>`)}</div>
      <div class="row" style="margin-top:14px;justify-content:flex-end;gap:8px"><button class="btn" id="wino">Cancel</button><button class="btn primary" id="wiok">Add card</button></div>`;
    document.body.append(scrim, m);
    const finish = (v) => { scrim.remove(); m.remove(); done(v); };
    $("#wino", m).onclick = () => finish(null); scrim.onclick = () => finish(null);
    $("#wiok", m).onclick = () => finish(($("input[name=whois]:checked", m) || {}).value ?? "");
  });
}

// Settings in four tabs; each card says which with data-stab, and the others are hidden
const SETTINGS_TABS = [["games", "Games"], ["pc", "Devices"], ["advanced", "Advanced"], ["setup", "Setup"]];
let settingsTab = "";  // first visit: Setup until the game and folders are set, then Games
const lsGet = (k) => { try { return localStorage.getItem(k) === "1"; } catch (e) { return false; } };
// the checklist is done when the game, the folders and "added to the game" are; then its tab goes away (Advanced brings it back)
const setupDone = (st) => !!((st.yarg_exe || st.clonehero_exe) && st.songs_dir && st.live_dir && lsGet("rw-setup-added"));
const setupShown = (st) => !setupDone(st) || lsGet("rw-setup-show");
const showSettingsTab = () => { $("#main").dataset.stabon = settingsTab; };

// Setup: what to install and set, in order, with what's done already
const ext = (href, label) => `<a href="${href}" target="_blank" rel="noopener">${label}</a>`;
const SETUP_CHECK = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg>`;
function setupHTML(st) {
  const game = !!(st.yarg_exe || st.clonehero_exe), folders = !!(st.songs_dir && st.live_dir);
  const added = lsGet("rw-setup-added");
  const sy = (S.status || {}).sync, synced = !!(sy && sy.state !== "not shared");
  const steps = [game, game, folders, added], done = steps.filter(Boolean).length;
  const step = (n, ok, title, line, action = "", how = "") => `<div class="sstep${ok ? " done" : ""}">
      <span class="sdot">${ok ? SETUP_CHECK : n}</span>
      <div class="grow"><b>${title}</b><div class="muted">${line}</div>
        ${how ? `<details class="show-how"><summary>Show me how</summary><div class="muted">${how}</div></details>` : ""}</div>
      ${action ? `<div class="sact">${action}</div>` : ""}</div>`;
  const go = (tab, label, primary) => `<button class="btn small${primary ? " primary" : ""}" data-setupgo="${tab}">${label}</button>`;
  const tile = (href, name, line) => `<a class="dltile" href="${href}" target="_blank" rel="noopener"><b>${name}</b><span>${line}</span></a>`;
  const extra = (ok, title, line, action) => `<div class="sstep extra${ok ? " done" : ""}"><span class="sdot">${ok ? SETUP_CHECK : ""}</span>
      <div class="grow"><b>${title}</b><div class="muted">${line}</div></div><div class="sact">${action}</div></div>`;
  return `<div class="row spread wrap" style="gap:10px;align-items:end"><div><h2 style="margin:0">Set up RockWizard</h2>
      <div class="muted" style="margin-top:4px">Do these once. RockWizard makes the charts; the game plays them.</div></div>
      <b class="setup-count">${done === steps.length ? "All set" : `${done} of ${steps.length} done`}</b></div>
    <div class="setup-bar"><i style="width:${Math.round(done / steps.length * 100)}%"></i></div>
    <h3 class="setup-h">Get started</h3>
    ${step(1, game, "Get a game", "YARG or Clone Hero. Both are free, and you can have both.", "",
      "")}
    <div class="dltiles">${tile("https://yarg.in", "YARG", "Get the YARC Launcher, then install YARG with it")}${tile("https://clonehero.net", "Clone Hero", "Download and unzip it anywhere")}</div>
    ${step(2, game, "Show RockWizard the game", game ? `Using ${esc([st.yarg_exe && "YARG", st.clonehero_exe && "Clone Hero"].filter(Boolean).join(" and "))}.` : "Pick YARG.exe or Clone Hero.exe in Games.",
      go("games", game ? "Change" : "Choose", !game),
      "<b>YARG</b>: the YARC Launcher keeps it in its download folder, under YARG Installs &rarr; (a long code) &rarr; installation &rarr; YARG.exe. <b>Clone Hero</b>: Clone Hero.exe, wherever you unzipped it.")}
    ${step(3, folders, "Pick your song folders", folders ? "Staging and Live are set." : "Where new charts wait (Staging), and what the game plays (Live).",
      go("games", folders ? "Change" : "Choose", game && !folders),
      "<b>Staging</b>: new charts land here so you can check them first. <b>Live</b>: your Quickplay folder; publishing a chart moves it here.")}
    ${step(4, added, "Add your Live folder to the game", st.live_dir ? `<span class="pathchip">${esc(st.live_dir)}</span>` : "Pick your Live folder first.",
      `${st.live_dir ? `<button class="btn small" id="setupcopy">Copy</button>` : ""}<label class="check-inline"><input type="checkbox" id="setupadded" ${added ? "checked" : ""}> Done</label>`,
      "<b>YARG</b>: Settings &rarr; Songs &rarr; add the folder, then scan. <b>Clone Hero</b>: Settings &rarr; General &rarr; Song folders &rarr; add it, then Scan songs. Scan again whenever you publish new songs.")}
    <h3 class="setup-h">Extras</h3>
    ${extra(false, "Phones", "Add songs, vote and keep score from the couch.", go("pc", "Set up"))}
    ${extra(synced, "Steam Deck", `Share the Live folder with ${ext("https://syncthing.net", "Syncthing")}; new songs land on the Deck.`, go("games", "Set up"))}
    ${extra(false, "Friends' RockWizards", "Turn on the hub, claim an @handle, then invite them.", `<span id="setuphub"><button class="btn small" data-setupme="account">Set up</button></span>`)}
    <details class="show-how" style="margin-top:16px"><summary>Setting up RockWizard on another PC?</summary>
      <div class="muted">Download <b>RockWizard-Setup</b> from ${ext("https://github.com/mastroja/rock-wizard/releases/latest", "the latest release")} and run it. It asks which game you play, then fetches Python, PyTorch and the models (about 8 GB) and finds your game. It needs Windows 10 or 11 and, to chart quickly, an NVIDIA graphics card. If Windows warns about an unknown publisher, choose More info, then Run anyway.</div></details>`;
}

async function renderSettings() {
  if (!owner()) {
    page("Settings", "", `${alertsCard()}<div class="card"><h2>Your name and look</h2><p class="muted" style="margin-top:0">Your name, avatar, colour and theme are on your <a href="#${meHash()}">Me</a> page.</p></div>`);
    wireAlerts();
    return;
  }
  const st = S.settings, local = st.local;
  const field = (id, label, hint, kind = "folder") => `<div style="margin-top:14px"><label class="field">${label}</label>
    <div class="row"><input id="${id}" value="${esc(st[id] || "")}" class="grow">${desk() && kind ? `<button class="btn" data-pick="${id}" data-kind="${kind}">Browse</button>` : ""}</div>
    ${hint ? `<div class="faint" style="margin-top:4px">${hint}</div>` : ""}</div>`;
  const tabs = SETTINGS_TABS.filter(([k]) => k !== "setup" || setupShown(st));
  if (!settingsTab) settingsTab = setupDone(st) ? "games" : "setup";
  if (!tabs.some(([k]) => k === settingsTab)) settingsTab = "games";
  page("Settings", "", `<div class="tabs" style="margin-bottom:14px">${tabs.map(([k, l]) =>
      `<button class="${settingsTab === k ? "on" : ""}" data-stabgo="${k}">${l}</button>`).join("")}</div>
    <div data-stab="pc">${alertsCard()}</div>
    <div class="card" id="setupcard" data-stab="setup">${setupHTML(st)}</div>
    <div class="card" data-stab="games"><h2>Folders and programs</h2>
      ${field("songs_dir", "Staging folder", "New charts are saved here for review first.")}
      ${field("live_dir", "Live folder", "Where published songs go (your Quickplay folder, which Syncthing sends to the Deck).")}
      ${field("charter", "Charter name", "Written into each song.", "")}
      ${field("yarg_exe", "YARG", "YARG.exe, for Play in YARG. The YARC Launcher keeps it in its download folder, under YARG Installs\\…\\installation.", "file")}
      ${field("clonehero_exe", "Clone Hero", "Clone Hero.exe, if you play Clone Hero.", "file")}
      ${field("moonscraper_exe", "Moonscraper", "Moonscraper Chart Editor.exe, for Open in Moonscraper.", "file")}
      <h3 style="margin:20px 0 0">Stage characters <span class="chip">Beta</span></h3>
      <p class="faint" style="margin:4px 0 0">The first two turn a VRM model into a YARG character. The third adds Create my character.</p>
      ${field("unity_exe", "Unity editor", "Unity.exe, version 6000.3.5f2 with Mac Build Support.", "file")}
      ${field("yarg_project", "YARG source folder", "A copy of YARG's source code (its dev branch), with its packages restored.")}
      ${field("maker_dir", "Avatar maker folder", "The web folder of VRM Avatar Maker (github.com/ffunch/vrm-avatar-maker).")}
      <button class="btn primary" id="save" style="margin-top:16px">Save</button></div>
    <div class="card" data-stab="advanced"><h2>Learned from your ratings</h2><p class="faint" style="margin-top:0">New charts adjust once two charts agree. A new model starts fresh.</p><div id="learned"><span class="spinner"></span></div></div>
    <details class="card fold" id="boardcard" data-stab="advanced"><summary><h2>Model scoreboard</h2></summary>
      <p class="faint">Every model trained so far, scored on songs it never saw. The best in each column is highlighted.</p>
      <div id="board"><span class="spinner"></span></div></details>
    <div class="card" id="phone" data-stab="pc"><h2>Use RockWizard on your phone</h2><div class="empty"><span class="spinner"></span></div></div>
    <div class="card" data-stab="games"><h2>Steam Deck sync</h2><div id="syncbox" class="muted"></div></div>
    <div class="card" data-stab="games"><h2>YARG scores</h2>
      <p class="muted" style="margin-top:0">YARG's own scores land on the Scores page by themselves: new bests show up within a couple of minutes. Link each YARG profile to someone here; a profile with the same name as someone is theirs until you change it. Every YARG install (release, nightly, the Deck's) has its own profiles.</p>
      <div id="gsprof"><span class="spinner"></span></div>
      <div id="gsbox" class="faint" style="margin-top:12px"></div>
      ${field("deck_scores", "Steam Deck scores folder", "A folder Syncthing brings over from the Deck with YARG's scores.db in it. YARG's score files on this PC are read without it.")}
      <div class="row wrap" style="gap:8px;margin-top:12px"><button class="btn" id="gssave">Save folder</button><button class="btn" id="gsimport">Import now</button></div></div>
    <div class="card" data-stab="advanced"><h2>YouTube downloader</h2><p class="muted" style="margin-top:0">YouTube changes often and older downloader versions stop working. If searching or downloading fails, update it.</p>
      <button class="btn" id="dl">Update downloader</button> <span id="dlmsg" class="faint"></span></div>
    <div class="card" data-stab="advanced"><h2>Getting started</h2><p class="muted" style="margin-top:0">The one-time checklist for the game, your folders and friends.</p>
      <button class="btn" id="showsetup">Show the setup checklist</button></div>
    <div class="card" data-stab="advanced"><h2>Error function</h2>
      <label class="item check" style="border:0;padding:0"><input type="checkbox" id="erroff" ${st.error_off ? "checked" : ""}>
        <div class="grow">Turn off error function<div class="faint">Skips the extra error checks when a song is added.</div></div></label></div>`);
  const goTab = (k) => { settingsTab = k; $$("[data-stabgo]").forEach((x) => x.classList.toggle("on", x.dataset.stabgo === k)); showSettingsTab(); window.scrollTo(0, 0); };
  $$("[data-stabgo]").forEach((b) => b.onclick = () => goTab(b.dataset.stabgo));
  $$("[data-setupgo]").forEach((b) => b.onclick = () => goTab(b.dataset.setupgo));
  api("/api/hub").then((h) => { const x = $("#setuphub"); if (x && h.on) { x.closest(".sstep").classList.add("done"); x.closest(".sstep").querySelector(".sdot").innerHTML = SETUP_CHECK; x.innerHTML = `<span class="chip green">On</span>`; } }).catch(() => {});
  const sc = $("#setupcopy"); if (sc) sc.onclick = async () => { try { await navigator.clipboard.writeText(st.live_dir); toast("Copied"); } catch (e) { toast("Couldn't copy"); } };
  const sa = $("#setupadded"); if (sa) sa.onchange = () => { try { localStorage.setItem("rw-setup-added", sa.checked ? "1" : ""); } catch (e) { /* private mode */ } renderSettings(); };
  showSettingsTab();
  const ss = $("#showsetup"); if (ss) ss.onclick = () => { try { localStorage.setItem("rw-setup-show", "1"); } catch (e) { /* private mode */ } settingsTab = "setup"; renderSettings(); };
  $$("[data-setupme]").forEach((b) => b.onclick = () => { meTabNext = b.dataset.setupme; location.hash = meHash(); });
  $("#erroff").onchange = async (e) => {
    try { S.settings = await post("/api/settings", { error_off: e.target.checked }); toast("Saved"); }
    catch (err) { toast(err.message); e.target.checked = !e.target.checked; }
  };
  api("/api/learned").then((r) => {
    const box = $("#learned"); if (!box) return;
    box.innerHTML = r.items.map((x) => `<div class="row spread rc-row"><span><span style="text-transform:capitalize">${esc(x.inst)}</span>: ${ISSUE_TEXT[x.issue][x.net > 0 ? 0 : 1].toLowerCase()}</span>
      <span class="${x.steps ? "chip green" : "faint"}">${x.steps ? `Adjusting · ${Math.abs(x.net)} charts` : `${Math.abs(x.net)} of ${x.needs} charts`}</span></div>`).join("")
      || `<p class="faint" style="margin:0">Nothing yet. Rate a part OK or Bad on a RockWizard song and tap what's off.</p>`;
  }).catch((e) => { const box = $("#learned"); if (box) box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; });
  const gsLast = (last) => {
    const box = $("#gsbox"); if (!box || !last) return;
    box.innerHTML = last.files.map((f) => `<div>YARG ${esc(f.where)}: ${f.error ? `<span class="chip red">${esc(f.error)}</span>` : `${f.scores} plays${f.new ? `, ${f.new} new bests` : ""}`}</div>`).join("")
      + `<div style="margin-top:6px">Last read ${since(last.t)}${last.waiting ? ` · ${last.waiting} ${last.waiting === 1 ? "play waits" : "plays wait"} for a profile to be linked` : ""}${last.unmatched ? ` · ${last.unmatched} ${last.unmatched === 1 ? "play is on a song that isn't" : "plays are on songs that aren't"} here` : ""}</div>`;
  };
  const gsShow = (g) => {
    const box = $("#gsprof"); if (!box) return;
    if (!g.files.length) { box.innerHTML = `<p class="faint" style="margin:0">YARG's score files aren't on this PC yet. They appear once you've played a song in YARG.</p>`; return; }
    box.innerHTML = g.profiles.map((p) => `<div class="item"><div class="grow"><b>${esc(p.name || "No name")}</b>
        <div class="faint">YARG ${esc(p.where)} · ${p.plays} ${p.plays === 1 ? "play" : "plays"}${!p.linked && p.person ? " · same name as someone here" : ""}</div></div>
        <select data-yprof="${esc(p.id)}" aria-label="Who plays as ${esc(p.name)}"><option value="">Not linked</option>
          ${g.people.map((n) => `<option value="${esc(n)}" ${n === p.person ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></div>`).join("")
      || `<p class="faint" style="margin:0">No YARG profiles found.</p>`;
    $$("[data-yprof]", box).forEach((sel) => sel.onchange = async () => {
      try {
        const r = await post("/api/gamescores/link", { profile: sel.dataset.yprof, person: sel.value });
        gsLast(r);
        toast(sel.value ? `Linked to ${sel.value}${r.added ? ` · ${r.added} new bests` : ""}` : "Not linked");
      } catch (e) { toast(e.message); }
    });
    gsLast(g.last);
  };
  api("/api/gamescores").then(gsShow).catch((e) => { const box = $("#gsprof"); if (box) box.innerHTML = `<span class="chip red">${esc(e.message)}</span>`; });
  $("#gssave").onclick = async () => {
    try { Object.assign(S.settings, await post("/api/settings", { deck_scores: $("#deck_scores").value })); gsShow(await api("/api/gamescores")); toast("Saved"); }
    catch (e) { toast(e.message); }
  };
  $("#gsimport").onclick = async () => {
    try { const r = await post("/api/gamescores/import"); gsLast(r); toast(r.added ? `${r.added} new bests on the Scores page` : "No new bests"); }
    catch (e) { toast(e.message); }
  };
  $("#boardcard").addEventListener("toggle", () => { if ($("#boardcard").open && !$("#board table")) loadScoreboard(); });
  $$("[data-pick]").forEach((b) => b.onclick = async () => {
    const v = b.dataset.kind === "file" ? await desk().pick_file() : await desk().pick_folder();
    if (v) $("#" + b.dataset.pick).value = v;
  });
  $("#save").onclick = async () => {
    const body = {}; ["songs_dir", "live_dir", "charter", "yarg_exe", "clonehero_exe", "moonscraper_exe", "unity_exe", "yarg_project", "maker_dir"].forEach((k) => body[k] = $("#" + k).value);
    Object.assign(S.settings, await post("/api/settings", body)); toast("Saved");
  };
  $("#dl").onclick = async () => { $("#dlmsg").textContent = "Updating…"; const r = await post("/api/downloader/update"); $("#dlmsg").textContent = r.message; };
  if (!("sync" in S.status)) { try { S.status = await api("/api/status"); } catch (e) { /* shown as not set up */ } }
  const sy = S.status.sync;
  $("#syncbox").innerHTML = !sy ? "Syncthing isn't set up on this PC, or no live folder is set."
    : sy.state === "not shared" ? "The live folder isn't one of Syncthing's shared folders."
    : `Folder “${esc(sy.label)}”: ${esc(sy.state)}. ${(sy.devices || []).map((d) => `${esc(d.name)} ${d.connected ? `${Math.floor(d.completion)}% synced` : "offline"}`).join(" · ")}
       <div style="margin-top:10px"><button class="btn small" id="rescan">Sync now</button></div>`;
  const rs = $("#rescan"); if (rs) rs.onclick = async () => { try { await post("/api/sync/rescan"); toast("Syncthing is checking for changes"); } catch (e) { toast(e.message); } };
  const devs = await api("/api/devices");
  if (devs.length) { const ph = $(".sstep.extra"); if (ph) { ph.classList.add("done"); ph.querySelector(".sdot").innerHTML = SETUP_CHECK; } }
  $("#phone").insertAdjacentHTML("beforebegin", `<div class="card" data-stab="pc"><h2>This PC</h2>
    <div class="row wrap" style="gap:12px"><div class="grow muted">Put the PC to sleep from here or from your phone.
      RockWizard${S.settings.public_url ? " and " + esc(S.settings.public_url.replace(/^https?:\/\//, "")) : ""} stay offline until it wakes.</div>
      <button class="btn" id="pcsleep">Put PC to sleep</button></div></div>`);
  $("#pcsleep").onclick = async () => {
    if (!confirm("Put the PC to sleep? RockWizard goes offline for everyone until the PC wakes up.")) return;
    let r;
    try { r = await post("/api/pc/sleep", {}); }
    catch (e) {
      if (!/Sleep anyway/.test(e.message) || !confirm(e.message)) { if (!/Sleep anyway/.test(e.message)) toast(e.message); return; }
      try { r = await post("/api/pc/sleep", { force: true }); } catch (e2) { toast(e2.message); return; }
    }
    if (r && r.sleeping) toast("Going to sleep. Good night!");
  };
  if (desk()) {
    $("#phone").insertAdjacentHTML("beforebegin", `<div class="card" data-stab="pc"><h2>Server</h2>
      <div class="row wrap" style="gap:12px"><div class="grow"><span class="chip green">Running</span>
        <span class="muted" style="margin-left:6px">RockWizard's background server, which also lets your phone connect.</span></div>
        <button class="btn" id="stopsrv">Stop server</button></div></div>`);
    $("#stopsrv").onclick = async () => {
      const busy = S.status.busy || S.status.queued;
      if (!confirm(busy ? "A conversion is still running. Stopping the server cancels it. Stop anyway?"
                        : "Stop the server? Your phone won't be able to connect until you start it again.")) return;
      await post("/api/server/stop");
      desk().server_stopped();
    };
  }
  if (local) {
  const su = await api("/api/startup");
  $("#phone").insertAdjacentHTML("beforebegin", `<div class="card" data-stab="pc"><h2>Start with Windows</h2>
    <label class="item check" style="border:0;padding:0"><input type="checkbox" id="startup" ${su.enabled ? "checked" : ""}>
      <div class="grow">Run RockWizard in the background when you sign in<div class="faint">So your phone can always reach it while the PC is on. No window opens; the desktop app uses the same server.</div></div></label></div>`);
  $("#startup").onchange = async (e) => {
    try { const r = await post("/api/startup", { enabled: e.target.checked }); e.target.checked = r.enabled; toast(r.enabled ? "RockWizard will start when you sign in" : "RockWizard won't start with Windows"); }
    catch (err) { e.target.checked = !e.target.checked; toast(err.message); }
  };
  }
  { const u = await loadUpdate(); if (u) { $("#phone").insertAdjacentHTML("beforebegin", updateCardHTML(u)); wireUpdateCard(); } }
  const p = await api("/api/pairing"), unnamed = devs.filter((d) => !d.name);
  $("#phone").innerHTML = `<h2>Phones</h2>
    <p style="margin-top:0">To bring a phone in, scan a code with its camera. <button class="btn small primary" id="phoneinvite" style="margin-left:4px">Show the pairing code</button><br><span class="faint">The same code is under Friends &rarr; People &rarr; Invite someone.</span> ${p.public ? `RockWizard is online at <b>${esc(p.public.replace(/^https?:\/\//, ""))}</b>, so the code works anywhere.` : "At home this works over Wi-Fi. To use it away from home too, switch on <b>Reach my RockWizard from anywhere</b> in Me &rarr; Account."}</p>
    ${p.urls.length ? "" : `<p class="faint">No network address found for this PC right now.</p>`}
    <p class="faint">${plural(devs.length, "phone")} paired. Each one is on its person's page in Friends &rarr; People, with Forget there.</p>
    ${unnamed.length ? `<label class="field">Not named yet</label>${unnamed.map((d) => `<div class="item"><div class="grow"><b>${esc(d.kind)}</b><div class="faint">last seen ${since(d.last)}</div></div>
      <button class="btn small" data-forget="${d.id}">Forget</button></div>`).join("")}` : ""}
    ${local ? `<button class="btn small" id="newkey">New pairing key (unpairs every phone)</button>` : ""}`;
  showSettingsTab();
  $$("[data-forget]").forEach((b) => b.onclick = async () => {
    if (!confirm("Forget this phone? It stays connected, but asks for a name again next time.")) return;
    await api(`/api/devices/${b.dataset.forget}`, { method: "DELETE" }); renderSettings();
  });
  $("#phoneinvite").onclick = () => phoneInvite();
  if (local) $("#newkey").onclick = async () => { if (confirm("Make a new key? Phones paired before will need to scan again.")) { await post("/api/pairing/reset"); renderSettings(); } };
}

// ---------- friends: who's who, what's new, favourites ----------
const pkey = (n) => (n || "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");  // same as social.key_of in the server
const colorOf = (n) => (S.people[pkey(n)] || {}).color || "";
const tint = (n) => { const c = colorOf(n); return c ? ` style="color:${c};border-color:${c}66;background:${c}1f"` : ""; };
const avatarOf = (n) => (S.people[pkey(n)] || {}).avatar || (pkey(n) === pkey(S.me.who) ? S.me.avatar : null);
const photoOf = (n) => (S.people[pkey(n)] || {}).photo || (pkey(n) === pkey(S.me.who) ? S.me.photo : 0);
// link=false for an avatar that shouldn't open a profile (the avatar builder's own previews)
const avatar = (name, color, cls = "", link = true) => {
  const a = avatarOf(name), ph = photoOf(name), bg = color || colorOf(name) || "var(--accent)";
  const inner = ph ? `<img src="${photoURL(name, ph)}" alt="" loading="lazy">` : a ? avatarSVG(a) : esc(initials(name));
  return `<span class="avatar ${cls}${a || ph ? " art" : ""}${link && name ? " link" : ""}" style="background:${bg}"${link && name ? ` data-user="${esc(name)}"` : ""}>${inner}</span>`;
};
const since = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
const HEART = `<svg class="i-heart" viewBox="0 0 24 24"><path d="M12 20.5s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.6a4.3 4.3 0 0 1 7.5 2.7c0 5.6-7.5 10.2-7.5 10.2z"/></svg>`;

async function loadPeople() {
  try {
    const [list, bands] = await Promise.all([api("/api/people"), api("/api/bands").catch(() => [])]);
    S.peopleList = list;
    S.people = Object.fromEntries(S.peopleList.map((p) => [pkey(p.name), p]));
    S.bandsById = Object.fromEntries(bands.map((b) => [b.id, b]));
  } catch (e) { /* the page works without colours */ }
}
async function loadHearts() {
  try { const h = await api("/api/hearts"); S.hearts = { mine: new Set(h.mine), counts: h.counts }; } catch (e) { /* no hearts shown */ }
}
async function toggleHeart(folder) {
  const r = await post("/api/hearts", { folder });
  r.on ? S.hearts.mine.add(r.key) : S.hearts.mine.delete(r.key);
  S.hearts.counts[r.key] = r.count;
  return r;
}
const heartHTML = (s) => {
  const n = S.hearts.counts[s.key] || 0;
  return `<button class="heart${S.hearts.mine.has(s.key) ? " on" : ""}" data-heart="${esc(s.folder)}" aria-label="Favourite">${HEART}${n ? `<span>${n}</span>` : ""}</button>`;
};

// desktop alerts work where the browser allows them (this PC; phones on plain Wi-Fi addresses don't)
const canNotify = () => "Notification" in window && window.isSecureContext;
function notify(title, body) {
  try { if (canNotify() && Notification.permission === "granted" && document.hidden) new Notification(title, { body, icon: "/static/icon-192.png" }); }
  catch (e) { /* no alert */ }
}

// something has just happened (the activity log): tell this person if it matters to them
function announce(e) {
  const mine = pkey(e.who) === pkey(S.me.who), forMe = e.for && pkey(e.for) === pkey(S.me.who);
  if (e.kind === "ready") {
    if (mine) { confetti(); toast(`Your song is ready: ${e.title}`); notify("Your song is ready", e.title); }
    else toast(`${e.who}'s song is ready: ${e.title}`);
  } else if (e.kind === "published" && forMe) {
    confetti(); toast(`${e.title} is in Quickplay. It reaches the Deck on the next sync.`); notify("Your song is live", e.title);
  } else if (e.kind === "failed") {
    if (mine) toast(`${e.title} couldn't be charted`);
  } else if (!mine) toast(`${e.who} ${e.text}`);
}

async function socialTick(st) {
  try {
    if (st.social !== S.socialRev) {
      const first = S.socialRev < 0;
      S.socialRev = st.social;
      if (!first && !S.me.owner) api("/api/me").then((m) => { const was = !!S.me.visiting; S.me = m; if (was !== !!m.visiting) { applyMyTheme(); render(); } }).catch(() => {});
      loadPeople().then(() => {
        if (first) return;
        const typing = document.activeElement && document.activeElement.matches("input, textarea, select");
        if (view() === "party") renderParty(true);
        else if (["profile", "band", "gig"].includes(view()) && !typing && !$(".modal")) render();
      });
    }
    if (S.actId < 0) { S.actId = st.activity; return; }  // the first look: nothing is news yet
    if (st.activity > S.actId) {
      const after = S.actId;
      S.actId = st.activity;
      (await api("/api/activity?" + qs({ after }))).events.forEach(announce);
      renderNav();
    }
  } catch (e) { /* next tick */ }
}

// ---------- party: tonight's setlist, bands, gigs, people, invite ----------
let partyTab = "people";

async function renderParty(keep = false) {
  if (!keep || !$("#pbody")) {
    if (partyTab === "invite") partyTab = "people";  // the Invite tab is now a button on People
    page("Friends", "Who's who, bands, gigs and tonight's setlist.",
      `<div class="tabs" style="margin-bottom:14px">${[["people", "People"], ["bands", "Bands"], ["gigs", "Gigs"], ["setlist", "Setlist"]].map(([k, l]) =>
        `<button class="${partyTab === k ? "on" : ""}" data-ptab="${k}">${l}</button>`).join("")}</div>
      <div id="pbody"><div class="empty"><span class="spinner"></span></div></div>`);
    $$("[data-ptab]").forEach((b) => b.onclick = () => { partyTab = b.dataset.ptab; renderParty(); });
  }
  const tab = partyTab;
  let html;
  try { html = await { setlist: setlistHTML, bands: bandsHTML, gigs: gigsHTML, people: peopleHTML }[tab](); }
  catch (e) { html = `<p class="chip red">${esc(e.message)}</p>`; }
  const body = $("#pbody");
  if (!body || view() !== "party" || tab !== partyTab) return;
  body.innerHTML = html;
  ({ setlist: wireSetlist, bands: wireBands, gigs: wireGigs, people: wirePeople })[tab](body);
}

async function setlistHTML() {
  const songs = (await api("/api/setlist")).songs, done = songs.filter((s) => s.played).length;
  const mine = (s) => owner() || pkey(s.by) === pkey(S.me.who);
  return `<div class="row spread wrap" style="margin-bottom:12px;gap:10px">
      <b>${songs.length ? `${done} of ${songs.length} played` : "Tonight's setlist"}</b>
      <div class="row wrap" style="gap:8px"><button class="btn small" data-go="live">Add songs</button>
        ${owner() && done ? `<button class="btn small" data-clear="played">Clear played</button>` : ""}
        ${owner() && songs.length ? `<button class="btn small danger" data-clear="all">Clear all</button>` : ""}</div></div>
    <div class="card">${songs.length ? songs.map((s, i) => `<div class="item setrow${s.played ? " played" : ""}">
        <span class="setno">${i + 1}</span>
        ${s.has_cover ? `<img class="setcover" src="/api/cover?${qs({ folder: s.folder, w: 120 })}" alt="" loading="lazy">` : `<span class="setcover ph">${esc(initials(s.title))}</span>`}
        <div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title)}</div><div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div>
          <div style="margin-top:5px"><span class="chip by link" style="color:${s.color};border-color:${s.color}66;background:${s.color}1f" data-user="${esc(s.by)}">from ${esc(s.by)}</span>${s.here ? "" : ` <span class="chip red">No longer in Quickplay</span>`}</div></div>
        <div class="row wrap setbtns">
          ${owner() ? `<button class="btn small" data-move="-1" data-key="${esc(s.key)}" aria-label="Move up" ${i ? "" : "disabled"}>&#8593;</button><button class="btn small" data-move="1" data-key="${esc(s.key)}" aria-label="Move down" ${i < songs.length - 1 ? "" : "disabled"}>&#8595;</button>` : ""}
          <button class="btn small${s.played ? " primary" : ""}" data-played="${s.played ? "" : "1"}" data-key="${esc(s.key)}">${s.played ? "Played" : "Mark played"}</button>
          ${mine(s) ? `<button class="btn small danger" data-remove="1" data-key="${esc(s.key)}" aria-label="Take off the setlist">&#10005;</button>` : ""}</div></div>`).join("")
      : `<div class="empty">Nothing on tonight's setlist yet.<br>Open a song in Quickplay and tap <b>+ Tonight's setlist</b>.</div>`}</div>
    <p class="faint">Everyone sees this list and can add to it. It lives here in RockWizard, not in the game's own menus.</p>`;
}
function wireSetlist(body) {
  const send = async (b) => { try { await post("/api/setlist/update", b); } catch (e) { toast(e.message); } renderParty(true); };
  $$("[data-played]", body).forEach((b) => b.onclick = () => send({ key: b.dataset.key, played: !!b.dataset.played }));
  $$("[data-move]", body).forEach((b) => b.onclick = () => send({ key: b.dataset.key, move: Number(b.dataset.move) }));
  $$("[data-remove]", body).forEach((b) => b.onclick = () => send({ key: b.dataset.key, remove: true }));
  $$("[data-clear]", body).forEach((b) => b.onclick = () => {
    if (confirm(b.dataset.clear === "all" ? "Clear the whole setlist?" : "Take the played songs off the setlist?")) send({ clear: b.dataset.clear });
  });
}

async function peopleHTML() {
  const [, f] = await Promise.all([loadPeople(), api("/api/fame")]);
  const list = S.peopleList || [], shamed = list.filter((p) => p.shame.gate).sort((a, b) => b.shame.gate - a.shame.gate);
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const h = owner() ? await api("/api/hub").catch(() => null) : null;
  return `${owner() ? `<div class="row spread wrap" style="gap:10px;margin-bottom:12px"><span class="faint">Tap someone for their page, phones and card.</span>
      <div class="row wrap" style="gap:8px"><button class="btn small primary" id="inviteany">Invite someone</button>${h ? `<button class="btn small" id="hubjoin">Join someone's</button>` : ""}
      <label class="btn small" title="Someone with a RockWizard of their own sent you their card file">Add a card file<input type="file" id="cardadd" accept=".json,application/json" hidden></label></div></div>
      ${h && h.pending.length ? `<div class="card">${h.pending.map((x) => `<div class="item"><div class="grow"><b>${esc(x.name)}</b>${x.handle ? ` <span class="faint">@${esc(x.handle)}</span>` : ""} linked up with you
        <div class="faint">Who are they here?</div></div><button class="btn small primary" data-pend="${esc(x.id)}" data-pendname="${esc(x.name)}">Choose</button></div>`).join("")}</div>` : ""}` : ""}
    ${fameHTML(f)}
    <div class="people">${list.map((p) => `<div class="card person link" data-user="${esc(p.name)}">${avatar(p.name, p.color, "big" + (p.online ? " on" : ""), false)}
      <div class="grow" style="min-width:0"><div class="ellipsis"><b>${esc(p.name)}</b>${p.me ? ` <span class="faint">(you)</span>` : ""}${p.owner ? ` <span class="chip accent">Host</span>` : ""}${p.guest ? ` <span class="chip" title="Has a RockWizard of their own">Guest</span>` : ""}</div>
        ${crownsHTML(p.crowns)}
        <div class="faint">${p.online ? "Here now" : p.last ? `Last here ${since(p.last)}` : "Not seen yet"}</div>
        <div style="margin-top:6px">${plural(p.added, "song")} added${p.hearts ? ` · ${plural(p.hearts, "favourite")}` : ""}</div>
        ${p.top_artist ? `<div class="faint ellipsis">Most added: ${esc(p.top_artist)} (${p.top_count})</div>` : ""}</div></div>`).join("")}</div>
    ${shamed.length ? `<div class="card"><h2>Hall of shame</h2>
      <p class="faint" style="margin-top:0">How it went at the Taylor Swift checkpoint.</p>
      ${shamed.map((p, i) => `<div class="item">${avatar(p.name, p.color)}<div class="grow"><b>${esc(p.name)}</b>${i ? "" : ` <span class="chip yellow">Most stopped</span>`}
        <div class="faint">Stopped ${plural(p.shame.gate, "time")} · failed the quiz ${p.shame.fail} · too slow ${p.shame.timeout} · got through ${p.shame.pass}</div></div></div>`).join("")}</div>` : ""}`;
}
function wirePeople(body) {  // the person cards are links (data-user)
  const inp = $("#cardadd", body);
  if (inp) inp.onchange = async () => { const f = inp.files[0]; inp.value = ""; if (f && await addGuestFromFile(f)) renderParty(true); };
  const iv = $("#inviteany", body); if (iv) iv.onclick = () => inviteChooser();
  const jn = $("#hubjoin", body); if (jn) jn.onclick = () => joinSomeone();
  $$("[data-pend]", body).forEach((b) => b.onclick = async () => { if (await placePending({ id: b.dataset.pend, name: b.dataset.pendname })) renderParty(true); });
}

// ---------- Wall of Fame: the best average on each instrument ----------
const CROWN = `<svg class="crown" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 18L2 7l5.5 4.5L12 4l4.5 7.5L22 7l-1 11z" fill="#facc15" stroke="#b45309" stroke-width="1.2" stroke-linejoin="round"/><rect x="3" y="19" width="18" height="2.5" rx="1" fill="#facc15"/></svg>`;
const crownsHTML = (insts) => (insts || []).length ? `<div class="row wrap" style="gap:6px;margin-top:4px">${insts.map((i) =>
  `<span class="chip gold" title="Best ${i} average here">${CROWN} Top ${i}</span>`).join("")}</div>` : "";
function fameHTML(f) {
  const insts = INSTS.filter((i) => (f.fame[i] || []).length);
  const row = (r, i) => `<div class="item famerow${i === 0 && r.ok ? " first" : ""} link" data-user="${esc(r.name)}">
      <span class="setno">${r.ok ? i + 1 : ""}</span>${avatar(r.name, colorOf(r.name))}
      <div class="grow" style="min-width:0"><b class="ellipsis">${esc(r.name)}</b>${i === 0 && r.ok ? ` ${CROWN}` : ""}
        <div class="faint">${r.ok ? plural(r.songs, "song") : `${plural(r.songs, "song")} · ${f.min - r.songs} more to get ranked`}</div></div>
      <div class="pctcol"><b style="color:${pctColor(r.avg)}">${pctTxt(r.avg)}</b>${pctBar(r.avg)}</div></div>`;
  return `<div class="card"><h2>Wall of Fame</h2>
    <p class="faint" style="margin-top:0">The best average on each instrument, over everyone's YARG bests (${f.min} songs to get ranked). First place wears the crown on their profile.</p>
    ${insts.length ? `<div class="fame">${insts.map((i) => `<div><h3>${cap(i)}</h3>${f.fame[i].slice(0, 3).map(row).join("")}</div>`).join("")}</div>`
      : `<div class="empty">No scores yet. Play in YARG and the best averages show up here.</div>`}</div>`;
}

// ---------- avatars: built from parts and drawn here (the server keeps only the choices), or a photo ----------
const INK = "#2a1d17";
const shade = (hex, f) => { const n = parseInt(hex.slice(1), 16); const c = (v) => Math.round(v * (1 - f)).toString(16).padStart(2, "0"); return `#${c(n >> 16)}${c((n >> 8) & 255)}${c(n & 255)}`; };
const starPts = (cx, cy, r, n = 5, inner = 0.45) => Array.from({ length: n * 2 }, (_, i) => {
  const a = Math.PI * i / n - Math.PI / 2, rr = i % 2 ? r * inner : r;
  return `${(cx + rr * Math.cos(a)).toFixed(1)},${(cy + rr * Math.sin(a)).toFixed(1)}`;
}).join(" ");
const heartAt = (cx, cy, s, fill) => `<path d="M${cx} ${cy + s}l${-s * 1.1} ${-s * 1.1}a${s * .62} ${s * .62} 0 0 1 ${s * 1.1} ${-s * .9}a${s * .62} ${s * .62} 0 0 1 ${s * 1.1} ${s * .9}z" fill="${fill}"/>`;

function merchArt(id) {  // a band's logo on a band tee
  const b = (S.bandsById || {})[id];
  if (!b) return "";
  return b.image ? `<image href="/api/bands/${encodeURIComponent(b.id)}/image?v=${b.image}" x="21.5" y="51.5" width="21" height="21" preserveAspectRatio="xMidYMid meet"/>`
    : logoSVG(b).replace('<svg viewBox="0 0 160 160"', '<svg x="21" y="51" width="22" height="22" viewBox="0 0 160 160"');
}
function avatarSVG(a) {
  const sk = a.skin, hc = a.hair_color, tc = a.top_color || "#1f2937", fh = a.hair === "none" ? "#3a2a20" : hc;
  const line = (w = 2) => `fill="none" stroke="${INK}" stroke-width="${w}" stroke-linecap="round"`;
  const earX = { wide: 13.8, long: 18.3, oval: 17.2 }[a.face] || 16.3;
  const top = `<path d="M15 30c0-12 7-17 17-17s17 5 17 17c-4-6-10-9-17-9s-13 3-17 9z" fill="${hc}"/>`;
  const W = `fill="#fff" opacity=".16"`;
  const pattern = { rays: Array.from({ length: 12 }, (_, i) => { const a1 = i * Math.PI / 6, a2 = a1 + Math.PI / 12, p = (t) => `${(32 + 60 * Math.cos(t)).toFixed(1)},${(32 + 60 * Math.sin(t)).toFixed(1)}`; return `<polygon points="32,32 ${p(a1)} ${p(a2)}" ${W}/>`; }).join(""),
    dots: Array.from({ length: 64 }, (_, i) => `<circle cx="${(i % 8) * 8 + 4}" cy="${Math.floor(i / 8) * 8 + 4}" r="1.5" ${W}/>`).join(""),
    stripes: `<path d="${Array.from({ length: 12 }, (_, i) => `M${i * 12 - 64} 64L${i * 12} 0`).join("")}" stroke="#fff" stroke-width="4" opacity=".14"/>`,
    stars: [[10, 12, 3.4], [54, 10, 2.6], [8, 44, 2.4], [56, 40, 3.2], [20, 4, 2]].map(([x, y, r]) => `<polygon points="${starPts(x, y, r)}" fill="#fff" opacity=".45"/>`).join("") }[a.pattern] || "";
  const back = { long: `<path d="M13 32c0-14 8-20 19-20s19 6 19 20v20H13z" fill="${hc}"/>`, bun: `<circle cx="32" cy="11" r="7" fill="${hc}"/>`,
    afro: `<circle cx="32" cy="25" r="22" fill="${hc}"/>`, ponytail: `<path d="M45 18c9 1 13 10 10 24c-2 5-4 8-6 9c1-8 0-14-6-19z" fill="${hc}"/>`,
    pigtails: `<circle cx="11" cy="36" r="6.5" fill="${hc}"/><circle cx="53" cy="36" r="6.5" fill="${hc}"/>`,
    dreads: [13, 17.5, 42.5, 47].map((x) => `<rect x="${x}" y="20" width="4.5" height="30" rx="2.2" fill="${hc}"/>`).join("") }[a.hair] || "";
  const body = `<path d="M6 66c2-11 13-16 26-16s24 5 26 16z"`, neckline = `<path d="M26.5 50.6q5.5 5 11 0z" fill="${sk}"/>`;
  const shirt = { tee: `${body} fill="${tc}"/>${neckline}`,
    hoodie: `${body} fill="${tc}"/><path d="M18 53c3-5 8-7 14-7s11 2 14 7c-4-2-9-3-14-3s-10 1-14 3z" fill="${shade(tc, .3)}"/><path d="M29 55v6M35 55v6" stroke="#fff" stroke-width="1.2" opacity=".8"/>`,
    jacket: `${body} fill="${tc}"/>${neckline}<path d="M6 66c2-11 13-16 22-16l2 16z" fill="#18181b"/><path d="M58 66c-2-11-13-16-22-16l-2 16z" fill="#18181b"/>`,
    tank: `${body} fill="${shade(sk, .06)}"/><path d="M21 66c0-7 2-12 4-15h14c2 3 4 8 4 15z" fill="${tc}"/><path d="M27 51q5 4 10 0z" fill="${sk}"/>`,
    bandtee: `${body} fill="${tc}"/>${neckline}<path d="M34 54l-5 6h3.5l-2 5.5 6-7.5h-3.5l2.5-4z" fill="#fde047"/>`,
    collar: `${body} fill="${tc}"/>${neckline}<path d="M25 50l7 5-3 3zM39 50l-7 5 3 3z" fill="#fff"/>`,
    merch: `${body} fill="${tc}"/>${neckline}${merchArt(a.band)}` }[a.top || "tee"] || "";
  const face = { round: `<circle cx="32" cy="33" r="16" fill="${sk}"/>`, square: `<rect x="16" y="17" width="32" height="32" rx="9" fill="${sk}"/>`,
    long: `<ellipse cx="32" cy="34" rx="14" ry="18" fill="${sk}"/>`, oval: `<ellipse cx="32" cy="33" rx="15" ry="17" fill="${sk}"/>`,
    wide: `<ellipse cx="32" cy="34" rx="18.5" ry="15" fill="${sk}"/>` }[a.face] || "";
  const ears = `<circle cx="${earX}" cy="34" r="3.2" fill="${sk}"/><circle cx="${64 - earX}" cy="34" r="3.2" fill="${sk}"/>`;
  const onFace = { freckles: [[22, 37], [24, 38.6], [21, 39.6], [42, 37], [40, 38.6], [43, 39.6]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r=".75" fill="#8b5a3b" opacity=".75"/>`).join(""),
    blush: `<ellipse cx="22" cy="38.5" rx="3" ry="1.8" fill="#f472b6" opacity=".45"/><ellipse cx="42" cy="38.5" rx="3" ry="1.8" fill="#f472b6" opacity=".45"/>`,
    facepaint: `<polygon points="${starPts(41.5, 38.5, 3)}" fill="#ec4899"/>`,
    scar: `<path d="M23 27.5l5 9M23.6 30.3l3-1.2M25.1 33l3-1.2" stroke="#b91c1c" stroke-width="1.1" opacity=".8" fill="none"/>` }[a.extra] || "";
  const chin = { stubble: `<path d="M18 37c1.5 9 7.5 14 14 14s12.5-5 14-14c-3 4-8 6-14 6s-11-2-14-6z" fill="${fh}" opacity=".3"/>`,
    goatee: `<path d="M29 45.5h6c0 3-1 6.5-3 6.5s-3-3.5-3-6.5z" fill="${fh}"/>`,
    beard: `<path d="M17 33c0 11 7 19 15 19s15-8 15-19c-2 3-4 5-6 6c-2-2-5-3-9-3s-7 1-9 3c-2-1-4-3-6-6z" fill="${fh}"/>` }[a.facial_hair] || "";
  const smile = `<path d="M27 40q5 5 10 0" ${line()}/>`, grin = `<path d="M26 39h12a6 6 0 0 1-12 0z" fill="#fff" stroke="${INK}" stroke-width="1.6" stroke-linejoin="round"/>`;
  const mouth = { smile, grin, open: `<ellipse cx="32" cy="42" rx="3.2" ry="4" fill="${INK}"/>`, flat: `<path d="M27 42h10" ${line()}/>`,
    tongue: `<ellipse cx="33.5" cy="43.2" rx="2.4" ry="2.8" fill="#ff6b8a"/>${smile}`,
    teeth: `${grin}<path d="M26.5 41.3h11M30 39v4.6M34 39v4.6" stroke="${INK}" stroke-width=".9"/>`,
    smirk: `<path d="M27.5 41.5q5 2 9.5-2.5" ${line()}/>`, o: `<circle cx="32" cy="42" r="2.6" ${line()}/>`,
    fangs: `<path d="M28.4 42l1.1 2.8 1.1-2.2M33.4 42.6l1.1 2.2 1.1-2.8" fill="#fff" stroke="${INK}" stroke-width=".6"/>${smile}`,
    sad: `<path d="M27 43.5q5-5 10 0" ${line()}/>` }[a.mouth] || "";
  const tache = a.facial_hair === "moustache" ? `<path d="M25 39.5c3-3.5 5-2.5 7-1.2c2-1.3 4-2.3 7 1.2c-3 1-5 .8-7-.3c-2 1.1-4 1.3-7 .3z" fill="${fh}"/>` : "";
  const dots = `<circle cx="26" cy="32" r="2.2" fill="${INK}"/><circle cx="38" cy="32" r="2.2" fill="${INK}"/>`;
  const eyes = { dots, happy: `<path d="M23.5 33q2.5-3.5 5 0M35.5 33q2.5-3.5 5 0" ${line()}/>`,
    wink: `<circle cx="26" cy="32" r="2.2" fill="${INK}"/><path d="M35.5 32.5h5" ${line()}/>`,
    big: `<circle cx="26" cy="32" r="4" fill="#fff"/><circle cx="38" cy="32" r="4" fill="#fff"/><circle cx="26.8" cy="32.5" r="2" fill="${INK}"/><circle cx="38.8" cy="32.5" r="2" fill="${INK}"/>`,
    sleepy: `<path d="M23.5 32q2.5 2 5 0M35.5 32q2.5 2 5 0" ${line()}/>`,
    stars: `<polygon points="${starPts(26, 32, 3.4)}" fill="${INK}"/><polygon points="${starPts(38, 32, 3.4)}" fill="${INK}"/>`,
    hearts: heartAt(26, 31.5, 2.4, "#e11d48") + heartAt(38, 31.5, 2.4, "#e11d48"),
    angry: `<circle cx="26" cy="33" r="2" fill="${INK}"/><circle cx="38" cy="33" r="2" fill="${INK}"/><path d="M23 29.5l6 2M41 29.5l-6 2" ${line(1.6)}/>`,
    lashes: `${dots}<path d="M23.4 30.4l-1.6-1.4M25.2 29.6l-.5-1.9M40.6 30.4l1.6-1.4M38.8 29.6l.5-1.9" ${line(1.1)}/>`,
    dizzy: `<path d="M24 30l4 4M28 30l-4 4M36 30l4 4M40 30l-4 4" ${line(1.7)}/>` }[a.eyes] || "";
  const brows = { flat: `<path d="M23 26.5h6M35 26.5h6" ${line(1.8)}/>`, raised: `<path d="M23 26.5q3-3 6-1.2M35 25.3q3-1.8 6 1.2" ${line(1.8)}/>`,
    angry: `<path d="M23 25l6 2.2M41 25l-6 2.2" ${line(1.8)}/>`, thick: `<path d="M23 26.3h6M35 26.3h6" ${line(3.2)}/>` }[a.brows] || "";
  const front = { short: top, long: top, bun: top, ponytail: top, pigtails: top, dreads: top,
    buzz: `<path d="M16.5 28c0-9 7-13.5 15.5-13.5S47.5 19 47.5 28c-4-4-9.5-6-15.5-6s-11.5 2-15.5 6z" fill="${hc}" opacity=".9"/>`,
    afro: `<path d="M13 31c0-14 8-21 19-21s19 7 19 21c-4-6-11-9-19-9s-15 3-19 9z" fill="${hc}"/>`,
    spiky: `<path d="M15 30l2-14 5 6 4-11 6 9 6-9 4 11 5-6 2 14c-5-6-10-8-17-8s-12 2-17 8z" fill="${hc}"/>`,
    mohawk: `<path d="M28 23V7c0-2 8-2 8 0v16z" fill="${hc}"/>`,
    curly: [16, 22, 28, 34, 40, 46].map((x, i) => `<circle cx="${x + 1}" cy="${i % 2 ? 16 : 20}" r="6.5" fill="${hc}"/>`).join(""),
    side: `<path d="M15 31c0-13 7-18 17-18s17 5 17 14c-9-3-19-1-26 8c-3 0-6-2-8-4z" fill="${hc}"/>`,
    emo: `<path d="M15 30c0-12 7-17 17-17s17 5 17 15c-5-3-10-4-15-3c-4 3-8 8-10 14c-3-3-6-6-9-9z" fill="${hc}"/>` }[a.hair] || "";
  const bridge = `<path d="M30.6 32h2.8" stroke="#111" stroke-width="1.4"/>`;
  const glasses = { shades: `<g fill="#111"><rect x="21" y="28.5" width="10" height="7" rx="2.5"/><rect x="33" y="28.5" width="10" height="7" rx="2.5"/></g><path d="M31 31h2M17 30l4 .5M47 30l-4 .5" stroke="#111" stroke-width="1.6"/>`,
    round: `<g fill="none" stroke="#111" stroke-width="1.6"><circle cx="26" cy="32" r="4.6"/><circle cx="38" cy="32" r="4.6"/><path d="M30.6 32h2.8M21.4 31.5l-4-1M42.6 31.5l4-1"/></g>`,
    stars: `<polygon points="${starPts(26, 32, 5.4, 5, .5)}" fill="#facc15" stroke="#b45309" stroke-width=".8"/><polygon points="${starPts(38, 32, 5.4, 5, .5)}" fill="#facc15" stroke="#b45309" stroke-width=".8"/>${bridge}`,
    hearts: heartAt(26, 32, 3.6, "#ec4899") + heartAt(38, 32, 3.6, "#ec4899") + bridge,
    visor: `<rect x="17" y="28" width="30" height="7.5" rx="3.75" fill="#22d3ee" opacity=".8"/><rect x="19" y="29" width="10" height="2" rx="1" fill="#fff" opacity=".6"/>`,
    eyepatch: `<path d="M17 25.5L47 29" stroke="#111" stroke-width="1.4"/><ellipse cx="38" cy="32" rx="5" ry="4.4" fill="#111"/>` }[a.glasses] || "";
  const hat = { beanie: `<path d="M15 26c0-11 7-16 17-16s17 5 17 16z" fill="#3b82f6"/><rect x="14" y="23" width="36" height="5" rx="2.5" fill="#2563eb"/><circle cx="32" cy="9" r="3.5" fill="#f8fafc"/>`,
    cap: `<path d="M15.5 27c0-10.5 7-15.5 16.5-15.5s16.5 5 16.5 15.5z" fill="#ef4444"/><path d="M31 25h22c0 3-3 4.5-6 4.5H31z" fill="#b91c1c"/><circle cx="32" cy="11.8" r="1.6" fill="#b91c1c"/>`,
    cowboy: `<ellipse cx="32" cy="22" rx="25" ry="4.5" fill="#92400e"/><path d="M21 22c0-9 3-14 6-14c2 0 3 2 5 2s3-2 5-2c3 0 6 5 6 14z" fill="#a16207"/><rect x="21" y="18" width="22" height="3" fill="#78350f"/>`,
    crown: `<path d="M21 15l2-10 5 6 4-8 4 8 5-6 2 10z" fill="#facc15" stroke="#b45309" stroke-width="1" stroke-linejoin="round"/>`,
    horns: `<path d="M19 22c-5-3-7-9-5-15c2 4 5 6 9 8z" fill="#dc2626"/><path d="M45 22c5-3 7-9 5-15c-2 4-5 6-9 8z" fill="#dc2626"/>`,
    halo: `<ellipse cx="32" cy="8" rx="12" ry="3.2" fill="none" stroke="#fde047" stroke-width="2.6"/>`,
    headband: `<rect x="15" y="21" width="34" height="5" rx="2.5" fill="#ef4444"/>`,
    headphones: `<path d="M14 35v-5a18 18 0 0 1 36 0v5" fill="none" stroke="#222" stroke-width="3.5"/><rect x="10.5" y="29" width="7" height="12" rx="3" fill="#ef4444"/><rect x="46.5" y="29" width="7" height="12" rx="3" fill="#ef4444"/>`,
    tophat: `<rect x="22" y="1" width="20" height="19" rx="2" fill="#111"/><rect x="15" y="18.5" width="34" height="4" rx="2" fill="#111"/><rect x="22" y="14" width="20" height="3.2" fill="#dc2626"/>`,
    wizard: `<path d="M32 -1l13 23H19z" fill="#6d28d9"/><ellipse cx="32" cy="22" rx="19" ry="3.6" fill="#5b21b6"/><polygon points="${starPts(30, 11, 2.6)}" fill="#fde047"/><polygon points="${starPts(36, 17, 1.8)}" fill="#fde047"/>` }[a.hat] || "";
  const bling = { earrings: `<circle cx="${earX}" cy="38.6" r="1.6" fill="#facc15"/><circle cx="${64 - earX}" cy="38.6" r="1.6" fill="#facc15"/>`,
    nosering: `<circle cx="33.6" cy="37.6" r="1.6" fill="none" stroke="#facc15" stroke-width="1"/>`,
    chain: `<path d="M23 52q9 7 18 0" fill="none" stroke="#facc15" stroke-width="1.6" stroke-dasharray="1.6 1"/><circle cx="32" cy="56.6" r="1.8" fill="#facc15"/>` }[a.extra] || "";
  return `<svg viewBox="0 0 64 64" aria-hidden="true">${pattern}${back}<rect x="27" y="42" width="10" height="12" fill="${sk}"/>${shirt}${ears}${face}${onFace}${chin}${mouth}${tache}${eyes}${brows}${front}${glasses}${hat}${bling}</svg>`;
}
const OPTIONAL_PARTS = ["facial_hair", "glasses", "hat", "extra", "pattern"];
const pickOne = (xs) => xs[Math.floor(Math.random() * xs.length)];
const randomAvatar = () => Object.fromEntries(Object.entries(S.me.avatar_parts || {}).map(([k, opts]) =>
  [k, OPTIONAL_PARTS.includes(k) && Math.random() < .55 ? "none" : pickOne(opts)]));
const AV_TABS = [["face", "Face", ["face", "skin", "eyes", "brows", "mouth", "facial_hair", "extra"]], ["hair", "Hair & hats", ["hair", "hair_color", "hat"]],
  ["style", "Style", ["glasses", "top", "top_color", "band", "pattern", "bg"]], ["photo", "Photo", []]];
const PART_LABEL = { face: "Face shape", skin: "Skin", hair: "Hair", hair_color: "Hair colour", brows: "Eyebrows", eyes: "Eyes", mouth: "Mouth",
  facial_hair: "Facial hair", glasses: "Glasses", hat: "Hat", top: "Top", top_color: "Top colour", extra: "Extras", pattern: "Background pattern", bg: "Background colour",
  band: "Band tee: whose logo is on your shirt" };
const SWATCH_PARTS = ["skin", "hair_color", "top_color"];
const photoURL = (name, v) => `/api/avatar/photo?${qs({ name, v })}`;

// the avatar builder: the preview stays at the top while the parts scroll underneath
function editAvatar(after) {
  const parts = S.me.avatar_parts || {};
  let cur = { ...randomAvatar(), ...(avatarOf(S.me.who) || {}) }, bg = S.me.color || (S.me.colors || [])[0];
  let tab = S.me.photo ? "photo" : "face", busy = false;
  const scrim = document.createElement("div"); scrim.className = "scrim";
  const m = document.createElement("div"); m.className = "modal card avmodal";
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close;
  const opt = (k, v) => SWATCH_PARTS.includes(k)
    ? `<button class="swatch${cur[k] === v ? " on" : ""}" data-part="${k}" data-v="${v}" style="background:${v}" aria-label="${PART_LABEL[k]}"></button>`
    : `<button class="avopt${cur[k] === v ? " on" : ""}" data-part="${k}" data-v="${v}" title="${esc(v)}"><span class="avatar art" style="background:${bg}">${avatarSVG({ ...cur, ...(k === "eyes" || k === "brows" ? { glasses: "none" } : {}), [k]: v })}</span></button>`;
  const bandSection = () => { const bands = Object.values(S.bandsById || {});
    return `<div class="avsec"><div class="faint">${PART_LABEL.band}</div>${bands.length ? `<div class="swatches">${bands.map((b) =>
      `<button class="logoopt${cur.band === b.id && cur.top === "merch" ? " on" : ""}" data-avband="${esc(b.id)}" title="${esc(b.name)}"><span class="bandlogo">${bandArt(b)}</span></button>`).join("")}</div>`
      : `<div class="faint">No bands yet.</div>`}</div>`; };
  const section = (k) => k === "band" ? bandSection() : k === "bg"
    ? `<div class="avsec"><div class="faint">${PART_LABEL.bg}</div><div class="swatches">${(S.me.colors || []).map((c) =>
        `<button class="swatch${c === bg ? " on" : ""}" data-bg="${c}" style="background:${c}" aria-label="Background colour"></button>`).join("")}</div></div>`
    : `<div class="avsec"><div class="faint">${PART_LABEL[k] || k}</div><div class="swatches">${(parts[k] || []).map((v) => opt(k, v)).join("")}</div></div>`;
  const photoBody = () => `<div class="avsec"><p style="margin-top:0">Use a picture instead of a built avatar. It's cropped to a square and kept on ${S.me.local ? "this" : "the host's"} PC.</p>
      <div class="row wrap" style="gap:8px"><button class="btn primary" id="avup" ${busy ? "disabled" : ""}>${busy ? "Uploading…" : S.me.photo ? "Upload a different photo" : "Upload a photo"}</button>
        ${S.me.photo ? `<button class="btn" id="avphotox">Remove photo</button>` : ""}</div>
      <input type="file" id="avfile" accept="image/*" hidden>
      ${S.me.photo ? `<p class="faint">Your photo shows everywhere your avatar does. Pick a tab above and press Save to go back to a built avatar.</p>` : ""}</div>`;
  const draw = () => {
    const keep = $(".avbody", m) ? $(".avbody", m).scrollTop : 0, sameTab = m.dataset.tab === tab;
    m.dataset.tab = tab;
    const preview = tab === "photo"
      ? (S.me.photo ? `<span class="avatar art"><img src="${photoURL(S.me.who, S.me.photo)}" alt=""></span>` : `<span class="avatar" style="background:${bg}">${esc(initials(S.me.who))}</span>`)
      : `<span class="avatar art" style="background:${bg}">${avatarSVG(cur)}</span>`;
    m.innerHTML = `<div class="avtop"><div class="row spread"><h2 style="margin:0">Your avatar</h2><button class="btn small" id="avx">Close</button></div>
        <div class="avpreview">${preview}</div>
        <div class="tabs avtabs">${AV_TABS.map(([k, l]) => `<button class="${tab === k ? "on" : ""}" data-avtab="${k}">${l}</button>`).join("")}</div></div>
      <div class="avbody">${tab === "photo" ? photoBody() : AV_TABS.find(([k]) => k === tab)[2].map(section).join("")}</div>
      <div class="avfoot">${tab === "photo" ? `<button class="btn primary" id="avdone">Done</button>` : `<button class="btn" id="avrand">Randomise</button>
        ${avatarOf(S.me.who) || S.me.photo ? `<button class="btn" id="avnone">Initials</button>` : ""}<span class="grow"></span>
        <button class="btn" id="avcancel">Cancel</button><button class="btn primary" id="avsave">Save</button>`}</div>`;
    if (sameTab) $(".avbody", m).scrollTop = keep;
    const on = (sel, fn) => { const el = $(sel, m); if (el) el.onclick = fn; };
    on("#avx", close); on("#avcancel", close); on("#avdone", () => { close(); after && after(); });
    on("#avrand", () => { cur = randomAvatar(); draw(); });
    $$("[data-avtab]", m).forEach((b) => b.onclick = () => { tab = b.dataset.avtab; draw(); });
    $$("[data-bg]", m).forEach((b) => b.onclick = () => { bg = b.dataset.bg; draw(); });
    $$("[data-part]", m).forEach((b) => b.onclick = () => { cur[b.dataset.part] = b.dataset.v; draw(); });
    $$("[data-avband]", m).forEach((b) => b.onclick = () => { cur.band = b.dataset.avband; cur.top = "merch"; draw(); });
    const save = async (avatar) => {
      try {
        const body = { avatar, photo: null };
        if (bg !== S.me.color) body.color = bg;
        S.me = await post("/api/me", body);
        await loadPeople(); close(); toast(avatar ? "Avatar saved" : "Back to your initials"); after && after();
      } catch (e) { toast(e.message); }
    };
    on("#avsave", () => save(cur));
    on("#avnone", () => save(null));
    on("#avup", () => $("#avfile", m).click());
    const file = $("#avfile", m);
    if (file) file.onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      busy = true; draw();
      try { S.me = await api("/api/me/photo", { method: "POST", body: fd }); await loadPeople(); toast("Photo saved"); }
      catch (err) { toast(err.message); }
      busy = false; draw();
    };
    on("#avphotox", async () => {
      try { S.me = await post("/api/me", { photo: null }); await loadPeople(); toast("Photo removed"); draw(); } catch (e) { toast(e.message); }
    });
  };
  draw();
  document.body.append(scrim, m);
}

// ---------- band logos: an emblem, an icon and the band's name, drawn here; or an uploaded picture ----------
let logoN = 0;
const LOGO_FONTS = {  // family, weight, capitals, letter spacing: phones fall back along each list
  block: ["Impact, 'Arial Black', 'Helvetica Neue', sans-serif", 400, true, 1], metal: ["'Old English Text MT', 'UnifrakturMaguntia', 'Times New Roman', serif", 700, false, 0],
  serif: ["Georgia, 'Times New Roman', serif", 700, true, 2], script: ["'Brush Script MT', 'Segoe Script', 'Snell Roundhand', cursive", 700, false, 0],
  mono: ["'Courier New', Courier, monospace", 700, true, 1], round: ["'Trebuchet MS', 'Arial Rounded MT Bold', 'Avenir Next', sans-serif", 700, false, 0],
  stencil: ["Stencil, 'Stencil Std', Impact, sans-serif", 400, true, 3], horror: ["Chiller, 'Papyrus', 'Bradley Hand', fantasy", 700, true, 1],
  comic: ["'Comic Sans MS', 'Chalkboard SE', 'Marker Felt', cursive", 700, false, 0], western: ["'Rockwell Extra Bold', Rockwell, 'American Typewriter', serif", 700, true, 2],
  tech: ["'OCR A Extended', Consolas, Menlo, monospace", 700, true, 3], marker: ["'Ink Free', 'Segoe Print', 'Marker Felt', cursive", 700, false, 0],
  slab: ["'Arial Black', 'Rockwell Extra Bold', 'Helvetica Neue', sans-serif", 900, true, 0],
};
const LOGO_ICONS = {  // each drawn in a 48 x 48 box: c = icon colour, bg = what's behind it
  lightning: (c) => `<path d="M28 0L6 28h14l-6 20 26-30H26l8-18z" fill="${c}"/>`,
  guitar: (c, bg) => `<path d="M34 4l10 10-4 4-3-1-11 11c2 5 1 10-3 14-5 5-14 5-19 0s-5-14 0-19c4-4 9-5 14-3l11-11-1-3z" fill="${c}"/><circle cx="15" cy="33" r="4" fill="${bg}"/>`,
  skull: (c, bg) => `<path d="M24 2C12 2 4 10 4 21c0 7 3 11 7 14v9h26v-9c4-3 7-7 7-14C44 10 36 2 24 2z" fill="${c}"/><circle cx="15" cy="22" r="5" fill="${bg}"/><circle cx="33" cy="22" r="5" fill="${bg}"/><path d="M24 28l-3 5h6zM18 38v6M24 38v6M30 38v6" fill="${bg}" stroke="${bg}" stroke-width="2"/>`,
  flame: (c) => `<path d="M24 0c3 10 14 14 14 28 0 11-7 20-14 20S10 39 10 28c0-6 3-10 6-13 0 6 3 9 6 9-3-8 0-18 2-24z" fill="${c}"/>`,
  star: (c) => `<polygon points="${starPts(24, 26, 25)}" fill="${c}"/>`,
  crown: (c) => `<path d="M2 38L5 10l11 12 8-18 8 18 11-12 3 28z" fill="${c}"/><rect x="3" y="40" width="42" height="6" rx="2" fill="${c}"/>`,
  wings: (c) => `<path d="M22 26C14 10 4 8-2 10c4 3 6 6 6 9-3 0-5 1-6 3 4 1 7 3 8 6-3 0-5 2-5 4 6 0 13-1 21-6z" fill="${c}"/><path d="M26 26c8-16 18-18 24-16-4 3-6 6-6 9 3 0 5 1 6 3-4 1-7 3-8 6 3 0 5 2 5 4-6 0-13-1-21-6z" fill="${c}"/><circle cx="24" cy="27" r="5" fill="${c}"/>`,
  drums: (c, bg) => `<path d="M4 22v15c0 4 9 7 20 7s20-3 20-7V22" fill="${c}"/><ellipse cx="24" cy="22" rx="20" ry="7" fill="${c}" stroke="${bg}" stroke-width="2"/><path d="M6 2l18 18M42 2L24 20" stroke="${c}" stroke-width="3.5" stroke-linecap="round"/>`,
  mic: (c) => `<rect x="16" y="0" width="16" height="27" rx="8" fill="${c}"/><path d="M9 20c0 9 7 15 15 15s15-6 15-15M24 35v9M15 46h18" fill="none" stroke="${c}" stroke-width="3.5" stroke-linecap="round"/>`,
  note: (c) => `<path d="M16 7l28-7v35a7 6 0 1 1-4-5.5V9L20 14v26a7 6 0 1 1-4-5.5z" fill="${c}"/>`,
  eye: (c, bg) => `<path d="M0 24C8 12 16 8 24 8s16 4 24 16c-8 12-16 16-24 16S8 36 0 24z" fill="${c}"/><circle cx="24" cy="24" r="9" fill="${bg}"/><circle cx="24" cy="24" r="4" fill="${c}"/>`,
  moon: (c) => `<path d="M32 3a22 22 0 1 0 14 35A18 18 0 1 1 32 3z" fill="${c}"/>`,
  planet: (c) => `<circle cx="24" cy="24" r="13" fill="${c}"/><ellipse cx="24" cy="24" rx="24" ry="7" fill="none" stroke="${c}" stroke-width="3" transform="rotate(-20 24 24)"/>`,
  heart: (c) => heartAt(24, 25, 17, c),
  sword: (c) => `<path d="M24 0l4 6v24h-8V6z" fill="${c}"/><rect x="11" y="29" width="26" height="5" rx="2.5" fill="${c}"/><rect x="21.5" y="34" width="5" height="9" fill="${c}"/><circle cx="24" cy="45" r="3" fill="${c}"/>`,
  cassette: (c, bg) => `<rect x="1" y="7" width="46" height="32" rx="4" fill="${c}"/><rect x="8" y="12" width="32" height="13" rx="6.5" fill="${bg}"/><circle cx="15" cy="18.5" r="3.5" fill="${c}"/><circle cx="33" cy="18.5" r="3.5" fill="${c}"/><path d="M12 39l3-7h18l3 7z" fill="${bg}"/>`,
  amp: (c, bg) => `<rect x="4" y="2" width="40" height="44" rx="4" fill="${c}"/><rect x="8" y="6" width="32" height="6" rx="1.5" fill="${bg}"/><circle cx="13" cy="9" r="1.6" fill="${c}"/><circle cx="19" cy="9" r="1.6" fill="${c}"/><circle cx="25" cy="9" r="1.6" fill="${c}"/><circle cx="24" cy="30" r="12" fill="${bg}"/><circle cx="24" cy="30" r="4" fill="${c}"/>`,
  ghost: (c, bg) => `<path d="M24 2C13 2 6 10 6 21v25l6-5 6 5 6-5 6 5 6-5 6 5V21C42 10 35 2 24 2z" fill="${c}"/><circle cx="18" cy="20" r="3.5" fill="${bg}"/><circle cx="30" cy="20" r="3.5" fill="${bg}"/>`,
  cat: (c, bg) => `<path d="M6 4l10 10h16L42 4v24c0 10-8 18-18 18S6 38 6 28z" fill="${c}"/><circle cx="17" cy="26" r="3" fill="${bg}"/><circle cx="31" cy="26" r="3" fill="${bg}"/><path d="M22 33h4l-2 3z" fill="${bg}"/>`,
  alien: (c, bg) => `<path d="M24 2C11 2 4 11 4 20c0 13 12 26 20 26s20-13 20-26C44 11 37 2 24 2z" fill="${c}"/><path d="M9 20c5 0 11 3 12 9-6 1-11-3-12-9zM39 20c-5 0-11 3-12 9 6 1 11-3 12-9z" fill="${bg}"/>`,
  horns: (c) => `<path d="M4 46C1 30 5 14 16 3c-3 13-2 24 7 33zM44 46c3-16-1-32-12-43 3 13 2 24-7 33z" fill="${c}"/>`,
  rocket: (c, bg) => `<path d="M24 0c8 6 12 16 12 28l6 8v8l-8-4H14l-8 4v-8l6-8C12 16 16 6 24 0z" fill="${c}"/><circle cx="24" cy="20" r="5" fill="${bg}"/>`,
  gem: (c, bg) => `<path d="M12 4h24l10 12-22 30L2 16z" fill="${c}"/><path d="M2 16h44M12 4l6 12 6-12 6 12 6-12M18 16l6 30 6-30" fill="none" stroke="${bg}" stroke-width="1.6" opacity=".55"/>`,
  pick: (c) => `<path d="M24 46C14 36 4 22 4 12 4 5 12 2 24 2s20 3 20 10c0 10-10 24-20 34z" fill="${c}"/>`,
  peace: (c) => `<circle cx="24" cy="24" r="20" fill="none" stroke="${c}" stroke-width="5"/><path d="M24 4v40M24 24L10 38M24 24l14 14" fill="none" stroke="${c}" stroke-width="5"/>`,
};
const OCT = Array.from({ length: 8 }, (_, i) => { const a = Math.PI / 8 + i * Math.PI / 4; return `${(80 + 66 * Math.cos(a)).toFixed(1)},${(72 + 66 * Math.sin(a)).toFixed(1)}`; }).join(" ");
const LOGO_SHAPES = {  // the emblem, about 140 across, centred near (80, 72)
  circle: `<circle cx="80" cy="72" r="62"/>`, ring: `<circle cx="80" cy="72" r="62"/>`, shield: `<path d="M80 8l58 17v38c0 37-26 62-58 76c-32-14-58-39-58-76V25z"/>`,
  hexagon: `<polygon points="80,6 138,39 138,105 80,138 22,105 22,39"/>`, diamond: `<polygon points="80,2 150,72 80,142 10,72"/>`,
  star: `<polygon points="${starPts(80, 80, 78, 5, .5)}"/>`, star6: `<polygon points="${starPts(80, 74, 72, 6, .62)}"/>`,
  banner: `<path d="M6 24h148l-14 48 14 48H6l14-48z"/>`, burst: `<polygon points="${starPts(80, 72, 72, 14, .8)}"/>`,
  pick: `<path d="M80 140C52 114 18 74 18 42 18 18 44 6 80 6s62 12 62 36c0 32-34 72-62 98z"/>`, octagon: `<polygon points="${OCT}"/>`,
  triangle: `<polygon points="80,2 154,132 6,132"/>`, coffin: `<polygon points="54,2 106,2 132,40 114,142 46,142 28,40"/>`,
  heart: `<path d="M80 142C38 114 6 84 6 48 6 24 24 8 46 8c15 0 27 8 34 20 7-12 19-20 34-20 22 0 40 16 40 40 0 36-32 66-74 94z"/>`, none: "",
};
const hashOf = (s) => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);
const LOGO_DEFAULT_PARTS = { shape: ["circle", "shield", "hexagon", "star6", "pick", "octagon"], icon: ["lightning", "skull", "flame", "star", "guitar", "crown"],
  font: ["block", "slab", "stencil", "western"], color1: ["#ef4444", "#f97316", "#8b5cf6", "#3b82f6", "#14b8a6", "#ec4899", "#111827"] };
function defaultLogo(id) {  // every band has a logo; this one stands in until someone makes theirs
  const h = hashOf(id || "band"), at = (k, n) => LOGO_DEFAULT_PARTS[k][(h >>> n) % LOGO_DEFAULT_PARTS[k].length];
  return { shape: at("shape", 1), fill: "gradient", border: "solid", backdrop: "none", icon: at("icon", 5), layout: "middle", font: at("font", 9),
    effect: "shadow", tilt: "none", color1: at("color1", 13), color2: "#facc15", text_color: "#f8fafc" };
}
const seeded = (seed) => { let x = seed || 1; return () => ((x = (x * 1103515245 + 12345) >>> 0) % 10000) / 10000; };

function logoSVG(b, logo) {
  const base = defaultLogo(b.id), L = { ...base, ...(logo || b.logo || {}) }, id = "lg" + (++logoN);
  const [family, weight, upper, spacing] = LOGO_FONTS[L.font] || LOGO_FONTS.block;
  const c1 = L.color1, c2 = L.color2, tc = L.text_color, dark = shade(c1, .45), INKD = "#0b0c18";
  const shapeEl = LOGO_SHAPES[L.shape] ?? LOGO_SHAPES.circle, hasShape = !!shapeEl;
  // what sits behind the emblem
  const rnd = seeded(hashOf(b.id || b.name));
  const backdrop = { rays: `<g opacity=".45">${Array.from({ length: 16 }, (_, i) => { const a1 = i * Math.PI / 8, a2 = a1 + Math.PI / 16, p = (t) => `${(80 + 110 * Math.cos(t)).toFixed(1)},${(72 + 110 * Math.sin(t)).toFixed(1)}`; return `<polygon points="80,72 ${p(a1)} ${p(a2)}" fill="${c2}"/>`; }).join("")}</g>`,
    glow: `<circle cx="80" cy="72" r="70" fill="${c2}" opacity=".75" filter="url(#${id}b)"/>`,
    sparkles: [[14, 20, 9], [146, 26, 7], [8, 110, 6], [150, 100, 9], [30, 150, 5], [130, 148, 6], [80, 0, 6]].map(([x, y, r]) => `<polygon points="${starPts(x, y, r, 4, .3)}" fill="${c2}"/>`).join(""),
    flames: `<g opacity=".95"><path d="M8 150c-6-30 8-46 14-62 2 16 8 20 12 26 0-22 8-40 20-52-2 22 8 30 12 40 4-14 10-24 14-30 4 6 10 16 14 30 4-10 14-18 12-40 12 12 20 30 20 52 4-6 10-10 12-26 6 16 20 32 14 62z" fill="#f97316"/><path d="M26 150c-4-18 4-28 8-36 2 10 6 12 8 16 2-14 6-24 12-30 0 14 6 18 8 24 4-10 8-16 12-20 4 4 8 10 12 20 2-6 8-10 8-24 6 6 10 16 12 30 2-4 6-6 8-16 4 8 12 18 8 36z" fill="#facc15"/></g>`,
    bolts: `<path d="M22 4L2 70h18L8 140 50 52H30L44 4z" fill="${c2}"/><path d="M138 4l20 66h-18l12 70-42-88h20L116 4z" fill="${c2}"/>`,
    wings: `<g fill="${c2}" opacity=".95"><path d="M60 60C40 30 14 22 0 26c8 6 12 12 12 18-6 0-10 2-12 6 8 2 14 6 16 12-6 0-10 4-10 8 8 0 14 2 18 6-4 2-6 6-6 10 16-2 32-8 46-22z"/><path d="M100 60c20-30 46-38 60-34-8 6-12 12-12 18 6 0 10 2 12 6-8 2-14 6-16 12 6 0 10 4 10 8-8 0-14 2-18 6 4 2 6 6 6 10-16-2-32-8-46-22z"/></g>` }[L.backdrop] || "";
  // the emblem: a fill (and texture) clipped to the shape, then its border
  const textures = { stripes: `<rect width="160" height="160" fill="url(#${id}ps)"/>`, dots: `<rect width="160" height="160" fill="url(#${id}pd)"/>`,
    checker: `<rect width="160" height="160" fill="url(#${id}pc)"/>`, grunge: `<rect width="160" height="160" filter="url(#${id}n)" opacity=".55"/>`,
    split: `<polygon points="160,0 160,160 0,160" fill="${shade(c1, .28)}"/>`,
    rays: `<g opacity=".25">${Array.from({ length: 12 }, (_, i) => { const a1 = i * Math.PI / 6, a2 = a1 + Math.PI / 12, p = (t) => `${(80 + 120 * Math.cos(t)).toFixed(1)},${(72 + 120 * Math.sin(t)).toFixed(1)}`; return `<polygon points="80,72 ${p(a1)} ${p(a2)}" fill="#fff"/>`; }).join("")}</g>` };
  const fillBase = L.fill === "gradient" ? `url(#${id}s)` : c1;
  const border = { solid: `stroke="${dark}" stroke-width="4"`, double: null, thick: `stroke="${INKD}" stroke-width="8"`,
    dashed: `stroke="${c2}" stroke-width="3.5" stroke-dasharray="9 6"`, studs: null, none: "" }[L.border] ?? `stroke="${dark}" stroke-width="4"`;
  const outline = (attrs) => shapeEl.replace("/>", ` fill="none" ${attrs} stroke-linejoin="round"/>`);
  const emblem = !hasShape ? "" : `<clipPath id="${id}c">${shapeEl}</clipPath><g clip-path="url(#${id}c)"><rect width="160" height="160" fill="${fillBase}"/>${textures[L.fill] || ""}</g>
    ${L.shape === "ring" ? `<circle cx="80" cy="72" r="50" fill="none" stroke="${c2}" stroke-width="3"/>` : ""}
    ${L.border === "double" ? outline(`stroke="${c2}" stroke-width="10"`) + outline(`stroke="${INKD}" stroke-width="4"`)
      : L.border === "studs" ? outline(`stroke="${dark}" stroke-width="4"`) + outline(`stroke="${c2}" stroke-width="5" stroke-dasharray="0 13" stroke-linecap="round"`)
      : border ? outline(border) : ""}`;
  // where the icon and the name go
  const lay = L.layout || "middle", hasIcon = L.icon !== "none" && LOGO_ICONS[L.icon];
  const iconAt = { middle: [80, 46, .9], arc: [80, 92, 1.05], ribbon: [80, 50, 1], top: [80, 92, 1.05], below: [80, 66, 1.45] }[lay] || [80, 46, .9];
  if (!b.name) { iconAt[1] = 72; iconAt[2] = 1.5; }
  const icon = hasIcon ? `<g transform="translate(${iconAt[0]} ${iconAt[1]}) scale(${iconAt[2]}) translate(-24 -24)">${LOGO_ICONS[L.icon](c2, hasShape ? c1 : INKD)}</g>` : "";
  const text = upper ? (b.name || "").toUpperCase() : (b.name || "");
  let lines = [text];
  if (lay !== "arc" && text.length > 13 && text.includes(" ")) {  // a long name on two lines, split near the middle
    const gaps = [...text.matchAll(/ /g)].map((m) => m.index), mid = gaps.reduce((x, g) => (Math.abs(g - text.length / 2) < Math.abs(x - text.length / 2) ? g : x));
    lines = [text.slice(0, mid), text.slice(mid + 1)];
  }
  const longest = Math.max(...lines.map((l) => l.length), 1), wide = upper ? .64 : .56;
  const room = lay === "ribbon" ? 138 : 150, cap = lay === "arc" ? 28 : lay === "ribbon" ? (lines.length > 1 ? 22 : 28) : lines.length > 1 ? 34 : 42;
  const fs = Math.max(lay === "arc" ? 11 : 13, Math.min(cap, room / (longest * wide + longest * spacing / 30)));
  const midY = { middle: 104, ribbon: 112, top: 34, below: 158 - fs * (lines.length > 1 ? 1.15 : .6) }[lay] ?? 104;
  const ys = lines.length > 1 ? [midY - fs * .55, midY + fs * .55] : [midY];
  const fitOf = (l, w) => (l.length * fs * wide + l.length * spacing > w ? ` textLength="${w}" lengthAdjust="spacingAndGlyphs"` : "");
  const tilt = { up: `rotate(-8 80 ${midY})`, down: `rotate(8 80 ${midY})`, italic: `translate(0 ${midY}) skewX(-14) translate(0 ${-midY})` }[L.tilt] || "";
  const font = `font-family="${family}" font-weight="${weight}" font-size="${fs.toFixed(1)}" letter-spacing="${spacing}"`;
  const t = (extra, dx = 0, dy = 0) => lay === "arc"
    ? `<text ${font} text-anchor="middle" ${extra} ${dx || dy ? `transform="translate(${dx} ${dy})"` : ""}><textPath href="#${id}a" startOffset="50%"${fitOf(text, 120)}>${esc(text)}</textPath></text>`
    : lines.map((l, i) => `<text x="${80 + dx}" y="${(ys[i] + dy).toFixed(1)}" text-anchor="middle" dominant-baseline="central" ${font}${fitOf(l, room)} ${extra}>${esc(l)}</text>`).join("");
  const drips = () => {  // paint running off the bottom of the letters
    const w = Math.min(room, longest * fs * wide), y0 = ys[ys.length - 1] + fs * .3;
    return Array.from({ length: Math.max(3, Math.round(w / 16)) }, () => { const x = 80 - w / 2 + rnd() * w, len = 5 + rnd() * 14, r = 1.6 + rnd() * 1.4;
      return `<path d="M${(x - r).toFixed(1)} ${y0.toFixed(1)}v${len.toFixed(1)}a${r.toFixed(1)} ${r.toFixed(1)} 0 0 0 ${(2 * r).toFixed(1)} 0v${(-len).toFixed(1)}z" fill="${tc}"/>`; }).join("");
  };
  const words = !text ? "" : { plain: t(`fill="${tc}"`),
    outline: t(`fill="${tc}" stroke="${INKD}" stroke-width="5" paint-order="stroke" stroke-linejoin="round"`),
    shadow: t(`fill="#000" opacity=".6"`, 3, 3) + t(`fill="${tc}" stroke="${INKD}" stroke-width="2" paint-order="stroke"`),
    glow: t(`fill="${tc}" filter="url(#${id}g)"`) + t(`fill="${tc}" stroke="${INKD}" stroke-width="1.5" paint-order="stroke"`),
    gradient: t(`fill="url(#${id}t)" stroke="${INKD}" stroke-width="3" paint-order="stroke"`),
    extrude: [5, 4, 3, 2, 1].map((d) => t(`fill="${shade(tc, .55)}" stroke="${INKD}" stroke-width="1"`, d, d)).join("") + t(`fill="${tc}" stroke="${INKD}" stroke-width="1.5" paint-order="stroke"`),
    neon: t(`fill="none" stroke="${tc}" stroke-width="5" filter="url(#${id}g)"`) + t(`fill="#fff" stroke="${tc}" stroke-width="1.6" paint-order="stroke"`),
    chrome: t(`fill="url(#${id}m)" stroke="${INKD}" stroke-width="3" paint-order="stroke" stroke-linejoin="round"`),
    fire: t(`fill="#f97316" filter="url(#${id}g)"`) + t(`fill="url(#${id}f)" stroke="#7c2d12" stroke-width="2" paint-order="stroke"`),
    drip: (lay === "arc" ? "" : drips()) + t(`fill="${tc}" stroke="${INKD}" stroke-width="1.5" paint-order="stroke"`),
    double: t(`fill="${tc}" stroke="${c2}" stroke-width="9" paint-order="stroke" stroke-linejoin="round"`) + t(`fill="${tc}" stroke="${INKD}" stroke-width="3.5" paint-order="stroke" stroke-linejoin="round"`) }[L.effect] || t(`fill="${tc}"`);
  const rh = Math.max(17, fs * (lines.length > 1 ? 1.15 : .8) + 5);  // the ribbon grows with the name on it
  const ribbon = lay === "ribbon" && text ? `<path d="M2 ${(midY - rh).toFixed(1)}h156l-11 ${rh.toFixed(1)} 11 ${rh.toFixed(1)}H2l11-${rh.toFixed(1)}z" fill="${c2}" stroke="${INKD}" stroke-width="3" stroke-linejoin="round"/>` : "";
  return `<svg viewBox="0 0 160 160" aria-hidden="true"><defs>
      <linearGradient id="${id}s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c1}"/><stop offset="1" stop-color="${dark}"/></linearGradient>
      <linearGradient id="${id}t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${tc}"/><stop offset="1" stop-color="${c2}"/></linearGradient>
      <linearGradient id="${id}m" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f8fafc"/><stop offset=".48" stop-color="#94a3b8"/><stop offset=".52" stop-color="#475569"/><stop offset="1" stop-color="#e2e8f0"/></linearGradient>
      <linearGradient id="${id}f" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#dc2626"/><stop offset=".55" stop-color="#f97316"/><stop offset="1" stop-color="#fde047"/></linearGradient>
      <pattern id="${id}ps" width="12" height="12" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="12" fill="${shade(c1, .22)}"/></pattern>
      <pattern id="${id}pd" width="10" height="10" patternUnits="userSpaceOnUse"><circle cx="5" cy="5" r="2.4" fill="${shade(c1, .3)}"/></pattern>
      <pattern id="${id}pc" width="20" height="20" patternUnits="userSpaceOnUse"><rect width="10" height="10" fill="${shade(c1, .25)}"/><rect x="10" y="10" width="10" height="10" fill="${shade(c1, .25)}"/></pattern>
      <filter id="${id}n" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" baseFrequency=".85" numOctaves="2" seed="${hashOf(b.id) % 97}"/><feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 -2.4 1.25"/></filter>
      <filter id="${id}g" x="-30%" y="-60%" width="160%" height="220%"><feGaussianBlur stdDeviation="3.5"/></filter>
      <filter id="${id}b" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="10"/></filter>
      <path id="${id}a" d="M36 ${hasShape ? 74 : 70}A44 44 0 0 1 124 ${hasShape ? 74 : 70}" fill="none"/></defs>
    ${backdrop}${emblem}${icon}${ribbon}${tilt ? `<g transform="${tilt}">${words}</g>` : words}</svg>`;
}
const bandArt = (b) => (b.image ? `<img src="/api/bands/${encodeURIComponent(b.id)}/image?v=${b.image}" alt="">` : logoSVG(b));
const LOGO_LABEL = { shape: "Shape", fill: "Fill and texture", border: "Border", backdrop: "Behind it", icon: "Icon", layout: "Where the name goes", font: "Lettering",
  effect: "Letter effect", tilt: "Tilt", color1: "Shape colour", color2: "Icon and trim colour", text_color: "Letter colour" };
const LOGO_TABS = [["emblem", "Emblem", ["shape", "fill", "border", "backdrop", "color1"]], ["icon", "Icon", ["icon", "color2"]],
  ["words", "Lettering", ["layout", "font", "effect", "tilt", "text_color"]], ["picture", "Picture", []]];
const randomLogo = () => {
  const P = S.me.logo_parts || {}, r = Object.fromEntries(Object.entries(P).map(([k, o]) => [k, pickOne(o)]));
  if (Math.random() < .5) r.backdrop = "none";  // busy enough most of the time without one
  while (r.text_color === r.color1) r.text_color = pickOne(P.text_color || ["#f8fafc"]);
  return r;
};

// the logo builder (any member): same layout as the avatar builder, with a Picture tab for an upload
function editLogo(b, after) {
  const parts = S.me.logo_parts || {};
  let cur = { ...defaultLogo(b.id), ...(b.logo || {}) }, tab = b.image ? "picture" : "emblem", busy = false, changed = false;
  const scrim = document.createElement("div"); scrim.className = "scrim";
  const m = document.createElement("div"); m.className = "modal card avmodal";
  const close = () => { scrim.remove(); m.remove(); if (changed && after) after(); };
  scrim.onclick = close;
  const draw = () => {
    const keep = $(".avbody", m) ? $(".avbody", m).scrollTop : 0, sameTab = m.dataset.tab === tab;
    m.dataset.tab = tab;
    const preview = tab === "picture" && b.image ? bandArt(b) : logoSVG(b, cur);
    const body = tab === "picture"
      ? `<div class="avsec"><p style="margin-top:0">Use a picture as the band's logo instead: a PNG with a see-through background looks best. It's kept on ${S.me.local ? "this" : "the host's"} PC.</p>
          <div class="row wrap" style="gap:8px"><button class="btn primary" id="lgup" ${busy ? "disabled" : ""}>${busy ? "Uploading…" : b.image ? "Upload a different picture" : "Upload a picture"}</button>
            ${b.image ? `<button class="btn" id="lgimgx">Remove picture</button>` : ""}</div><input type="file" id="lgfile" accept="image/*" hidden>
          ${b.image ? `<p class="faint">Pick another tab and press Save to go back to a built logo.</p>` : ""}</div>`
      : LOGO_TABS.find(([k]) => k === tab)[2].map((k) => `<div class="avsec"><div class="faint">${LOGO_LABEL[k] || k}</div><div class="swatches">${(parts[k] || []).map((v) =>
          k.includes("color") ? `<button class="swatch${cur[k] === v ? " on" : ""}" data-lp="${k}" data-v="${v}" style="background:${v}" aria-label="${LOGO_LABEL[k]}"></button>`
            : `<button class="logoopt${cur[k] === v ? " on" : ""}" data-lp="${k}" data-v="${v}" title="${esc(v)}"><span class="bandlogo">${logoSVG(b, { ...cur, [k]: v })}</span></button>`).join("")}</div></div>`).join("");
    m.innerHTML = `<div class="avtop"><div class="row spread"><h2 style="margin:0" class="ellipsis">${esc(b.name)} logo</h2><button class="btn small" id="lgx">Close</button></div>
        <div class="avpreview"><span class="bandlogo huge">${preview}</span></div>
        <div class="tabs avtabs">${LOGO_TABS.map(([k, l]) => `<button class="${tab === k ? "on" : ""}" data-lgtab="${k}">${l}</button>`).join("")}</div></div>
      <div class="avbody">${body}</div>
      <div class="avfoot">${tab === "picture" ? `<button class="btn primary" id="lgdone">Done</button>` : `<button class="btn" id="lgrand">Randomise</button>
        ${b.logo || b.image ? `<button class="btn" id="lgreset">Default</button>` : ""}<span class="grow"></span>
        <button class="btn" id="lgcancel">Cancel</button><button class="btn primary" id="lgsave">Save</button>`}</div>`;
    if (sameTab) $(".avbody", m).scrollTop = keep;
    const on = (sel, fn) => { const el = $(sel, m); if (el) el.onclick = fn; };
    on("#lgx", close); on("#lgcancel", close); on("#lgdone", () => { changed = true; close(); });
    on("#lgrand", () => { cur = randomLogo(); draw(); });
    $$("[data-lgtab]", m).forEach((x) => x.onclick = () => { tab = x.dataset.lgtab; draw(); });
    $$("[data-lp]", m).forEach((x) => x.onclick = () => { cur[x.dataset.lp] = x.dataset.v; draw(); });
    const save = async (logo) => { try { await bandOp(b.id, { op: "logo", logo }); changed = true; close(); toast("Logo saved"); } catch (e) { toast(e.message); } };
    on("#lgsave", () => save(cur));
    on("#lgreset", () => save(null));
    on("#lgup", () => $("#lgfile", m).click());
    const file = $("#lgfile", m);
    if (file) file.onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      busy = true; draw();
      try { b = await api(`/api/bands/${encodeURIComponent(b.id)}/image`, { method: "POST", body: fd }); changed = true; toast("Picture saved"); }
      catch (err) { toast(err.message); }
      busy = false; draw();
    };
    on("#lgimgx", async () => { try { b = await bandOp(b.id, { op: "image_remove" }); changed = true; toast("Picture removed"); draw(); } catch (e) { toast(e.message); } });
  };
  draw();
  document.body.append(scrim, m);
}

// ---------- random band names ----------
const BN = {
  adj: ["Electric", "Velvet", "Midnight", "Screaming", "Cosmic", "Neon", "Rusty", "Atomic", "Savage", "Silent", "Burning", "Frozen", "Hollow", "Golden",
    "Feral", "Lunar", "Toxic", "Wild", "Broken", "Crimson", "Static", "Infinite", "Psychic", "Haunted", "Turbo", "Chrome", "Sonic", "Lucky", "Mighty",
    "Dirty", "Rabid", "Analog", "Radioactive", "Sleepy", "Furious", "Glitter", "Iron", "Holographic", "Unstoppable", "Suspicious"],
  plural: ["Wizards", "Raccoons", "Pickles", "Vipers", "Ghosts", "Wolves", "Robots", "Tacos", "Lizards", "Hornets", "Comets", "Bandits", "Goblins",
    "Sharks", "Llamas", "Pirates", "Cassettes", "Thunderbirds", "Gremlins", "Unicorns", "Toasters", "Skeletons", "Moths", "Dragons", "Fuzzboxes",
    "Crows", "Possums", "Astronauts", "Vampires", "Waffles", "Cowboys", "Ninjas", "Hamsters", "Mammoths", "Satellites"],
  noun: ["Thunder", "Riot", "Mayhem", "Static", "Venom", "Chaos", "Echo", "Voltage", "Doom", "Fury", "Gravity", "Nebula", "Rumble", "Noise",
    "Smoke", "Lava", "Fuzz", "Distortion", "Tornado", "Eclipse", "Feedback", "Overdrive", "Thunderclap", "Wreckage", "Moonlight", "Avalanche"],
  place: ["Mars", "the Basement", "the Garage", "Nowhere", "Sector 7", "the Void", "Saturn", "the Swamp", "Planet X", "the Moon", "Area 51",
    "the Abyss", "the Parking Lot", "Neptune", "the Upside Down", "Room 404"],
};
const BAND_FORMS = [(w) => `The ${w.adj} ${w.plural}`, (w) => `${w.adj} ${w.noun}`, (w) => `${w.noun} ${w.plural}`, (w) => `${w.plural} of ${w.place}`,
  (w) => `${w.noun} from ${w.place}`, (w) => `${w.adj} ${w.plural}`, (w) => `The ${w.plural}`, (w) => `${w.noun} & the ${w.plural}`,
  (w) => `Dr. ${w.noun} and the ${w.adj} ${w.plural}`, (w) => `${w.adj} ${w.noun} ${w.plural}`];
const bandName = () => { let n; do { n = pickOne(BAND_FORMS)(Object.fromEntries(Object.entries(BN).map(([k, v]) => [k, pickOne(v)]))); } while (n.length > 40); return n; };
const DICE = `<svg class="dice" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="4.5" fill="none" stroke="currentColor" stroke-width="2"/><g fill="currentColor"><circle cx="8.2" cy="8.2" r="1.6"/><circle cx="15.8" cy="8.2" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="8.2" cy="15.8" r="1.6"/><circle cx="15.8" cy="15.8" r="1.6"/></g></svg>`;

// a small box for a name, with the dice for a random band name
function askBandName(title, value = "") {
  return new Promise((done) => {
    const scrim = document.createElement("div"); scrim.className = "scrim pop";
    const m = document.createElement("div"); m.className = "modal card pop";
    m.innerHTML = `<h2 style="margin-top:0">${esc(title)}</h2>
      <div class="row" style="gap:8px"><input id="bnin" class="grow" maxlength="40" value="${esc(value)}" placeholder="Band name"><button class="btn" id="bndice" title="Random band name" aria-label="Random band name">${DICE}</button></div>
      <div class="row" style="margin-top:14px;justify-content:flex-end;gap:8px"><button class="btn" id="bnno">Cancel</button><button class="btn primary" id="bnok">Save</button></div>`;
    document.body.append(scrim, m);
    const inp = $("#bnin", m), finish = (v) => { scrim.remove(); m.remove(); done(v); };
    inp.focus(); inp.select();
    $("#bndice", m).onclick = () => { inp.value = bandName(); };
    $("#bnno", m).onclick = () => finish(null); scrim.onclick = () => finish(null);
    const ok = () => finish(inp.value.trim() || null);
    $("#bnok", m).onclick = ok;
    inp.onkeydown = (e) => { if (e.key === "Enter") ok(); };
  });
}

// ---------- profiles ----------
const PARTS4 = ["guitar", "bass", "drums", "vocals"];
const tierOf = (v) => (v && v !== "-1" ? v : "–");
const tiersHTML = (t) => `<div class="tiers">${PARTS4.map((k) => `<span>${k} <b>${esc(tierOf((t || {})[k]))}</b></span>`).join("")}</div>`;
const WHERE = { quickplay: `<span class="chip accent">Quickplay</span>`, staging: `<span class="chip">Staging</span>` };
const fmtLen = (sec) => { const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = String(sec % 60).padStart(2, "0"); return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`; };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-band]");
  if (b && !e.defaultPrevented) location.hash = "band?" + qs({ id: b.dataset.band });
});
let prof = { name: "", shown: 60, q: "", where: "all" };

// "Chart it for me": a friend's song, made on your own PC from your own audio. Their chart and audio never move:
// only the song's name does. It takes the best YouTube match, like Create's "Best match"; the queue shows it
// working and it can be stopped there.
async function chartForMe(artist, title, btn) {
  const was = btn.textContent;
  btn.disabled = true; btn.innerHTML = `<span class="spinner"></span>`;
  try {
    const r = await api("/api/search?" + qs({ q: `${artist} - ${title}` }));
    const v = (r.videos || []).find((x) => x.best) || (r.videos || [])[0];
    if (!v) { toast("Couldn't find it on YouTube. Try Create to look yourself"); btn.disabled = false; btn.textContent = was; return; }
    const job = await startChart({ url: v.url, artist, title });
    if (job) { toast(`Charting ${artist} – ${title}`); location.hash = "queue"; } else { btn.disabled = false; btn.textContent = was; }
  } catch (e) { toast(`Couldn't start it: ${e.message}`); btn.disabled = false; btn.textContent = was; }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-askfor]");
  if (b && !e.defaultPrevented) { e.preventDefault(); chartForMe(b.dataset.a, b.dataset.t, b); }
});

// A guest's own RockWizard, from their card: what they chose to share from home (never on the boards here).
function homeHTML(name, h) {
  const more = (rows, n, row) => rows.slice(0, n).map(row).join("")
    + (rows.length > n ? `<details><summary class="faint" style="cursor:pointer;margin:8px 0">Show all ${rows.length}</summary>${rows.slice(n).map(row).join("")}</details>` : "");
  const song = (s) => `<div class="item"><div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title || "Unknown song")}</div>
      <div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div>${tiersHTML(s.parts)}</div>${s.live ? WHERE.quickplay : ""}
      ${s.have ? `<span class="chip green" title="This song is already on your RockWizard">In your songs</span>`
        : s.title && s.artist ? `<button class="btn small" data-askfor data-a="${esc(s.artist)}" data-t="${esc(s.title)}" title="Your PC makes it from your own audio">Chart it for me</button>` : ""}</div>`;
  const score = (x) => `<div class="item"><div class="grow" style="min-width:0"><div class="t ellipsis">${esc(x.title || "Unknown song")}</div>
      <div class="faint ellipsis">${esc(x.artist || "Unknown artist")}</div><span class="chip" style="margin-top:5px">${cap(x.diff)} ${x.inst}</span></div>
      <div class="pctcol"><b style="color:${pctColor(x.pct)}">${pctTxt(x.pct)}</b>${pctBar(x.pct)}<span class="faint">${x.t ? since(x.t) : ""}</span></div></div>`;
  const scores = (h.scores || []).slice().sort((a, b) => b.pct - a.pct || b.t - a.t);
  return `<div class="card"><h2 style="margin-bottom:4px">From ${esc(name)}'s own RockWizard</h2>
    <div class="faint">${h.handle ? `@${esc(h.handle)} · ` : ""}card from ${esc(new Date(h.made * 1000).toLocaleDateString())}${h.games.length ? ` · plays ${esc(h.games.join(" and "))}` : ""}</div>
    ${!h.shares.length ? `<div class="empty">${esc(name)} shares only who they are.</div>` : ""}
    ${h.songs ? `<h3 style="margin:16px 0 6px">Songs added at home <span class="faint">${h.songs.length}</span></h3>${h.songs.length ? more(h.songs, 8, song) : `<div class="faint">None yet.</div>`}` : ""}
    ${h.scores ? `<h3 style="margin:16px 0 6px">Scores at home <span class="faint">${scores.length}</span></h3>
      <div class="faint" style="margin-bottom:6px">Their bests on their own setup. These don't count on your boards.</div>${scores.length ? more(scores, 8, score) : `<div class="faint">None yet.</div>`}` : ""}
    ${h.favourites ? `<h3 style="margin:16px 0 6px">Favourites <span class="faint">${h.favourites.length}</span></h3>${h.favourites.length
      ? `<div class="row wrap" style="gap:6px">${h.favourites.map((f) => `<span class="chip">${esc(f.artist)} – ${esc(f.title)}</span>`).join("")}</div>` : `<div class="faint">None yet.</div>`}` : ""}
    ${h.bands ? `<h3 style="margin:16px 0 6px">Bands at home <span class="faint">${h.bands.length}</span></h3>${h.bands.length
      ? h.bands.map((b) => `<div class="item"><div class="grow"><b>${esc(b.name)}</b>${b.genre ? ` <span class="faint">${esc(b.genre)}</span>` : ""}<div class="faint">${esc(b.members.join(", "))}</div></div></div>`).join("") : `<div class="faint">None yet.</div>`}` : ""}
  </div>`;
}

// "Me" is your own profile: Profile, Customize (look and theme) and Account (card, hub, backup, phones)
let meTab = "profile", meTabNext = "";
function renderMe() { if (!myName()) return renderCreate(); location.replace("#" + meHash()); }
const meTabsHTML = () => `<div class="tabs metabs" style="margin:2px 0 14px">${[["profile", "Profile"], ["look", "Customize"], ["account", "Account"]].map(([k, l]) =>
  `<button data-mtab="${k}">${l}</button>`).join("")}</div>`;
function showMeTab() {
  $$("[data-mt]").forEach((el) => { el.style.display = el.dataset.mt === meTab ? "" : "none"; });
  $$(".metabs [data-mtab]").forEach((b) => b.classList.toggle("on", b.dataset.mtab === meTab));
}

async function renderProfile() {
  const name = hashArg("name");
  if (pkey(name) !== pkey(prof.name)) prof = { name, shown: 60, q: "", where: "all", sinst: "all", ssort: "best", sshown: 15 };
  if (lastPage !== name) { meTab = meTabNext || "profile"; meTabNext = ""; page(esc(name), "", `<div class="empty"><span class="spinner"></span></div>`); }
  let p;
  try { [p] = await Promise.all([api("/api/profile?" + qs({ name })), S.peopleList.length ? null : loadPeople()]); }
  catch (e) { page(esc(name), "", `<div class="card empty">${esc(e.message)}</div>`, `<button class="btn small" data-go="party">&larr; Friends</button>`); return; }
  if (view() !== "profile" || hashArg("name") !== name) return;
  const n = (w) => p.songs.filter((s) => s.where === w).length;
  page(esc(p.name), p.me ? "Your profile" : `${esc(p.name)}'s profile`, `
    <div class="card profhead themed" data-theme="${esc(p.theme || "wizard")}">${avatar(p.name, p.color, "huge" + (p.online ? " on" : ""), false)}
      <div class="grow" style="min-width:0">
        <div class="homeline">${esc(p.home_label || `${p.name}'s home base`)}</div>
        <div class="row wrap" style="gap:8px"><h2 style="margin:0">${esc(p.name)}</h2>${p.me ? `<span class="faint">(you)</span>` : ""}${p.owner ? `<span class="chip accent">Host</span>` : ""}${p.home ? `<span class="chip" title="Has a RockWizard of their own">Guest</span>` : ""}</div>
        ${crownsHTML(p.crowns)}
        <div class="faint">${p.online ? "Here now" : p.last ? `Last here ${since(p.last)}` : p.home ? "Hasn't been on your RockWizard yet" : "Not seen yet"}</div>
        <div class="stats"><span><b>${p.songs.length}</b> songs added</span>${p.scores.length ? `<span><b>${p.scores.length}</b> ${p.scores.length === 1 ? "score" : "scores"}</span>` : ""}<span><b>${p.hearts}</b> favourites</span><span><b>${p.bands.length}</b> ${p.bands.length === 1 ? "band" : "bands"}</span></div>
        ${p.me ? `<div class="row wrap" style="gap:12px;margin-top:12px;align-items:center"><button class="btn small" data-mtab="look">Customize</button></div>` : ""}
      </div></div>
    ${p.me ? `${meTabsHTML()}<div data-mt="look">${lookHTML(p)}</div><div data-mt="account">${accountHTML()}</div><div data-mt="profile">` : ""}
    ${p.home ? homeHTML(p.name, p.home) : ""}
    <div class="card"><h2>Bands</h2>${p.bands.length ? `<div class="row wrap" style="gap:10px">${p.bands.map((b) =>
      `<button class="bandchip" data-band="${esc(b.id)}"><span class="bandlogo tiny">${bandArt(b)}</span><b>${esc(b.name)}</b><span class="avstack">${b.members.slice(0, 5).map((m) => avatar(m, "", "", false)).join("")}</span></button>`).join("")}</div>`
      : `<div class="faint">${p.me ? "Not in a band yet." : `${esc(p.name)} isn't in a band yet.`} <a href="#party" id="tobands">${p.me ? "Start one in Friends &rarr; Bands" : "See the bands"}</a></div>`}</div>
    <div class="card"><div class="row spread wrap" style="gap:10px"><h2 style="margin:0">Scores</h2>${p.me ? `<div class="row wrap" style="gap:8px">
        <button class="btn small" id="scorecog" title="Which difficulties count" aria-label="Which difficulties count">${ICON.settings} Difficulties</button>
        <button class="btn small primary" id="scoreadd">+ Log a score</button></div>` : ""}</div>
      ${p.me && p.yarg ? handoverHTML(p) : ""}
      ${p.scores.length ? `<div class="faint" style="margin:6px 0 10px">Averages of ${p.me ? "your" : "their"} best on each song</div>${scoreGridHTML(p.scores)}
        <div class="row spread wrap" style="gap:10px;margin:18px 0 6px"><h3 style="margin:0">Top performances</h3>
          <div class="row wrap" style="gap:8px"><div class="tabs">${["all", ...INSTS.filter((i) => p.scores.some((x) => x.inst === i))].map((k) =>
            `<button class="${prof.sinst === k ? "on" : ""}" data-sinst="${k}">${k === "all" ? "All" : cap(k)}</button>`).join("")}</div>
          <div class="tabs">${[["best", "Best"], ["new", "Newest"]].map(([k, l]) => `<button class="${prof.ssort === k ? "on" : ""}" data-ssort="${k}">${l}</button>`).join("")}</div></div></div>
        <div id="profscores"></div>`
      : `<div class="empty">${p.me ? "No scores yet. Play in YARG with a linked profile (Settings) and your scores show up here by themselves, or log one with + Log a score." : `${esc(p.name)} hasn't logged any scores yet.`}</div>`}</div>
    <div class="card"><div class="row spread wrap" style="gap:10px;margin-bottom:6px"><h2 style="margin:0">Songs added</h2>
        <div class="tabs">${[["all", `All ${p.songs.length}`], ["quickplay", `Quickplay ${n("quickplay")}`], ["staging", `Staging ${n("staging")}`]].map(([k, l]) =>
          `<button class="${prof.where === k ? "on" : ""}" data-pw="${k}">${l}</button>`).join("")}</div></div>
      <input id="profq" type="search" placeholder="Search ${esc(p.name)}'s songs" value="${esc(prof.q)}" style="width:100%;margin:8px 0 4px">
      <div id="profsongs"></div></div>
    ${p.me ? `</div>` : owner() ? `<div class="card" id="profconn"><h2>Phones and card</h2><span class="spinner"></span></div>` : ""}`,
    p.me ? "" : `<button class="btn small" data-go="party">&larr; Friends</button>`);
  if (owner()) personLinks(p.name, p.me).catch((e) => { const b = $("#profconn"); if (b) b.innerHTML = `<h2>Phones and card</h2><span class="chip red">${esc(e.message)}</span>`; });
  const draw = () => {
    const q = prof.q.toLowerCase().trim();
    const songs = p.songs.filter((s) => (prof.where === "all" || s.where === prof.where) && (!q || `${s.title} ${s.artist} ${s.name}`.toLowerCase().includes(q)));
    $("#profsongs").innerHTML = songs.length ? songs.slice(0, prof.shown).map((s) => `<div class="item songrow link" data-song="${esc(s.folder)}" data-where="${s.where}">
        ${coverHTML(s, "setcover", 120)}
        <div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title || s.name)}</div><div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div>${tiersHTML(s.tiers)}</div>
        ${WHERE[s.where]}</div>`).join("") + (songs.length > prof.shown ? `<div style="text-align:center;margin-top:12px"><button class="btn small" id="profmore">Show more (${songs.length - prof.shown} left)</button></div>` : "")
      : `<div class="empty">${p.songs.length ? "No songs match." : `${p.me ? "You haven't" : `${esc(p.name)} hasn't`} added any songs yet.`}</div>`;
    $$("[data-song]", $("#profsongs")).forEach((r) => r.onclick = () => openReview(r.dataset.song, r.dataset.where === "quickplay"));
    const more = $("#profmore"); if (more) more.onclick = () => { prof.shown += 60; draw(); };
  };
  draw();
  const drawScores = () => {
    const box = $("#profscores"); if (!box) return;
    const rows = p.scores.filter((x) => prof.sinst === "all" || x.inst === prof.sinst)
      .sort(prof.ssort === "new" ? (a, b) => b.t - a.t : (a, b) => b.pct - a.pct || DIFFS.indexOf(b.diff) - DIFFS.indexOf(a.diff) || b.t - a.t);
    box.innerHTML = rows.slice(0, prof.sshown).map((x, i) => `<div class="item scorerow${x.here ? " link" : ""}" ${x.here ? `data-ssong="${esc(x.folder)}" data-where="${x.where}"` : ""}>
        <span class="setno">${prof.ssort === "best" ? i + 1 : ""}</span>${coverHTML(x, "setcover", 120)}
        <div class="grow" style="min-width:0"><div class="t ellipsis">${esc(x.title || "Unknown song")}</div><div class="faint ellipsis">${esc(x.artist || "Unknown artist")}</div>
          <div class="row wrap" style="gap:6px;margin-top:5px"><span class="chip">${cap(x.diff)} ${x.inst}</span>${x.tries > 1 ? `<span class="faint">${x.tries} tries</span>` : ""}${x.here ? "" : `<span class="chip red">Song gone</span>`}</div></div>
        <div class="pctcol"><b style="color:${pctColor(x.pct)}">${pctTxt(x.pct)}</b>${pctBar(x.pct)}<span class="faint">${since(x.t)}</span></div>
        ${p.me ? `<button class="btn small ghost" data-srm="${i}" title="Remove this score" aria-label="Remove this score">&times;</button>` : ""}</div>`).join("")
      + (rows.length > prof.sshown ? `<div style="text-align:center;margin-top:12px"><button class="btn small" id="smore">Show more (${rows.length - prof.sshown} left)</button></div>` : "");
    $$("[data-ssong]", box).forEach((r) => r.onclick = (e) => { if (!e.target.closest("[data-srm]")) openReview(r.dataset.ssong, r.dataset.where === "quickplay"); });
    $$("[data-srm]", box).forEach((b) => b.onclick = async (e) => {
      e.stopPropagation();
      const x = rows[b.dataset.srm];
      if (!confirm(`Remove your ${pctTxt(x.pct)} on ${cap(x.diff)} ${x.inst} for “${x.title}”?`)) return;
      try { await post("/api/scores/remove", { key: x.key, inst: x.inst, diff: x.diff }); renderProfile(); } catch (err) { toast(err.message); }
    });
    const more = $("#smore"); if (more) more.onclick = () => { prof.sshown += 15; drawScores(); };
  };
  drawScores();
  $$("[data-sinst]").forEach((b) => b.onclick = () => { prof.sinst = b.dataset.sinst; prof.sshown = 15; $$("[data-sinst]").forEach((y) => y.classList.toggle("on", y === b)); drawScores(); });
  $$("[data-ssort]").forEach((b) => b.onclick = () => { prof.ssort = b.dataset.ssort; $$("[data-ssort]").forEach((y) => y.classList.toggle("on", y === b)); drawScores(); });
  const sa = $("#scoreadd"); if (sa) sa.onclick = () => logScore(null, renderProfile);
  const cog = $("#scorecog"); if (cog) cog.onclick = () => editDiffs(p, renderProfile);
  const ho = $("#handto"); if (ho) ho.onchange = async () => {
    try { await post("/api/handover", { to: ho.value }); toast(ho.value ? `Scores from your YARG profile go to ${ho.value} now` : "Your YARG profile's scores are yours again"); renderProfile(); }
    catch (e) { toast(e.message); }
  };
  $("#profq").oninput = (e) => { prof.q = e.target.value; prof.shown = 60; draw(); };
  $$("[data-pw]").forEach((b) => b.onclick = () => { prof.where = b.dataset.pw; $$("[data-pw]").forEach((x) => x.classList.toggle("on", x === b)); draw(); });
  const av = $("#profav"); if (av) av.onclick = () => editAvatar(renderProfile);
  $$("[data-color]").forEach((b) => b.onclick = async () => {
    try { S.me = await post("/api/me", { color: b.dataset.color }); await loadPeople(); toast("Colour saved"); renderProfile(); } catch (e) { toast(e.message); }
  });
  const tb = $("#tobands"); if (tb) tb.onclick = () => { partyTab = "bands"; };
  if (p.me) wireMe(p);
}

// Customize (your own profile): avatar, colour, and your home base: the line under the logo and a colour theme for the whole app
function lookHTML(p) {
  const groups = [...new Set(THEMES.map((t) => t[3]))], cur = p.theme || "wizard";
  return `<div class="card"><h2>Avatar and colour</h2>
      <div class="row wrap" style="gap:16px;align-items:center">${avatar(p.name, p.color, "big", false)}
        <div><button class="btn" id="profav">${p.avatar || p.photo ? "Edit avatar" : "Make an avatar"}</button>
          <div class="faint" style="margin-top:6px">Build one from parts, or use a photo.</div></div></div>
      <label class="field" style="margin-top:16px">Your colour <span class="faint">on your name and on songs you add</span></label>
      <div class="swatches">${(S.me.colors || []).map((c) => `<button class="swatch${c === S.me.color ? " on" : ""}" data-color="${c}" style="background:${c}" aria-label="Use this colour"></button>`).join("")}</div>
      ${owner() ? "" : `<label class="field" style="margin-top:16px">Your name</label><div class="row" style="gap:10px;align-items:center"><b>${esc(p.name)}</b><button class="btn small" id="rename">Change name</button></div>`}</div>
    <div class="card" id="stagecard"><h2>Stage character <span class="chip">Beta</span></h2><span class="spinner"></span></div>
    <div class="card" id="guitarcard"><h2>Stage guitar <span class="chip">Beta</span></h2><span class="spinner"></span></div>
    ${S.me.visiting ? `<div class="card"><h2>Home base</h2><p class="muted" style="margin:0">You're using ${esc(S.me.visiting.host)}'s RockWizard, so it wears their theme and home line. Pick yours on your own RockWizard.</p></div>` : `<div class="card"><h2>Home base</h2>
      <p class="faint" style="margin-top:0">Your theme changes the whole app for you, on every phone or PC you're signed in on. Friends see it on your profile.</p>
      <label class="faint" for="hbtext" style="font-size:13px">The line under the logo</label>
      <div class="homefield" style="margin:4px 0 6px"><input id="hbtext" maxlength="32" placeholder="${esc(`${p.name}'s home base`)}" value="${esc(p.home_label || "")}">
        <button class="btn small" id="hbsave">Save</button></div>
      ${groups.map((g) => `<div class="themegroup">${g}</div><div class="themegrid">${THEMES.filter((t) => t[3] === g).map(([id, name, blurb]) =>
        `<button class="themeopt themed${cur === id ? " on" : ""}" data-theme="${id}" data-pick="${id}" aria-pressed="${cur === id}">
          <div class="tp"><i></i><i></i><i></i></div><b>${esc(name)}</b><span>${esc(blurb)}</span></button>`).join("")}</div>`).join("")}</div>`}`;
}
// Account: your card, hub handle and backup (the PC's owner), your phones, and the home screen tip
function accountHTML() {
  return `${owner() ? `<div class="card" id="myprof"><h2>Card, hub and backup</h2><div class="empty"><span class="spinner"></span></div></div>
      <div class="card" id="profconn"><h2>Phones and card</h2><span class="spinner"></span></div>` : ""}
    <div class="card"><h2>Put RockWizard on your home screen</h2>
      <p class="faint" style="margin-top:0">${standalone() ? "You're already using it from your home screen." : "It opens full screen with its own icon, like any other app."}</p>${HOME_STEPS}</div>`;
}
// Your own 3D character in YARG (chc.stage): upload a VRM, the host PC converts it, then put it in the game
let stageTimer;
async function stageCard() {
  clearTimeout(stageTimer);
  let c;
  try { c = await api("/api/me/character"); }
  catch (e) { const b = $("#stagecard"); if (b) b.innerHTML = `<h2>Stage character <span class="chip">Beta</span></h2><span class="chip red">${esc(e.message)}</span>`; return; }
  const box = $("#stagecard"); if (!box) return;  // moved to another page
  const r = c.character, busy = r && (r.state === "queued" || r.state === "converting");
  const status = !r ? "" : busy ? `<span class="spinner"></span> ${r.state === "queued" ? "Waiting its turn" : "Converting. The first one can take several minutes."}`
    : r.state === "failed" ? `<span class="chip red">${esc(r.error)}</span>`
    : c.installed ? `<span class="chip green">On your YARG profile</span>` : `<span class="chip">Ready</span>`;
  // the maker only hands a character back to an https page, or one on this PC
  const secure = location.protocol === "https:" || ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  const make = c.maker && secure ? `<button class="btn small${r ? "" : " primary"}" id="stagemake">${r ? "Change my character" : "Create my character"}</button>` : "";
  const upload = c.ready_to_convert ? `<label class="btn small${r || make ? " ghost" : " primary"}">${r ? "Upload another model" : "Upload a VRM model"}<input type="file" id="stagefile" accept=".vrm" hidden></label>` : "";
  box.innerHTML = `<h2>Stage character <span class="chip">Beta</span></h2>
    <p class="faint" style="margin-top:0">Be on stage as yourself in YARG Nightly when you play guitar or bass, or sing. ${make ? "Make your character right here, or upload a VRM1.0 model." : "Make a character in VRoid Studio (free) and export it as VRM1.0."}</p>
    ${c.maker && !secure ? `<p class="faint">To create one here, open RockWizard on the host PC or at its https address.</p>` : ""}
    ${r ? `<div class="row" style="gap:14px;align-items:center;margin-bottom:12px">
        ${r.picture ? `<img src="/api/character/picture?${qs({ name: c.name, v: r.added })}" alt="" style="width:88px;height:88px;border-radius:14px;object-fit:cover">` : ""}
        <div class="grow" style="min-width:0"><b>${esc(r.title || "Your character")}</b><div style="margin-top:6px">${status}</div></div></div>` : ""}
    ${c.ready_to_convert ? "" : `<p class="faint">${owner() ? "Set the Unity editor and YARG source folder in Settings, Games, to convert characters." : "The host's PC isn't set up to convert characters yet."}</p>`}
    ${r && r.state === "ready" && !c.profiles ? `<p class="faint">No YARG Nightly profile is yours yet. Make one with your name, or link it in Settings.</p>` : ""}
    <div class="row wrap" style="gap:8px">${r && r.state === "ready" && !c.installed && c.profiles ? `<button class="btn small primary" id="stageuse">Put me in YARG</button>` : ""}
      ${make}${upload}${r ? `<button class="btn small ghost" id="stagerm">Remove</button>` : ""}</div>`;
  const mk = $("#stagemake", box);
  if (mk) mk.onclick = () => openMaker(c);
  const f = $("#stagefile", box);
  if (f) f.onchange = async () => {
    const file = f.files[0]; f.value = ""; if (!file) return;
    const fd = new FormData(); fd.append("file", file);
    box.querySelector(".row.wrap").innerHTML = `<span class="spinner"></span> Uploading`;
    try { await api("/api/me/character", { method: "POST", body: fd }); }
    catch (e) { toast(e.message); }
    stageCard();
  };
  const use = $("#stageuse", box);
  if (use) use.onclick = async () => {
    try { await post("/api/me/character/use"); toast("You're in. Open YARG Nightly and play."); } catch (e) { toast(e.message); }
    stageCard();
  };
  const rm = $("#stagerm", box);
  if (rm) rm.onclick = async () => {
    if (!confirm("Remove your stage character, here and from YARG?")) return;
    try { await api("/api/me/character", { method: "DELETE" }); } catch (e) { toast(e.message); }
    stageCard();
  };
  if (busy) stageTimer = setTimeout(stageCard, 4000);
}
// The avatar maker, in a frame walled off from RockWizard (no cookies, no reach into this page): the two
// only talk in messages. "Send to RockWizard" in the maker hands the model back, to be uploaded as usual.
function openMaker(c) {
  const wrap = document.createElement("div");
  wrap.className = "makerwrap";
  wrap.innerHTML = `<div class="makerbar"><b class="grow">Press Send to RockWizard when you're happy</b><button class="btn small">Close</button></div>
    <iframe sandbox="allow-scripts" allow="camera *" title="Avatar maker"></iframe>`;
  const frame = $("iframe", wrap);
  let started = false, shot = "";
  const close = () => { removeEventListener("message", hear); removeEventListener("hashchange", close); wrap.remove(); };
  const say = (msg, transfer) => { if (frame.contentWindow) frame.contentWindow.postMessage({ version: 1, ...msg }, "*", transfer || []); };
  async function hear(e) {
    if (e.source !== frame.contentWindow || e.origin !== "null" || !e.data) return;
    const m = e.data;
    if (m.type === "rockwizard:picture") shot = String(m.png || "");
    else if (m.type === "avatar-handoff:ready" && !started) {
      started = true;
      const start = { type: "avatar-handoff:start", label: "RockWizard" };
      if (c.character) { try { const r = await fetch("/api/me/character/model", { cache: "no-store" }); if (r.ok) start.vrm = await r.arrayBuffer(); } catch { } }
      say(start, start.vrm ? [start.vrm] : []);
    } else if (m.type === "avatar-handoff:avatar") {
      const fd = new FormData(); fd.append("file", new File([m.vrm], "character.vrm"));
      try {
        if (shot.startsWith("data:image/png;base64,")) fd.append("picture", await (await fetch(shot)).blob(), "picture.png");
        await api("/api/me/character", { method: "POST", body: fd });
      } catch (err) { say({ type: "avatar-handoff:received", ok: false, error: err.message }); return; }
      say({ type: "avatar-handoff:received", ok: true });
      close(); toast("Got your character. Converting it now."); stageCard();
    }
  }
  addEventListener("message", hear);
  addEventListener("hashchange", close);
  $("button", wrap).onclick = () => { if (confirm("Close the maker? Changes you haven't sent are lost.")) close(); };
  frame.src = `${c.maker}editor/?host=${encodeURIComponent(location.origin)}`;
  document.body.append(wrap);
}
// Your own paint on YARG's guitar (chc.guitar). The browser draws the body art and the preview; the host PC builds it.
// The numbers are metres on the guitar, the same as in chc/yarg_unity/RockWizardGuitar.cs.
const GT_ART = { z0: -0.24, z1: 0.23, x0: -0.16, x1: 0.17 }, GT_VIEW = { z0: -0.71, z1: 0.25, x0: -0.18, x1: 0.19, w: 1600, h: 617 };
const GT_DEFAULT = { pattern: "stars", body: "#6024a0", fade: "#100a30", star: "#ffc94a", guard: "#edb840", metal: true, neck: "#c98f4f", board: "#331c14" };
let gtTimer, gtDesign, gtArt = null, gtFile = null, gtWant = false, gtLayers = null;

// The body's art, as it looks from the front with the neck to the right
function gtPaint(d, art) {
  const c = document.createElement("canvas"); c.width = 1024; c.height = 720;
  const g = c.getContext("2d"), grad = g.createLinearGradient(0, 0, c.width, 0);
  grad.addColorStop(0.1, d.fade); grad.addColorStop(0.9, d.body);
  g.fillStyle = grad; g.fillRect(0, 0, c.width, c.height);
  if (d.pattern === "art" && art) {
    const k = Math.max(c.width / art.width, c.height / art.height);
    g.drawImage(art, (c.width - art.width * k) / 2, (c.height - art.height * k) / 2, art.width * k, art.height * k);
  }
  if (d.pattern === "stars") {
    const rnd = prand("wizard"), placed = [];
    g.fillStyle = d.star;
    for (let tries = 0; tries < 4000 && placed.length < 34; tries++) {
      const x = rnd() * c.width, y = rnd() * c.height, r = 16 + rnd() * 32;
      if (placed.some(([a, b, s]) => Math.hypot(x - a, y - b) < r + s + 26)) continue;
      placed.push([x, y, r]);
      const spin = rnd() * 6.28;
      g.beginPath();
      for (let i = 0; i < 10; i++) {
        const a = spin + (i * Math.PI) / 5, q = i % 2 ? r * 0.43 : r;
        g.lineTo(x + q * Math.sin(a), y + q * Math.cos(a));
      }
      g.fill();
    }
    g.fillStyle = "#ece6ff";
    for (let i = 0; i < 380; i++) { g.beginPath(); g.arc(rnd() * c.width, rnd() * c.height, 1.3 + rnd() * 2.6, 0, 6.29); g.fill(); }
  }
  return c;
}

function gtDraw(canvas) {
  if (!canvas || !gtLayers) return;
  const V = GT_VIEW, g = canvas.getContext("2d"), px = (z) => ((V.z1 - z) / (V.z1 - V.z0)) * V.w, py = (x) => ((V.x1 - x) / (V.x1 - V.x0)) * V.h;
  const layer = document.createElement("canvas"); layer.width = V.w; layer.height = V.h;
  const l = layer.getContext("2d");
  g.clearRect(0, 0, V.w, V.h);
  for (const part of ["body", "neck", "board", "guard"]) {
    l.globalCompositeOperation = "source-over";
    l.clearRect(0, 0, V.w, V.h);
    l.fillStyle = gtDesign[part]; l.fillRect(0, 0, V.w, V.h);
    if (part === "body") l.drawImage(gtPaint(gtDesign, gtArt), px(GT_ART.z1), py(GT_ART.x1), px(GT_ART.z0) - px(GT_ART.z1), py(GT_ART.x0) - py(GT_ART.x1));
    if (part === "guard" && gtDesign.metal) {
      const sheen = l.createLinearGradient(0, 0, V.w / 2, V.h);
      [[0.2, "#0000"], [0.45, "#fff8"], [0.6, "#0005"], [0.8, "#fff5"]].forEach(([at, col]) => sheen.addColorStop(at, col));
      l.fillStyle = sheen; l.fillRect(0, 0, V.w, V.h);
    }
    l.globalCompositeOperation = "destination-in";
    l.drawImage(gtLayers[part], 0, 0);
    g.drawImage(layer, 0, 0);
  }
  g.drawImage(gtLayers.top, 0, 0);
}

const gtImage = (src) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error("Couldn't load a picture")); i.src = src; });

async function guitarCard() {
  clearTimeout(gtTimer);
  const head = `<h2>Stage guitar <span class="chip">Beta</span></h2>`;
  const show = (body) => { const b = $("#guitarcard"); if (b) b.innerHTML = head + body; return b; };
  let c;
  try {
    c = await api("/api/me/guitar");
    if (!c.ready_to_convert) return void show(`<p class="faint">${owner() ? "Set the Unity editor and YARG source folder in Settings, Games, to make guitars." : "The host's PC isn't set up to make guitars yet."}</p>`);
    if (!c.layers.ready) {
      const b = show(c.layers.error ? `<span class="chip red">${esc(c.layers.error)}</span>` : `<p class="muted"><span class="spinner"></span> Drawing the guitar for the first time. A minute or two.</p>`);
      if (b && !c.layers.error) gtTimer = setTimeout(guitarCard, 5000);
      return;
    }
    if (!gtLayers) gtLayers = Object.fromEntries(await Promise.all(["body", "guard", "neck", "board", "top"].map(async (p) => [p, await gtImage(`/api/guitar/layer?${qs({ part: p, v: c.layers_id })}`)])));
    if (!gtDesign) {
      gtDesign = { ...GT_DEFAULT, ...(c.guitar ? c.guitar.design : {}) };
      if (c.artwork) gtArt = await gtImage(`/api/me/guitar/art?${qs({ v: c.guitar ? c.guitar.added : 0 })}`);
    }
  } catch (e) { return void show(`<span class="chip red">${esc(e.message)}</span>`); }

  const r = c.guitar, building = r && r.state === "building";
  const use = async () => {
    try { await post("/api/me/guitar/use"); toast("Your guitar is on your YARG profile."); } catch (e) { toast(e.message); }
  };
  if (gtWant && r && r.state === "ready") { gtWant = false; await use(); return guitarCard(); }
  const colour = (key, label) => `<label>${label} <input type="color" data-gt="${key}" value="${gtDesign[key]}"></label>`;
  const box = show(`<p class="faint" style="margin-top:0">Paint the guitar your character plays in YARG Nightly.</p>
    <canvas class="gtprev" width="${GT_VIEW.w}" height="${GT_VIEW.h}" aria-label="Your guitar"></canvas>
    <div class="gtrow">${gtDesign.pattern === "art" ? "" : colour("body", "Body") + colour("fade", "Fades to")}
      <label>On it <select data-gt="pattern">${[["stars", "Stars"], ["plain", "Nothing"], ["art", "My artwork"]].map(([v, t]) => `<option value="${v}"${gtDesign.pattern === v ? " selected" : ""}>${t}</option>`).join("")}</select></label>
      ${gtDesign.pattern === "stars" ? colour("star", "Stars") : ""}
      ${gtDesign.pattern === "art" ? `<label class="btn small">${gtArt ? "Change picture" : "Choose a picture"}<input type="file" id="gtfile" accept="image/*" hidden></label>` : ""}</div>
    <div class="gtrow">${colour("guard", "Pickguard")}<label><input type="checkbox" data-gt="metal"${gtDesign.metal ? " checked" : ""}> Metallic</label>${colour("neck", "Neck")}${colour("board", "Fretboard")}</div>
    <div id="gtstatus" style="margin-bottom:8px"></div>
    <div class="row wrap" style="gap:8px"><button class="btn small primary" id="gtuse">Put it in YARG</button>${r ? `<button class="btn small ghost" id="gtrm">Remove</button>` : ""}</div>`);
  if (!box) return;
  const canvas = $(".gtprev", box), button = $("#gtuse", box);
  const same = () => !!r && !gtFile && Object.keys(GT_DEFAULT).every((k) => r.design[k] === gtDesign[k]);
  const say = () => {
    $("#gtstatus", box).innerHTML = building ? `<span class="spinner"></span> Building your guitar. About a minute.`
      : r && r.state === "failed" ? `<span class="chip red">${esc(r.error)}</span>`
      : same() && c.installed ? `<span class="chip green">On your YARG profile</span>`
      : !c.profiles ? `<span class="faint">No YARG Nightly profile is yours yet. Make one with your name, or link it in Settings.</span>` : "";
    button.hidden = building || !c.profiles || (same() && c.installed);
  };
  say(); gtDraw(canvas);
  $$("[data-gt]", box).forEach((el) => el.oninput = () => {
    const key = el.dataset.gt;
    gtDesign[key] = el.type === "checkbox" ? el.checked : el.value;
    if (key === "pattern") return guitarCard();  // other controls come and go
    say(); gtDraw(canvas);
  });
  const file = $("#gtfile", box);
  if (file) file.onchange = async () => {
    const f = file.files[0]; file.value = ""; if (!f) return;
    const url = URL.createObjectURL(f);
    try { gtArt = await gtImage(url); gtFile = f; } catch (e) { toast("That isn't a picture this browser can read."); }
    URL.revokeObjectURL(url);
    guitarCard();
  };
  button.onclick = async () => {
    button.hidden = true;
    if (same() && r.state === "ready") { await use(); return guitarCard(); }
    if (gtDesign.pattern === "art" && !gtArt) { toast("Choose a picture first."); button.hidden = false; return; }
    const fd = new FormData();
    fd.append("design", JSON.stringify(gtDesign));
    fd.append("art", await new Promise((ok) => gtPaint(gtDesign, gtArt).toBlob(ok, "image/png")), "body.png");
    if (gtFile) fd.append("artwork", gtFile);
    try { await api("/api/me/guitar", { method: "POST", body: fd }); gtFile = null; gtWant = true; } catch (e) { toast(e.message); }
    guitarCard();
  };
  const rm = $("#gtrm", box);
  if (rm) rm.onclick = async () => {
    if (!confirm("Remove your guitar, here and from YARG?")) return;
    try { await api("/api/me/guitar", { method: "DELETE" }); gtDesign = null; gtArt = gtFile = null; } catch (e) { toast(e.message); }
    guitarCard();
  };
  if (building) gtTimer = setTimeout(guitarCard, 4000);
}
function wireMe(p) {
  showMeTab();
  stageCard();
  guitarCard();
  $$("[data-mtab]").forEach((b) => b.onclick = () => { meTab = b.dataset.mtab; showMeTab(); });
  if (owner()) api("/api/myprofile").then(showMyProfile).catch((e) => { const box = $("#myprof"); if (box) box.innerHTML = `<h2>Card, hub and backup</h2><p class="chip red">${esc(e.message)}</p>`; });
  const rn = $("#rename");
  if (rn) rn.onclick = async () => { await askName(true); applyMyTheme(); renderNav(); const h = "#" + meHash(); if (location.hash === h) render(); else location.hash = h; };
  if (!$("#hbtext")) return;  // a visitor has no picker
  $$("[data-pick]").forEach((b) => b.onclick = async () => {
    const t = b.dataset.pick;
    applyTheme(t);  // straight away; the server keeps it for your other devices
    $$("[data-pick]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
    const head = $(".profhead"); if (head) head.dataset.theme = t;
    try { S.me = await post("/api/me", { theme: t }); p.theme = t; toast(`${themeName(t)} it is`); }
    catch (e) { toast(e.message); applyTheme(p.theme); }
  });
  const inp = $("#hbtext"), save = async () => {
    try {
      S.me = await post("/api/me", { home: inp.value }); p.home_label = S.me.home;
      applyTheme(S.me.theme, homeText(S.me)); inp.value = S.me.home;
      const hl = $(".profhead .homeline"); if (hl) hl.textContent = homeText(S.me);
      toast("Saved");
    } catch (e) { toast(e.message); }
  };
  $("#hbsave").onclick = save;
  inp.onkeydown = (e) => { if (e.key === "Enter") save(); };
}

// A person's phones on this app and the card from their own RockWizard, on their page (owner only):
// one place for each person, so nobody is in a phones list and a guests list twice.
async function personLinks(name, me) {
  const [devs, gs, hb] = await Promise.all([api("/api/devices"), api("/api/guests"), api("/api/hub").catch(() => ({}))]);
  const hubOn = !!hb.on;
  const box = $("#profconn"); if (!box || pkey(hashArg("name")) !== pkey(name)) return;
  const ago = (t) => t ? `last seen ${since(t)}` : "not seen yet";
  const phones = devs.filter((d) => pkey(d.name || "") === pkey(name));
  const g = gs.find((x) => pkey(x.name) === pkey(name));
  const counts = g ? [["songs", "song"], ["scores", "score"], ["favourites", "favourite"], ["bands", "band"]]
    .filter(([k]) => g.counts[k]).map(([k, w]) => plural(g.counts[k], w)).join(" · ") : "";
  box.innerHTML = `<h2>Phones and card</h2>
    <label class="field">Phones</label>
    ${phones.length ? phones.map((d) => `<div class="item"><div class="grow"><b>${esc(d.kind || "Device")}</b>${d.this ? ` <span class="faint">(this one)</span>` : ""}
        <div class="faint">${esc(ago(d.last))}</div></div>
        <label class="row faint" style="gap:6px;white-space:nowrap" title="Your own devices can do everything here"><input type="checkbox" data-mine="${d.id}" ${d.owner ? "checked" : ""}> Yours</label>
        <button class="btn small" data-forget="${d.id}">Forget</button></div>`).join("")
      : `<div class="faint">${me ? "No phones of yours here." : `No phone of ${esc(name)}'s is here. Invite one in Friends &rarr; Invite.`}</div>`}
    ${me ? "" : `<label class="field" style="margin-top:14px">Card from their own RockWizard</label>
    ${g ? `<div class="item"><div class="grow"><b>${esc(g.card_name)}</b>${g.handle ? ` <span class="faint">@${esc(g.handle)}</span>` : ""}
        <div class="faint">${esc(counts || "Shares only who they are")}${g.games.length ? ` · plays ${esc(g.games.join(" and "))}` : ""} · card from ${esc(new Date(g.made * 1000).toLocaleDateString())}</div></div>
        <label class="btn small">Update<input type="file" data-cardfile accept=".json,application/json" hidden></label>
        <button class="btn small" id="cardrm">Remove</button></div>`
      : `<div class="faint">No card yet. When ${esc(name)} has a RockWizard of their own, invite them to link it, or add the card file they send you.</div>
        <div class="row wrap" style="gap:8px;margin-top:8px"><button class="btn small" id="linkinvite">Invite ${esc(name)} to link</button>
        <label class="btn small">Add a card file<input type="file" data-cardfile accept=".json,application/json" hidden></label></div>`}`}`;
  const li = $("#linkinvite", box); if (li) li.onclick = () => showInvite(name);
  $$("[data-mine]", box).forEach((c) => c.onchange = async () => {
    try { await post(`/api/devices/${c.dataset.mine}`, { owner: c.checked }); toast(c.checked ? "Marked as yours" : "Now treated as a friend's device"); }
    catch (e) { c.checked = !c.checked; toast(e.message); }
  });
  $$("[data-forget]", box).forEach((b) => b.onclick = async () => {
    if (!confirm("Forget this phone? It stays connected, but asks for a name again next time.")) return;
    try { await api(`/api/devices/${b.dataset.forget}`, { method: "DELETE" }); await loadPeople(); personLinks(name, me); } catch (e) { toast(e.message); }
  });
  const up = $("[data-cardfile]", box);
  if (up) up.onchange = async () => { const f = up.files[0]; up.value = ""; if (f && await addGuestFromFile(f)) renderProfile(); };
  const rm = $("#cardrm", box);
  if (rm) rm.onclick = async () => {
    if (!confirm(`Remove ${name}'s card? Their songs and scores from home go away here; anything they did on your RockWizard stays.`)) return;
    try { await api(`/api/guests/${g.id}`, { method: "DELETE" }); await loadPeople(); toast("Card removed"); renderProfile(); } catch (e) { toast(e.message); }
  };
}

// ---------- scores: your best percentage per song, instrument and difficulty ----------
const DIFFS = ["easy", "medium", "hard", "expert"], INSTS = ["guitar", "bass", "drums", "vocals"];
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : "";
const pctTxt = (p) => `${+(+p).toFixed(1)}%`;
const pctColor = (p) => p >= 98 ? "#facc15" : p >= 90 ? "var(--good)" : p >= 75 ? "#a3e635" : p >= 60 ? "#fb923c" : "var(--bad)";
const pctBar = (p) => `<span class="pctbar"><i style="width:${Math.max(2, +p)}%;background:${pctColor(p)}"></i></span>`;
const avgOf = (rows) => rows.length ? rows.reduce((t, s) => t + +s.pct, 0) / rows.length : null;

// who's playing on your YARG profile right now: you, or someone you've handed it to
function handoverHTML(p) {
  const h = p.playing;
  return `<div class="handover${h ? " on" : ""}"><div class="row wrap" style="gap:10px;align-items:center">
      <span>Playing on your YARG profile:</span>
      <select id="handto" aria-label="Who's playing on your YARG profile"><option value="">You</option>
        ${p.people.map((n) => `<option value="${esc(n)}" ${h && h.to === n ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></div>
    <div class="faint" style="margin-top:4px">${h ? `${esc(h.to)} since ${new Date(h.start * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}: their scores go to them until you pick You again.`
      : "Someone else grabbing your profile in YARG? Pick them here and their scores won't land on you."}</div></div>`;
}

// the cog: which difficulties count for you on each instrument
function editDiffs(p, after) {
  const st = JSON.parse(JSON.stringify(p.diffs || {}));
  const scrim = document.createElement("div"); scrim.className = "scrim pop";
  const m = document.createElement("div"); m.className = "modal card pop scoremodal";
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close;
  document.body.append(scrim, m);
  const draw = () => {
    m.innerHTML = `<div class="row spread"><h2 style="margin:0">Difficulties you play</h2><button class="btn small" id="dfx">Done</button></div>
      <p class="faint">Only these count: scores on the others aren't logged from YARG and don't show on your Scores. Nothing is deleted, so ticking one again brings its scores back.</p>
      ${INSTS.map((i) => `<div class="faint scl">${cap(i)}</div><div class="tabs">${DIFFS.map((d) =>
        `<button class="${(st[i] || DIFFS).includes(d) ? "on" : ""}" data-di="${i}" data-dd="${d}" aria-pressed="${(st[i] || DIFFS).includes(d)}">${cap(d)}</button>`).join("")}</div>`).join("")}`;
    $("#dfx", m).onclick = () => { close(); if (after) after(); };
    $$("[data-di]", m).forEach((b) => b.onclick = async () => {
      const i = b.dataset.di, d = b.dataset.dd, cur = st[i] || DIFFS.slice();
      const next = cur.includes(d) ? cur.filter((x) => x !== d) : [...cur, d];
      if (!next.length) { toast("Keep at least one difficulty"); return; }
      try { Object.assign(st, await post("/api/scores/diffs", { inst: i, diffs: next })); draw(); }
      catch (e) { toast(e.message); }
    });
  };
  draw();
}

// pick a song (when none is given), then the instrument, difficulty and percentage
function logScore(song, after) {
  let last = {};
  try { last = JSON.parse(localStorage.getItem("score_last")) || {}; } catch (e) { /* defaults */ }
  const st = { song, picked: !song, inst: INSTS.includes(last.inst) ? last.inst : "guitar", diff: DIFFS.includes(last.diff) ? last.diff : "expert", q: "", hits: null, pct: "" };
  const scrim = document.createElement("div"); scrim.className = "scrim pop";
  const m = document.createElement("div"); m.className = "modal card pop scoremodal";
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close;
  document.body.append(scrim, m);
  let t;
  const find = async () => {
    const q = st.q.trim();
    try { st.hits = await api("/api/songs/find?" + qs({ q, limit: 25 })); } catch (e) { st.hits = []; }
    if (m.isConnected && !st.song) drawHits();
  };
  const drawHits = () => {
    const box = $("#schits", m); if (!box) return;
    box.innerHTML = st.hits === null ? `<div class="empty"><span class="spinner"></span></div>` : st.hits.length
      ? st.hits.map((s, i) => `<div class="item link" data-hit="${i}">${coverHTML(s, "setcover", 120)}<div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title || s.name)}</div><div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div></div></div>`).join("")
      : `<div class="empty">No songs match.</div>`;
    $$("[data-hit]", box).forEach((r) => r.onclick = () => { st.song = st.hits[r.dataset.hit]; draw(); });
  };
  const draw = () => {
    const s = st.song;
    m.innerHTML = `<div class="row spread"><h2 style="margin:0">Log a score</h2><button class="btn small" id="scx">Close</button></div>
      ${!s ? `<p class="faint">Which song did you play?</p><input id="scq" type="search" placeholder="Search Quickplay and staging" value="${esc(st.q)}" style="width:100%">
        <div id="schits" class="schits"></div>`
      : `<div class="item scsong">${coverHTML(s, "setcover", 120)}<div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title || s.name)}</div><div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div></div>
          ${st.picked ? `<button class="btn small" id="scchange">Change</button>` : ""}</div>
        <div class="faint scl">Instrument</div><div class="tabs">${INSTS.map((k) => `<button class="${st.inst === k ? "on" : ""}" data-si="${k}">${cap(k)}</button>`).join("")}</div>
        <div class="faint scl">Difficulty</div><div class="tabs">${DIFFS.map((k) => `<button class="${st.diff === k ? "on" : ""}" data-sd="${k}">${cap(k)}</button>`).join("")}</div>
        <div class="faint scl">Percentage</div><div class="row" style="gap:10px;align-items:center"><input id="scpct" class="pctin" type="number" min="0" max="100" step="0.1" inputmode="decimal" placeholder="0" value="${esc(st.pct)}"><b class="pctsign">%</b>
          <span class="grow"></span><button class="btn primary" id="scsave">Save score</button></div>
        <p class="faint" style="margin-bottom:0">Only your best on each instrument and difficulty is kept.</p>`}`;
    $("#scx", m).onclick = close;
    if (!s) {
      const q = $("#scq", m); q.focus();
      q.oninput = () => { st.q = q.value; clearTimeout(t); t = setTimeout(find, 200); };
      if (st.hits === null) find(); else drawHits();
      return;
    }
    const ch = $("#scchange", m); if (ch) ch.onclick = () => { st.song = null; draw(); };
    $$("[data-si]", m).forEach((b) => b.onclick = () => { st.inst = b.dataset.si; draw(); });
    $$("[data-sd]", m).forEach((b) => b.onclick = () => { st.diff = b.dataset.sd; draw(); });
    const pin = $("#scpct", m), save = $("#scsave", m);
    pin.oninput = () => { st.pct = pin.value; };
    pin.onkeydown = (e) => { if (e.key === "Enter") save.click(); };
    if (window.matchMedia("(pointer: fine)").matches) pin.focus();
    save.onclick = async () => {
      const pct = parseFloat(st.pct);
      if (!(pct >= 0 && pct <= 100)) { toast("Type a percentage from 0 to 100"); pin.focus(); return; }
      save.disabled = true;
      try {
        const r = await post("/api/scores", { folder: s.folder, inst: st.inst, diff: st.diff, pct });
        try { localStorage.setItem("score_last", JSON.stringify({ inst: st.inst, diff: st.diff })); } catch (e) { /* not kept */ }
        close();
        if (r.best) { toast(r.was === null ? `Score saved: ${pctTxt(r.pct)}` : `New best! Up from ${pctTxt(r.was)}`); if (r.was !== null || r.pct >= 100) confetti(); }
        else toast(`Saved. Your best there is still ${pctTxt(r.was)}`);
        if (after) after();
      } catch (e) { save.disabled = false; toast(e.message); }
    };
  };
  draw();
}

// the drawer's list: everyone's best on this song
async function songScoresHTML(folder) {
  const rows = await api("/api/scores/song?" + qs({ folder }));
  return rows.length ? rows.map((r) => `<div class="item scorerow${pkey(r.name) === pkey(S.me.who) ? " me" : ""}">${avatar(r.name, "", "", true)}
      <div class="grow" style="min-width:0"><b class="link" data-user="${esc(r.name)}">${esc(r.name)}</b><div class="faint">${cap(r.diff)} ${r.inst}</div></div>
      <div class="pctcol"><b style="color:${pctColor(r.pct)}">${pctTxt(r.pct)}</b>${pctBar(r.pct)}</div></div>`).join("")
    : `<div class="empty">No scores on this song yet. Played it? Log yours.</div>`;
}

// a profile's averages: instrument by difficulty, from their best on each song
function scoreGridHTML(scores) {
  const cell = (rows, cls = "") => { const a = avgOf(rows);
    return a === null ? `<span class="sgc empty${cls}">–</span>` : `<span class="sgc${cls}"><b style="color:${pctColor(a)}">${pctTxt(a)}</b><small>${plural(rows.length, "song")}</small></span>`; };
  const of = (inst, diff) => scores.filter((s) => (!inst || s.inst === inst) && (!diff || s.diff === diff));
  const insts = INSTS.filter((i) => of(i).length);
  return `<div class="scoregrid" style="grid-template-columns:minmax(64px,auto) repeat(${DIFFS.length + 1},1fr)">
    <span></span>${DIFFS.map((d) => `<span class="sgh">${cap(d)}</span>`).join("")}<span class="sgh">All</span>
    ${insts.map((i) => `<span class="sgr">${cap(i)}</span>${DIFFS.map((d) => cell(of(i, d))).join("")}${cell(of(i), " tot")}`).join("")}
    ${insts.length > 1 ? `<span class="sgr">All</span>${DIFFS.map((d) => cell(of(null, d), " tot")).join("")}${cell(scores, " tot all")}` : ""}</div>`;
}

// ---------- bands ----------
const bandOp = (id, body) => post("/api/bands/" + encodeURIComponent(id), body);
const inBand = (b) => b.members.some((m) => pkey(m) === pkey(S.me.who));
const isFan = (b) => (b.fans || []).some((f) => pkey(f) === pkey(S.me.who));
const ROCK = `<svg class="rock" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 21c-2-1-3-3-3-6v-4c0-1 1-2 2-2s2 1 2 2V4c0-1 .8-2 2-2s2 1 2 2v6l1-.1V9c0-1 .8-1.8 1.8-1.8S16.6 8 16.6 9v1.4l.4-.4V4c0-1 .8-2 2-2s2 1 2 2v10c0 4-2 6-4 7z"/></svg>`;
const likeBtn = (b) => `<button class="likebtn${isFan(b) ? " on" : ""}" data-like="${esc(b.id)}" ${inBand(b) ? `disabled title="Your own band"` : `title="Rock on!"`}>${ROCK}<span>${(b.fans || []).length}</span></button>`;
const PARTS_ICON = { guitar: "Guitar", bass: "Bass", drums: "Drums", vocals: "Vocals" };

function wireLikes(root, after) {
  $$("[data-like]", root).forEach((x) => x.onclick = async (e) => {
    e.stopPropagation(); e.preventDefault();
    try { await bandOp(x.dataset.like, { op: "like" }); after(); } catch (err) { toast(err.message); }
  });
}

async function bandsHTML() {
  const list = (await api("/api/bands")).sort((a, b) => (b.fans || []).length - (a.fans || []).length || a.t - b.t);
  const top = list.length > 1 && (list[0].fans || []).length && (list[0].fans || []).length > (list[1].fans || []).length ? list[0].id : "";
  return `${list.length ? `<div class="people">${list.map((b) => `<div class="card bandcard link" data-band="${esc(b.id)}"><span class="bandlogo">${bandArt(b)}</span>
      <div class="grow" style="min-width:0"><b class="bandname">${esc(b.name)}</b>${b.genre ? `<div class="faint ellipsis">${esc(b.genre)}</div>` : ""}
      <div class="row wrap" style="gap:8px;margin:8px 0"><span class="avstack">${b.members.map((m) => avatar(m, "", "", false)).join("")}</span>
        ${inBand(b) ? `<span class="chip green">You're in it</span>` : ""}${b.id === top ? `<span class="chip yellow">Crowd favourite</span>` : ""}</div>
      <div class="faint">${plural(b.members.length, "member")} · ${plural(b.setlists.reduce((t, s) => t + s.n, 0), "song")}${b.record && b.record.wins ? ` · ${plural(b.record.wins, "battle")} won` : ""}</div></div>
      ${likeBtn(b)}</div>`).join("")}</div>`
    : `<div class="card empty">No bands yet. Start one below, then add your friends.</div>`}
    <div class="card"><h2>Start a band</h2>
      <div class="row" style="gap:8px"><input id="bandname" class="grow" maxlength="40" placeholder="Band name">
        <button class="btn" id="banddice" title="Random band name" aria-label="Random band name">${DICE}</button><button class="btn primary" id="bandnew">Start it</button></div>
      <p class="faint" style="margin-bottom:0">Stuck for a name? Roll the dice. You're the first member; add people, a logo and set lists on the band's page.</p></div>`;
}
function wireBands(body) {
  const go = async () => {
    try { const b = await post("/api/bands", { name: $("#bandname", body).value }); location.hash = "band?" + qs({ id: b.id }); }
    catch (e) { toast(e.message); }
  };
  $("#bandnew", body).onclick = go;
  $("#banddice", body).onclick = () => { $("#bandname", body).value = bandName(); };
  $("#bandname", body).onkeydown = (e) => { if (e.key === "Enter") go(); };
  wireLikes(body, () => renderParty(true));
}

// a silly backstory for the bio's dice
const BIO = {
  start: ["Formed in a basement after a power cut", "Met at a karaoke night that went too far", "Started as a dare at a sleepover", "Assembled by a mysterious stranger with a van",
    "Born when four kazoos weren't enough", "Got together to settle a bet about Free Bird", "Escaped from a high school talent show", "Fell out of a time machine in 1987"],
  sound: ["they play riffs loud enough to wake the neighbours", "their sound is best described as a blender full of thunder", "they only know power chords and they're proud of it",
    "every song is secretly about pizza", "the drummer has never once played in time and nobody minds", "they have exactly one slow song and it's still fast"],
  goal: ["Their dream is to headline the living room.", "Next stop: Expert difficulty.", "They will not rest until every note is green.", "Banned from three bowling alleys.",
    "Their fans call themselves the Strummers.", "Rumour has it the bassist is a raccoon."],
};
const GENRES = ["Garage rock", "Pop punk", "Stadium rock", "Nu metal", "Synthwave", "Grunge", "Yacht rock", "Space metal", "Emo", "Surf rock", "Thrash", "Indie", "Funk metal", "Polka punk"];
const bandBio = () => `${pickOne(BIO.start)}, ${pickOne(BIO.sound)}. ${pickOne(BIO.goal)}`;

function editBio(b, after) {
  const scrim = document.createElement("div"); scrim.className = "scrim pop";
  const m = document.createElement("div"); m.className = "modal card pop";
  m.innerHTML = `<h2 style="margin-top:0">About ${esc(b.name)}</h2>
    <div class="faint" style="margin-bottom:4px">Genre</div>
    <div class="row" style="gap:8px"><input id="bgenre" class="grow" maxlength="40" value="${esc(b.genre || "")}" placeholder="e.g. Garage rock" list="genres">
      <button class="btn" id="bgdice" aria-label="Random genre">${DICE}</button></div>
    <datalist id="genres">${GENRES.map((g) => `<option value="${g}">`).join("")}</datalist>
    <div class="faint" style="margin:12px 0 4px">The story so far</div>
    <textarea id="bbio" maxlength="300" rows="4" style="width:100%" placeholder="How did the band start?">${esc(b.bio || "")}</textarea>
    <div class="row" style="margin-top:12px;gap:8px"><button class="btn" id="bbdice">${DICE} Make one up</button><span class="grow"></span>
      <button class="btn" id="bbno">Cancel</button><button class="btn primary" id="bbok">Save</button></div>`;
  document.body.append(scrim, m);
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close; $("#bbno", m).onclick = close;
  $("#bgdice", m).onclick = () => { $("#bgenre", m).value = pickOne(GENRES); };
  $("#bbdice", m).onclick = () => { $("#bbio", m).value = bandBio(); };
  $("#bbok", m).onclick = async () => {
    try { await bandOp(b.id, { op: "bio", genre: $("#bgenre", m).value, bio: $("#bbio", m).value }); close(); toast("Saved"); after(); } catch (e) { toast(e.message); }
  };
}

// "make me a set": a set list built from the library for the band's parts
function makeSet(b, after) {
  const MOODS = [["warmup", "Warm-up", "Easy songs first, building up"], ["chill", "Chill", "Only the easiest songs"], ["shred", "Shred", "Only the hardest, saving the best for last"],
    ["favourites", "Favourites", "The members' hearted songs first"], ["random", "Random", "Anything goes"]];
  let mood = "warmup", minutes = 20;
  const scrim = document.createElement("div"); scrim.className = "scrim pop";
  const m = document.createElement("div"); m.className = "modal card pop";
  const draw = () => {
    m.innerHTML = `<h2 style="margin-top:0">Make me a set</h2>
      <div class="faint" style="margin-bottom:6px">How long?</div>
      <div class="tabs">${[10, 20, 30, 45, 60].map((n) => `<button class="${minutes === n ? "on" : ""}" data-min="${n}">${n} min</button>`).join("")}</div>
      <div class="faint" style="margin:14px 0 6px">What kind of set?</div>
      ${MOODS.map(([k, l, d]) => `<button class="moodopt${mood === k ? " on" : ""}" data-mood="${k}"><b>${l}</b><span class="faint">${d}</span></button>`).join("")}
      <p class="faint">Difficulty is for the parts the members play${Object.keys(b.roles || {}).length ? "" : " (guitar, bass and drums until members pick theirs)"}. You can change the set after.</p>
      <div class="row" style="justify-content:flex-end;gap:8px"><button class="btn" id="msno">Cancel</button><button class="btn primary" id="msok">Make it</button></div>`;
    $$("[data-min]", m).forEach((x) => x.onclick = () => { minutes = +x.dataset.min; draw(); });
    $$("[data-mood]", m).forEach((x) => x.onclick = () => { mood = x.dataset.mood; draw(); });
    $("#msno", m).onclick = close;
    $("#msok", m).onclick = async () => {
      try { const r = await post(`/api/bands/${encodeURIComponent(b.id)}/autoset`, { mood, minutes }); close(); toast("Set list made"); after(r.new); } catch (e) { toast(e.message); }
    };
  };
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close;
  draw();
  document.body.append(scrim, m);
}

// who plays what: each member's part of a song, red when it's harder than they like (or missing)
function partsHTML(b, s) {
  const roles = b.roles || {};
  const players = b.members.filter((mb) => (roles[pkey(mb)] || {}).inst);
  if (!players.length) return tiersHTML(s.tiers);
  return `<div class="tiers parts">${players.map((mb) => {
    const r = roles[pkey(mb)], v = (s.tiers || {})[r.inst], has = v && v !== "-1", hard = !has || +v > r.level;
    return `<span class="${hard ? "toohard" : ""}" title="${esc(mb)} on ${r.inst}${!has ? ": no part in this chart" : hard ? `: harder than ${r.level}` : ""}">${avatar(mb, "", "mini", false)}${r.inst} <b>${has ? esc(v) : "–"}</b></span>`;
  }).join("")}</div>`;
}

let bandSel = "", bandQ = "";
async function renderBand() {
  const id = hashArg("id");
  let b;
  try { [b] = await Promise.all([api("/api/bands/" + encodeURIComponent(id)), S.peopleList.length ? null : loadPeople()]); }
  catch (e) { page("Band", "", `<div class="card empty">${esc(e.message)}</div>`, `<button class="btn small" data-go="party">&larr; Friends</button>`); return; }
  if (view() !== "band" || hashArg("id") !== id) return;
  const me = pkey(S.me.who), member = inBand(b), lead = owner() || pkey(b.by) === me, edit = member || owner();
  if (!b.setlists.some((s) => s.id === bandSel)) bandSel = (b.setlists[0] || {}).id || "";
  const sl = b.setlists.find((s) => s.id === bandSel);
  const others = (S.peopleList || []).filter((p) => !b.members.some((m) => pkey(m) === pkey(p.name)));
  const roles = b.roles || {}, rec = b.record || { gigs: 0, wins: 0, history: [] }, fans = b.fans || [];
  page(esc(b.name), `Started by <b class="link" data-user="${esc(b.by)}">${esc(b.by)}</b>${b.genre ? ` · ${esc(b.genre)}` : ""}`, `
    <div class="card bandhero"><span class="bandlogo big${edit ? " link" : ""}" ${edit ? `id="logoimg" title="Edit the logo"` : ""}>${bandArt(b)}</span>
      <div class="grow" style="min-width:0">
        <div class="stats" style="margin-top:0"><span><b>${fans.length}</b> ${fans.length === 1 ? "fan" : "fans"}</span><span><b>${b.setlists.reduce((t, s) => t + s.songs.length, 0)}</b> songs</span>
          <span><b>${rec.gigs}</b> ${rec.gigs === 1 ? "gig" : "gigs"}</span><span><b>${rec.wins}</b> ${rec.wins === 1 ? "battle" : "battles"} won</span></div>
        ${b.bio ? `<p class="bio">${esc(b.bio)}</p>` : ""}
        <div class="row wrap" style="gap:8px;margin-top:12px">${likeBtn(b)}
          ${fans.length ? `<span class="avstack" title="Fans: ${esc(fans.join(", "))}">${fans.slice(0, 8).map((f) => avatar(f, "", "", true)).join("")}</span>` : ""}
          ${edit ? `<button class="btn small" id="logoedit">${b.logo || b.image ? "Edit logo" : "Make a logo"}</button><button class="btn small" id="bioedit">${b.bio || b.genre ? "Edit bio" : "Add a bio"}</button>` : ""}</div></div></div>
    <div class="card"><h2>Members</h2><div class="members">${b.members.map((m) => {
      const r = roles[pkey(m)] || {}, mine = pkey(m) === me;
      return `<div class="member">${avatar(m, "", "big")}
        <div style="min-width:0"><b class="link ellipsis" data-user="${esc(m)}">${esc(m)}</b>
          ${mine ? `<div class="row wrap rolepick"><select id="myinst" aria-label="What you play"><option value="">Plays…</option>${Object.entries(PARTS_ICON).map(([k, l]) => `<option value="${k}" ${r.inst === k ? "selected" : ""}>${l}</option>`).join("")}</select>
              ${r.inst ? `<select id="mylevel" aria-label="Hardest difficulty you like">${[0, 1, 2, 3, 4, 5, 6].map((n) => `<option value="${n}" ${(r.level ?? 6) === n ? "selected" : ""}>up to ${n}</option>`).join("")}</select>` : ""}</div>`
            : `<div class="faint">${r.inst ? `${PARTS_ICON[r.inst]} · up to ${r.level}` : pkey(m) === pkey(b.by) ? "Started it" : "Hasn't picked a part"}</div>`}</div>
        ${lead && !mine ? `<button class="btn small danger" data-kick="${esc(m)}" aria-label="Take ${esc(m)} out of the band">&#10005;</button>` : ""}</div>`;
    }).join("")}</div>
      ${edit && others.length ? `<div class="row wrap" style="gap:8px;margin-top:14px"><select id="addmem">${others.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join("")}</select>
        <button class="btn small" id="addmembtn">Add to the band</button></div>` : ""}</div>
    <div class="card"><div class="row spread wrap" style="gap:10px"><h2 style="margin:0">Set lists</h2>
        ${edit ? `<div class="row wrap" style="gap:6px"><button class="btn small primary" id="makeset">${DICE} Make me a set</button><button class="btn small" id="slnew">+ New set list</button></div>` : ""}</div>
      ${b.setlists.length ? `<div class="tabs" style="margin-top:12px">${b.setlists.map((s) => `<button class="${s.id === bandSel ? "on" : ""}" data-sl="${esc(s.id)}">${esc(s.name)} <span class="faint">${s.songs.length}</span></button>`).join("")}</div>` : ""}
      ${sl ? `<div class="row spread wrap" style="gap:10px;margin:14px 0 4px"><div><b>${esc(sl.name)}</b> <span class="faint">· ${plural(sl.songs.length, "song")}${sl.length ? ` · ${fmtLen(sl.length)}` : ""}</span></div>
          ${edit ? `<div class="row" style="gap:6px"><button class="btn small" id="slren">Rename</button><button class="btn small danger" id="sldel">Delete</button></div>` : ""}</div>
        ${sl.songs.length ? sl.songs.map((s, i) => `<div class="item setrow songrow${s.here ? " link" : ""}" ${s.here ? `data-song="${esc(s.folder)}" data-where="${s.where}"` : ""}>
            <span class="setno">${i + 1}</span>${coverHTML(s, "setcover", 120)}
            <div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title)}</div><div class="faint ellipsis">${esc(s.artist || "Unknown artist")}${s.length ? ` · ${fmtLen(s.length)}` : ""}</div>
              ${s.here ? partsHTML(b, s) : `<span class="chip red">Not in your library any more</span>`}</div>
            ${edit ? `<div class="row setbtns"><button class="btn small" data-mv="-1" data-i="${i}" aria-label="Move up" ${i ? "" : "disabled"}>&#8593;</button>
              <button class="btn small" data-mv="1" data-i="${i}" aria-label="Move down" ${i < sl.songs.length - 1 ? "" : "disabled"}>&#8595;</button>
              <button class="btn small danger" data-rm="${i}" aria-label="Take off the set list">&#10005;</button></div>` : ""}</div>`).join("")
          : `<div class="empty">No songs on this set list yet.${edit ? " Search below, tap <b>Make me a set</b>, or tap <b>+ Band set list</b> on any song." : ""}</div>`}
        ${edit ? `<div class="addsong"><input id="songq" type="search" placeholder="Add a song: search staging and Quickplay" value="${esc(bandQ)}" style="width:100%"><div id="songhits"></div></div>` : ""}`
      : `<div class="empty">No set lists yet.</div>`}</div>
    <div class="card"><div class="row spread wrap" style="gap:10px"><h2 style="margin:0">Gigs</h2><button class="btn small" id="togigs">Book a gig</button></div>
      ${rec.history.length ? rec.history.map((h) => `<div class="item link" data-gig="${esc(h.id)}"><span class="gigdot ${h.state}"></span>
          <div class="grow" style="min-width:0"><b class="ellipsis">${esc(h.name)}</b><div class="faint">${h.state === "live" ? "On now" : since(h.t)}${h.bands > 1 ? ` · ${plural(h.votes, "vote")}` : ""}</div></div>
          ${h.won ? `<span class="chip yellow">Won the battle</span>` : ""}</div>`).join("")
        : `<div class="faint" style="margin-top:8px">No gigs played yet.</div>`}</div>`,
    `<button class="btn small" data-go="party">&larr; Friends</button>${lead ? `<button class="btn small" id="bren">Rename</button><button class="btn small danger" id="bdel">Delete band</button>` : ""}${member ? `<button class="btn small" id="bleave">Leave</button>` : ""}`);

  const send = async (body, done) => {
    try { const r = await bandOp(id, body); if (r.deleted) { partyTab = "bands"; location.hash = "party"; return; } if (done) done(r); renderBand(); }
    catch (e) { toast(e.message); }
  };
  const ask = (q, v = "") => { const a = prompt(q, v); return a && a.trim() ? a.trim() : null; };
  wireLikes($("#main"), renderBand);
  $$("[data-sl]").forEach((x) => x.onclick = () => { bandSel = x.dataset.sl; renderBand(); });
  $$("[data-song]").forEach((r) => r.onclick = (e) => { if (!e.target.closest("button")) openReview(r.dataset.song, r.dataset.where === "quickplay"); });
  $$("[data-mv]").forEach((x) => x.onclick = () => send({ op: "song_move", setlist: bandSel, index: +x.dataset.i, step: +x.dataset.mv }));
  $$("[data-rm]").forEach((x) => x.onclick = () => send({ op: "song_remove", setlist: bandSel, index: +x.dataset.rm }));
  $$("[data-kick]").forEach((x) => x.onclick = () => { if (confirm(`Take ${x.dataset.kick} out of ${b.name}?`)) send({ op: "remove_member", name: x.dataset.kick }); });
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  const role = () => send({ op: "role", inst: $("#myinst").value, level: $("#mylevel") ? +$("#mylevel").value : 6 });
  if ($("#myinst")) $("#myinst").onchange = role;
  if ($("#mylevel")) $("#mylevel").onchange = role;
  on("#addmembtn", () => send({ op: "add_member", name: $("#addmem").value }, () => toast("Added to the band")));
  on("#makeset", () => makeSet(b, (sid) => { bandSel = sid; renderBand(); }));
  on("#slnew", () => { const n = ask("Name the new set list", "Set " + (b.setlists.length + 1)); if (n) send({ op: "setlist_new", name: n }, (r) => { bandSel = r.setlists[r.setlists.length - 1].id; }); });
  on("#slren", () => { const n = ask("Rename the set list", sl.name); if (n) send({ op: "setlist_rename", setlist: bandSel, name: n }); });
  on("#sldel", () => { if (confirm(`Delete the set list “${sl.name}”?`)) send({ op: "setlist_delete", setlist: bandSel }); });
  on("#bren", async () => { const n = await askBandName("Rename the band", b.name); if (n && n !== b.name) send({ op: "rename", name: n }); });
  on("#logoedit", () => editLogo(b, renderBand)); on("#logoimg", () => editLogo(b, renderBand));
  on("#bioedit", () => editBio(b, renderBand));
  on("#togigs", () => { partyTab = "gigs"; location.hash = "party"; });
  on("#bdel", () => { if (confirm(`Delete ${b.name} and all its set lists?`)) send({ op: "delete" }); });
  on("#bleave", () => { if (confirm(`Leave ${b.name}?`)) send({ op: "leave" }, () => toast(`You left ${b.name}`)); });

  const q = $("#songq");
  if (!q) return;
  let timer;
  const search = async () => {
    bandQ = q.value;
    const box = $("#songhits");
    if (!bandQ.trim()) { box.innerHTML = ""; return; }
    let hits;
    try { hits = await api("/api/songs/find?" + qs({ q: bandQ, limit: 12 })); } catch (e) { box.innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
    if (q.value !== bandQ) return;
    const onList = new Set(sl.songs.map((s) => s.key));
    box.innerHTML = hits.length ? hits.map((s) => `<div class="item">${coverHTML(s, "setcover small", 120)}
        <div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title || s.name)}</div><div class="faint ellipsis">${esc(s.artist || "Unknown artist")}</div></div>
        ${WHERE[s.where]}${onList.has(s.key) ? `<span class="faint">On the list</span>` : `<button class="btn small" data-addsong="${esc(s.folder)}">+ Add</button>`}</div>`).join("")
      : `<div class="faint" style="padding:8px 4px">No songs match.</div>`;
    $$("[data-addsong]", box).forEach((x) => x.onclick = () => send({ op: "song_add", setlist: bandSel, folder: x.dataset.addsong }, () => toast("Added to " + sl.name)));
  };
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(search, 200); };
  if (bandQ) { search(); q.focus(); }
}

// ---------- gigs: a night's lineup, played live, with a battle of the bands ----------
const gigOp = (id, body) => post("/api/gigs/" + encodeURIComponent(id), body);
document.addEventListener("click", (e) => {
  const g = e.target.closest("[data-gig]");
  if (g && !e.defaultPrevented && !e.target.closest("button")) location.hash = "gig?" + qs({ id: g.dataset.gig });
});
const GIG_WORDS = { a: ["Friday Night", "Saturday Night", "Midnight", "Basement", "Garage", "Thunder", "Sonic", "Amp", "Living Room", "Backyard", "Neon", "Full Volume"],
  b: ["Riot", "Bash", "Showdown", "Jam", "Massacre", "Spectacular", "Takeover", "Meltdown", "Fest", "Brawl", "Rumble", "Mayhem"] };
const gigName = () => pickOne([() => `${pickOne(GIG_WORDS.a)} ${pickOne(GIG_WORDS.b)}`, () => `The Great ${pickOne(GIG_WORDS.a)} ${pickOne(GIG_WORDS.b)}`,
  () => `${pickOne(GIG_WORDS.b)} on ${pickOne(BN.place)}`, () => `${pickOne(BN.adj)} ${pickOne(GIG_WORDS.b)}`])();
const GIG_STATE = { planned: ["", "Coming up"], live: ["red", "Live now"], done: ["", "Over"] };
const gigBand = (x) => ({ id: x.band, name: x.name, logo: x.logo, image: x.image });

async function gigsHTML() {
  const list = await api("/api/gigs");
  const live = list.filter((g) => g.state === "live"), planned = list.filter((g) => g.state === "planned"), done = list.filter((g) => g.state === "done");
  const row = (g) => `<div class="card gigcard link" data-gig="${esc(g.id)}"><div class="row spread" style="gap:8px"><b class="bandname">${esc(g.name)}</b><span class="chip ${GIG_STATE[g.state][0]}">${GIG_STATE[g.state][1]}</span></div>
      <div class="row wrap" style="gap:6px;margin:10px 0">${g.lineup.map((x) => `<span class="bandlogo tiny" title="${esc(x.name)}">${bandArt(gigBand(x))}</span>`).join("") || `<span class="faint">No bands yet</span>`}</div>
      <div class="faint">${plural(g.lineup.length, "band")} · put on by ${esc(g.by)}${g.state === "done" && g.winners.length ? ` · best band: ${esc(g.lineup.filter((x) => g.winners.includes(x.band)).map((x) => x.name).join(" & "))}` : ""}</div></div>`;
  return `${live.map((g) => { const x = g.lineup[g.slot] || {}; return `<div class="card livegig link" data-gig="${esc(g.id)}"><span class="bandlogo big">${x.band ? bandArt(gigBand(x)) : ""}</span>
      <div class="grow"><span class="chip red">Live now</span><h2 style="margin:8px 0 4px">${esc(g.name)}</h2><div>On stage: <b>${esc(x.name || "")}</b></div><div class="faint">Tap to follow along and vote for the best band</div></div></div>`; }).join("")}
    ${planned.length ? `<h3 class="sechead">Coming up</h3><div class="people">${planned.map(row).join("")}</div>` : ""}
    <div class="card"><h2>Put on a gig</h2>
      <div class="row" style="gap:8px"><input id="gigname" class="grow" maxlength="40" placeholder="Gig name, e.g. Friday Night Riot">
        <button class="btn" id="gigdice" title="Random gig name" aria-label="Random gig name">${DICE}</button><button class="btn primary" id="gignew">Make it</button></div>
      <p class="faint" style="margin-bottom:0">Add bands to the lineup and pick what each one plays. When the show starts, everyone can follow along and vote for the best band.</p></div>
    ${done.length ? `<h3 class="sechead">Past gigs</h3><div class="people">${done.map(row).join("")}</div>` : ""}`;
}
function wireGigs(body) {
  const go = async () => {
    try { const g = await post("/api/gigs", { name: $("#gigname", body).value }); location.hash = "gig?" + qs({ id: g.id }); } catch (e) { toast(e.message); }
  };
  $("#gignew", body).onclick = go;
  $("#gigdice", body).onclick = () => { $("#gigname", body).value = gigName(); };
  $("#gigname", body).onkeydown = (e) => { if (e.key === "Enter") go(); };
}

const songLine = (s, extra = "") => `${coverHTML(s, "setcover", 120)}<div class="grow" style="min-width:0"><div class="t ellipsis">${esc(s.title)}</div>
  <div class="faint ellipsis">${esc(s.artist || "Unknown artist")}${s.length ? ` · ${fmtLen(s.length)}` : ""}</div>${s.here ? tiersHTML(s.tiers) : ""}</div>${extra}`;

async function renderGig() {
  const id = hashArg("id");
  let g, bands;
  try { [g, bands] = await Promise.all([api("/api/gigs/" + encodeURIComponent(id)), api("/api/bands")]); }
  catch (e) { page("Gig", "", `<div class="card empty">${esc(e.message)}</div>`, `<button class="btn small" data-go="party">&larr; Friends</button>`); return; }
  if (view() !== "gig" || hashArg("id") !== id) return;
  const run = g.can_run, total = g.lineup.reduce((t, x) => t + x.length, 0);
  const actions = `<button class="btn small" data-go="party">&larr; Friends</button><button class="btn small" id="poster">Poster</button>${run ? `<button class="btn small" id="gren">Rename</button><button class="btn small danger" id="gdel">Delete</button>` : ""}`;
  const sub = `<span class="chip ${GIG_STATE[g.state][0]}">${GIG_STATE[g.state][1]}</span> Put on by <b class="link" data-user="${esc(g.by)}">${esc(g.by)}</b> · ${plural(g.lineup.length, "band")}${total ? ` · ${fmtLen(total)}` : ""}`;
  let body = "";
  if (g.state === "planned") {
    const free = bands.filter((b) => !g.lineup.some((x) => x.band === b.id));
    body = `<div class="card"><h2>Lineup</h2>${g.lineup.length ? g.lineup.map((x, i) => `<div class="item lineup">
        <span class="setno">${i + 1}</span><span class="bandlogo">${bandArt(gigBand(x))}</span>
        <div class="grow" style="min-width:0"><b class="link" data-band="${esc(x.band)}">${esc(x.name)}</b>
          ${run || x.mine ? `<div><select data-setfor="${i}" aria-label="Set list">${x.setlists.map((s) => `<option value="${esc(s.id)}" ${s.id === x.setlist ? "selected" : ""}>${esc(s.name)} (${s.n})</option>`).join("") || `<option value="">No set lists</option>`}</select></div>`
            : `<div class="faint">${esc(x.setlist_name || "No set list")}</div>`}
          <div class="faint">${plural(x.songs.length, "song")}${x.length ? ` · ${fmtLen(x.length)}` : ""}</div></div>
        <div class="row setbtns">${run ? `<button class="btn small" data-gmv="-1" data-i="${i}" ${i ? "" : "disabled"} aria-label="Earlier">&#8593;</button><button class="btn small" data-gmv="1" data-i="${i}" ${i < g.lineup.length - 1 ? "" : "disabled"} aria-label="Later">&#8595;</button>` : ""}
          ${run || x.mine ? `<button class="btn small danger" data-grm="${i}" aria-label="Take off the lineup">&#10005;</button>` : ""}</div></div>`).join("")
      : `<div class="empty">No bands on the lineup yet.</div>`}
      ${free.length ? `<div class="row wrap" style="gap:8px;margin-top:14px"><select id="addband">${free.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join("")}</select><button class="btn small" id="addbandbtn">Add to the lineup</button></div>`
        : bands.length ? "" : `<p class="faint">No bands yet: start one in Friends &rarr; Bands.</p>`}</div>
      ${run ? `<div class="card row spread wrap" style="gap:10px"><span>Ready? Starting the show locks the lineup and opens the voting.</span><button class="btn primary big" id="gstart" ${g.lineup.length ? "" : "disabled"}>Start the show</button></div>` : ""}`;
  } else {
    const x = g.lineup[g.slot] || g.lineup[0], live = g.state === "live";
    const votes = g.lineup.map((y) => `<button class="votebtn${g.my_vote === y.band ? " on" : ""}${g.winners.includes(y.band) && !live ? " won" : ""}" data-vote="${esc(y.band)}" ${y.mine ? "disabled title=\"Your band\"" : ""}>
        <span class="bandlogo tiny">${bandArt(gigBand(y))}</span><span class="grow ellipsis">${esc(y.name)}</span><b>${g.tally[y.band] || 0}</b></button>`).join("");
    const results = !live && g.winners.length ? `<div class="card winner"><span class="bandlogo big">${bandArt(gigBand(g.lineup.find((y) => y.band === g.winners[0])))}</span>
        <div class="grow"><div class="chip yellow">Best band tonight</div><h2 style="margin:8px 0 4px">${esc(g.lineup.filter((y) => g.winners.includes(y.band)).map((y) => y.name).join(" & "))}</h2>
        <div class="faint">${plural(g.votes, "vote")} in all</div></div></div>` : "";
    body = `${results}${live && x ? `<div class="card stage"><div class="row wrap" style="gap:18px;align-items:center"><span class="bandlogo huge">${bandArt(gigBand(x))}</span>
        <div class="grow" style="min-width:0"><span class="chip red">On stage</span><h2 style="margin:8px 0 2px">${esc(x.name)}</h2><div class="faint">${esc(x.setlist_name)} · song ${Math.min(g.song + 1, x.songs.length)} of ${x.songs.length}</div></div></div>
        ${x.songs[g.song] ? `<div class="item nowsong">${songLine(x.songs[g.song])}</div>` : `<div class="empty">This band has no songs on its set list.</div>`}
        <div class="row wrap" style="gap:8px;margin-top:12px"><button class="btn" id="prevsong" ${g.song > 0 ? "" : "disabled"}>&#9664; Back</button>
          <button class="btn primary grow" id="nextsong" ${x.songs.length ? "" : "disabled"}>${g.song < x.songs.length - 1 ? "Played it &#10003; Next song" : "Played it &#10003;"}</button>
          ${g.slot < g.lineup.length - 1 ? `<button class="btn" id="nextband">Next band &#9654;&#9654;</button>` : ""}</div></div>` : ""}
      ${g.lineup.map((y, i) => `<details class="card fold" ${live && i === g.slot ? "open" : ""}><summary><span class="bandlogo tiny">${bandArt(gigBand(y))}</span><h2>${esc(y.name)}</h2>
          <span class="faint">${live ? (i < g.slot ? "Done" : i === g.slot ? "On stage" : i === g.slot + 1 ? "Up next" : "Later") : `${y.done.length} of ${y.songs.length} played`}</span></summary>
        ${y.songs.map((s, k) => `<div class="item gigsong${y.done.includes(k) ? " played" : ""}${live && i === g.slot && k === g.song ? " now" : ""}">
          <button class="tick${y.done.includes(k) ? " on" : ""}" data-tick="${i}:${k}" aria-label="Played">&#10003;</button>${songLine(s, live ? `<button class="btn small" data-goto="${i}:${k}">Play this</button>` : "")}</div>`).join("") || `<div class="empty">No songs.</div>`}</details>`).join("")}
      <div class="card"><h2>${live ? "Vote for the best band" : "Battle of the bands"}</h2><p class="faint" style="margin-top:0">${live ? "One vote each; tap another band to change it. No voting for your own band!" : "The votes are in."}</p>
        <div class="votes">${votes}</div></div>
      ${run ? `<div class="card row spread wrap" style="gap:10px">${live ? `<span>All done?</span><button class="btn primary" id="gend">End the show</button>` : `<span>Play it again with a fresh lineup?</span><button class="btn" id="greopen">Run it again</button>`}</div>` : ""}`;
  }
  page(esc(g.name), sub, body, actions);

  const send = async (b2, done) => { try { const r = await gigOp(id, b2); if (r.deleted) { partyTab = "gigs"; location.hash = "party"; return; } if (done) done(r); renderGig(); } catch (e) { toast(e.message); } };
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on("#addbandbtn", () => send({ op: "add_band", band: $("#addband").value }));
  $$("[data-setfor]").forEach((x) => x.onchange = () => send({ op: "set_setlist", index: +x.dataset.setfor, setlist: x.value }));
  $$("[data-gmv]").forEach((x) => x.onclick = () => send({ op: "move_band", index: +x.dataset.i, step: +x.dataset.gmv }));
  $$("[data-grm]").forEach((x) => x.onclick = () => send({ op: "remove_band", index: +x.dataset.grm }));
  on("#gstart", () => send({ op: "start" }, () => confetti()));
  const cur = g.lineup[g.slot];
  on("#nextsong", async () => {
    await gigOp(id, { op: "tick", slot: g.slot, song: g.song, played: true }).catch((e) => toast(e.message));
    if (g.song < cur.songs.length - 1) send({ op: "goto", slot: g.slot, song: g.song + 1 }); else renderGig();
  });
  on("#prevsong", () => send({ op: "goto", slot: g.slot, song: g.song - 1 }));
  on("#nextband", () => send({ op: "goto", slot: g.slot + 1, song: 0 }));
  $$("[data-goto]").forEach((x) => x.onclick = () => { const [i, k] = x.dataset.goto.split(":").map(Number); send({ op: "goto", slot: i, song: k }); });
  $$("[data-tick]").forEach((x) => x.onclick = () => { const [i, k] = x.dataset.tick.split(":").map(Number); send({ op: "tick", slot: i, song: k, played: !x.classList.contains("on") }); });
  $$("[data-vote]").forEach((x) => x.onclick = () => send({ op: "vote", band: x.dataset.vote }, () => toast("Vote counted")));
  on("#gend", () => { if (confirm("End the show? Voting stays open after.")) send({ op: "end" }, () => confetti()); });
  on("#greopen", () => { if (confirm("Start this gig over? The votes and ticks are cleared.")) send({ op: "reopen" }); });
  on("#gren", async () => { const n = prompt("Rename the gig", g.name); if (n && n.trim()) send({ op: "rename", name: n.trim() }); });
  on("#gdel", () => { if (confirm(`Delete ${g.name}?`)) send({ op: "delete" }); });
  on("#poster", () => showPoster(g));
}

// ---------- tour poster: the lineup with every band's logo, in a few styles, saved as a picture ----------
const toDataURL = async (url) => { const b = await (await fetch(url)).blob(); return await new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result); f.readAsDataURL(b); }); };
const posterImgs = new Map();  // band picture url -> data url, so redrawing while picking options is quick
const posterImg = async (url) => { if (!posterImgs.has(url)) posterImgs.set(url, await toDataURL(url)); return posterImgs.get(url); };
function prand(seed) {  // the same "random" decorations every time for one gig
  let a = 0; for (const c of String(seed)) a = (a * 31 + c.charCodeAt(0)) | 0;
  return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
let measurer;  // text widths measured in the real font, so long names are squeezed to fit rather than cut off
const textW = (s, fs, font, f = {}) => { measurer = measurer || document.createElement("canvas").getContext("2d");
  measurer.font = `${f.italic ? "italic " : ""}${f.weight || "normal"} ${fs}px ${font}`; return measurer.measureText(String(s)).width + (f.ls || 0) * String(s).length; };
const fitAttr = (s, fs, max, font, f) => textW(s, fs, font, f) > max ? ` textLength="${max.toFixed(0)}" lengthAdjust="spacingAndGlyphs"` : "";
const IMPACT = "Impact, 'Arial Black', sans-serif";
// a plain one-line title; styles may draw their own (stacked words, ransom-note letters)
const plainTitle = (o) => (t, x, y, fs, w, anchor) => {  // one line, or two when a long name would get too small
  const fit = (str) => Math.min(fs, fs * w / textW(str, fs, o.font, o));
  let lines = [t], f = fit(t);
  const words = t.split(/\s+/);
  if (f < fs * .7 && words.length > 1) {
    let best;
    for (let k = 1; k < words.length; k++) { const two = [words.slice(0, k).join(" "), words.slice(k).join(" ")], f2 = Math.min(...two.map(fit)); if (!best || f2 > best[1]) best = [two, f2]; }
    if (best[1] > f) [lines, f] = best;
  }
  return { h: lines.length * f * 1.08 + f * .07, svg: lines.map((l, k) => `<text x="${x}" y="${(y + f * .58 + k * f * 1.08).toFixed(0)}" text-anchor="${anchor}" dominant-baseline="central" font-family="${o.font}" font-size="${f.toFixed(0)}"
  ${o.weight ? `font-weight="${o.weight}"` : ""} ${o.italic ? `font-style="italic"` : ""} fill="${o.fill}" ${o.stroke ? `stroke="${o.stroke}" stroke-width="${o.sw || 3}" paint-order="stroke"` : ""} ${o.filter ? `filter="${o.filter}"` : ""}${fitAttr(l, f, w, o.font, o)}>${esc(l)}</text>`).join("") };
};

const POSTER_STYLES = {
  arena: { label: "Arena", swatch: "linear-gradient(#1e1048, #3b0a2a)", head: IMPACT, body: "system-ui, sans-serif", text: "#fff", sub: "#c4b5fd", accent: "#8b5cf6",
    bg: (W, H) => `<defs><linearGradient id="pbg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1e1048"/><stop offset=".6" stop-color="#0c0d1a"/><stop offset="1" stop-color="#3b0a2a"/></linearGradient>
      <linearGradient id="ptx" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fde047"/><stop offset="1" stop-color="#f97316"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#pbg)"/>
      ${Array.from({ length: 18 }, (_, i) => { const a1 = i * Math.PI / 9, a2 = a1 + Math.PI / 18, p = (t) => `${(W / 2 + 1400 * Math.cos(t)).toFixed(0)},${(130 + 1400 * Math.sin(t)).toFixed(0)}`; return `<polygon points="${W / 2},130 ${p(a1)} ${p(a2)}" fill="#8b5cf6" opacity=".08"/>`; }).join("")}`,
    title: plainTitle({ font: IMPACT, fill: "url(#ptx)", stroke: "#0b0c18" }) },

  neon: { label: "Neon", swatch: "linear-gradient(#07021a, #ff2bd6)", head: "'Trebuchet MS', 'Arial Black', sans-serif", body: "'Trebuchet MS', sans-serif", text: "#fff", sub: "#22d3ee", accent: "#ff2bd6",
    nameFilter: "url(#glow2)",
    bg: (W, H, rnd) => { const hz = H * .58; return `<defs><linearGradient id="pbg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#07021a"/><stop offset=".58" stop-color="#1a0433"/><stop offset="1" stop-color="#2a0640"/></linearGradient>
        <filter id="glow" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
        <filter id="glow2" x="-10%" y="-50%" width="120%" height="200%"><feGaussianBlur stdDeviation="2.5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
      <rect width="${W}" height="${H}" fill="url(#pbg)"/>
      ${Array.from({ length: 70 }, () => `<circle cx="${(rnd() * W).toFixed(0)}" cy="${(rnd() * hz).toFixed(0)}" r="${(rnd() * 1.4 + .3).toFixed(1)}" fill="#fff" opacity="${(rnd() * .6 + .2).toFixed(2)}"/>`).join("")}
      <clipPath id="nsun"><rect width="${W}" height="${hz}"/></clipPath><circle cx="${W / 2}" cy="${hz}" r="${W * .28}" fill="#ff2bd6" opacity=".18" clip-path="url(#nsun)"/>
      <g stroke="#ff2bd6" stroke-width="1.5" opacity=".35">${Array.from({ length: 21 }, (_, i) => `<line x1="${W / 2}" y1="${hz}" x2="${(W / 2 + (i - 10) * W * .25).toFixed(0)}" y2="${H}"/>`).join("")}
        ${Array.from({ length: 9 }, (_, i) => { const y = hz + (H - hz) * Math.pow(i / 8, 1.8); return `<line x1="0" y1="${y.toFixed(0)}" x2="${W}" y2="${y.toFixed(0)}"/>`; }).join("")}</g>
      <rect x="10" y="10" width="${W - 20}" height="${H - 20}" rx="18" fill="none" stroke="#22d3ee" stroke-width="2" opacity=".6" filter="url(#glow2)"/>`; },
    title: plainTitle({ font: "'Trebuchet MS', 'Arial Black', sans-serif", weight: 900, italic: true, fill: "#fff", stroke: "#ff2bd6", sw: 4, filter: "url(#glow)" }) },

  punk: { label: "Punk", swatch: "linear-gradient(135deg, #efeadf 60%, #ff2e88 60%)", head: "'Arial Black', Impact, sans-serif", body: "'Courier New', monospace", text: "#111", sub: "#d6246e", accent: "#111",
    bg: (W, H, rnd) => `<rect width="${W}" height="${H}" fill="#efeadf"/>
      ${Array.from({ length: 260 }, () => `<rect x="${(rnd() * W).toFixed(0)}" y="${(rnd() * H).toFixed(0)}" width="${(rnd() * 3 + 1).toFixed(1)}" height="${(rnd() * 3 + 1).toFixed(1)}" fill="#000" opacity="${(rnd() * .25 + .05).toFixed(2)}"/>`).join("")}
      ${Array.from({ length: 5 }, () => `<rect x="-20" y="${(rnd() * H).toFixed(0)}" width="${W + 40}" height="${(rnd() * 14 + 2).toFixed(0)}" fill="#000" opacity=".05"/>`).join("")}
      <rect x="-30" y="${H - 120}" width="${W * .7}" height="34" fill="#ff2e88" opacity=".85" transform="rotate(-4 0 ${H - 120})"/>
      ${[[18, 18, -35], [W - 18, 18, 35], [18, H - 18, 35], [W - 18, H - 18, -35]].map(([x, y, r]) => `<rect x="${x - 45}" y="${y - 13}" width="90" height="26" fill="#f5e7a1" opacity=".75" transform="rotate(${r} ${x} ${y})"/>`).join("")}`,
    title: (t, x, y, fs, w, anchor, rnd) => {  // ransom note: every letter cut from a different magazine
      const fonts = ["Impact", "Georgia", "'Courier New'", "'Arial Black'", "'Times New Roman'", "'Trebuchet MS'"];
      const looks = [["#111", "#fff"], ["#ff2e88", "#111"], ["#fff", "#111"], ["#facc15", "#111"], ["#111", "#ff2e88"]];
      const words = t.split(/\s+/), lines = [];  // up to two lines
      if (t.length > 12 && words.length > 1) { let a = "", b = words.slice(); while (b.length > 1 && (a + " " + b[0]).trim().length <= t.length / 2 + 2) a = (a + " " + b.shift()).trim(); lines.push(a, b.join(" ")); } else lines.push(t);
      const longest = Math.max(...lines.map((l) => l.length)), f = Math.min(fs * 1.05, w / (longest * .78)), cw = f * .78;
      let svg = "";
      lines.forEach((l, li) => {
        const x0 = anchor === "middle" ? x - l.length * cw / 2 : x;
        [...l].forEach((ch, i) => {
          if (ch === " ") return;
          const [bgc, fg] = looks[Math.floor(rnd() * looks.length)], r = ((rnd() - .5) * 14).toFixed(1), cx = x0 + i * cw + cw / 2, cy = y + li * f * 1.1 + f * .55;
          svg += `<g transform="rotate(${r} ${cx.toFixed(0)} ${cy.toFixed(0)})"><rect x="${(cx - cw * .47).toFixed(0)}" y="${(cy - f * .52).toFixed(0)}" width="${(cw * .94).toFixed(0)}" height="${(f * 1.04).toFixed(0)}" fill="${bgc}" ${bgc === "#fff" ? `stroke="#111" stroke-width="1.5"` : ""}/>
            <text x="${cx.toFixed(0)}" y="${cy.toFixed(0)}" text-anchor="middle" dominant-baseline="central" font-family="${fonts[Math.floor(rnd() * fonts.length)]}" font-weight="700" font-size="${(f * (.72 + rnd() * .14)).toFixed(0)}" fill="${fg}">${esc(ch.toUpperCase())}</text></g>`;
        });
      });
      return { h: lines.length * f * 1.1, svg };
    } },

  retro: { label: "70s", swatch: "linear-gradient(#f3e3c3 50%, #e85d04 50%)", head: "Georgia, 'Times New Roman', serif", body: "Georgia, serif", text: "#3d0c02", sub: "#9d3c0b", accent: "#e85d04",
    bg: (W, H) => { const stripes = ["#6a040f", "#d00000", "#e85d04", "#f48c06", "#faa307"]; return `<rect width="${W}" height="${H}" fill="#f3e3c3"/>
      <defs><clipPath id="sun"><circle cx="${W / 2}" cy="150" r="125"/></clipPath></defs>
      <g clip-path="url(#sun)"><rect x="0" y="0" width="${W}" height="300" fill="#faa307"/>${Array.from({ length: 6 }, (_, i) => `<rect x="0" y="${160 + i * 20}" width="${W}" height="${4 + i * 2}" fill="#f3e3c3"/>`).join("")}</g>
      ${stripes.map((c, i) => `<rect x="0" y="${H - 34 - i * 14}" width="${W}" height="14" fill="${c}"/>`).join("")}
      ${stripes.map((c, i) => `<rect x="0" y="${8 + i * 7}" width="${W}" height="7" fill="${c}" opacity=".9"/>`).reverse().join("")}`; },
    footerFill: "#f3e3c3", footerY: (H) => H - 50, top: 72,
    title: plainTitle({ font: "Georgia, 'Times New Roman', serif", weight: 700, italic: true, fill: "#3d0c02", stroke: "#f3e3c3", sw: 6, k: .52 }) },

  metal: { label: "Metal", swatch: "linear-gradient(#000 55%, #b91c1c)", head: "'Old English Text MT', 'Engravers MT', 'Times New Roman', serif", body: "'Times New Roman', serif", text: "#e5e5e5", sub: "#ef4444", accent: "#b91c1c", letter: 2,
    bg: (W, H, rnd) => { let flame = `M0 ${H}`; for (let x = 0; x <= W; x += 20) flame += ` L${x} ${(H - 30 - rnd() * 70).toFixed(0)} L${x + 10} ${(H - 6 - rnd() * 20).toFixed(0)}`; flame += ` L${W} ${H}Z`;
      return `<defs><radialGradient id="pbg" cx=".5" cy=".12" r=".8"><stop offset="0" stop-color="#4a0909"/><stop offset=".55" stop-color="#0a0505"/><stop offset="1" stop-color="#000"/></radialGradient>
        <linearGradient id="ptx" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/><stop offset=".5" stop-color="#8a8a8a"/><stop offset=".55" stop-color="#d4d4d4"/><stop offset="1" stop-color="#f5f5f5"/></linearGradient>
        <linearGradient id="pfl" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#ea580c"/><stop offset=".6" stop-color="#b91c1c"/><stop offset="1" stop-color="#450a0a" stop-opacity="0"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#pbg)"/>
      <g stroke="#fff" opacity=".07">${Array.from({ length: 40 }, () => { const x = rnd() * W, y = rnd() * H, l = 20 + rnd() * 90; return `<line x1="${x.toFixed(0)}" y1="${y.toFixed(0)}" x2="${(x + l).toFixed(0)}" y2="${(y + l * .4).toFixed(0)}" stroke-width="${(rnd() + .3).toFixed(1)}"/>`; }).join("")}</g>
      <path d="${flame}" fill="url(#pfl)" opacity=".85"/>
      <rect x="14" y="14" width="${W - 28}" height="${H - 28}" fill="none" stroke="#7f1d1d" stroke-width="3"/><rect x="22" y="22" width="${W - 44}" height="${H - 44}" fill="none" stroke="#7f1d1d" stroke-width="1"/>`; },
    footStroke: "#000", footerFill: "#f5f5f5",
    title: plainTitle({ font: "'Old English Text MT', 'Engravers MT', 'Times New Roman', serif", fill: "url(#ptx)", stroke: "#7f1d1d", sw: 4, k: .6 }) },

  festival: { label: "Festival", swatch: "linear-gradient(#38bdf8, #f472b6, #fbbf24)", head: "'Arial Rounded MT Bold', 'Trebuchet MS', 'Arial Black', sans-serif", body: "'Trebuchet MS', sans-serif", text: "#fff", sub: "#fef3c7", accent: "#fff",
    nameStroke: "#4c1d95", subStroke: "#4c1d95",
    bg: (W, H) => { const flags = ["#f43f5e", "#facc15", "#22c55e", "#3b82f6", "#a855f7"]; return `<defs><linearGradient id="pbg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#38bdf8"/><stop offset=".55" stop-color="#f472b6"/><stop offset="1" stop-color="#fbbf24"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#pbg)"/>
      <circle cx="${W * .82}" cy="${H - 125}" r="70" fill="#fde68a" opacity=".8"/><circle cx="${W * .82}" cy="${H - 125}" r="98" fill="#fde68a" opacity=".2"/>
      <path d="M0 ${H - 110} Q ${W * .25} ${H - 190} ${W * .5} ${H - 120} T ${W} ${H - 140} V ${H} H 0Z" fill="#7c3aed" opacity=".55"/>
      <path d="M0 ${H - 60} Q ${W * .3} ${H - 120} ${W * .6} ${H - 70} T ${W} ${H - 80} V ${H} H 0Z" fill="#4c1d95" opacity=".7"/>
      <path d="M0 14 Q ${W / 2} 46 ${W} 14" fill="none" stroke="#fff" stroke-width="2"/>
      ${Array.from({ length: 14 }, (_, i) => { const t = (i + .5) / 14, x = t * W, y = 14 + 4 * 32 * t * (1 - t) / 1; return `<polygon points="${(x - 14).toFixed(0)},${y.toFixed(0)} ${(x + 14).toFixed(0)},${y.toFixed(0)} ${x.toFixed(0)},${(y + 30).toFixed(0)}" fill="${flags[i % flags.length]}"/>`; }).join("")}`; },
    top: 70,
    title: plainTitle({ font: "'Arial Rounded MT Bold', 'Trebuchet MS', 'Arial Black', sans-serif", weight: 900, fill: "#fff", stroke: "#4c1d95", sw: 7 }) },

  minimal: { label: "Minimal", swatch: "linear-gradient(90deg, #e11d48 30%, #f4f1ea 30%)", head: "'Helvetica Neue', Arial, sans-serif", body: "'Helvetica Neue', Arial, sans-serif", text: "#111", sub: "#666", accent: "#e11d48", align: "start",
    bg: (W, H) => `<rect width="${W}" height="${H}" fill="#f4f1ea"/><rect x="0" y="0" width="20" height="${H}" fill="#e11d48"/>
      <g stroke="#111" opacity=".06">${Array.from({ length: 6 }, (_, i) => `<line x1="${40 + i * (W - 80) / 5}" y1="0" x2="${40 + i * (W - 80) / 5}" y2="${H}"/>`).join("")}</g>`,
    title: (t, x, y, fs, w) => {  // Swiss: one word a line, big and tight
      const font = "'Helvetica Neue', Arial, sans-serif", words = t.split(/\s+/);
      while (words.length > 4) { let k = 0; for (let i = 1; i < words.length - 1; i++) if (words[i].length + words[i + 1].length < words[k].length + words[k + 1].length) k = i; words.splice(k, 2, words[k] + " " + words[k + 1]); }
      const f = Math.min(fs * 1.4, ...words.map((wd) => fs * w / textW(wd, fs, font, { weight: 900 })));
      return { h: words.length * f * .92 + 4, svg: words.map((wd, i) => `<text x="${x}" y="${(y + f * .8 + i * f * .92).toFixed(0)}" font-family="'Helvetica Neue', Arial, sans-serif" font-weight="900" font-size="${f.toFixed(0)}" letter-spacing="-1" fill="${i === words.length - 1 ? "#e11d48" : "#111"}">${esc(wd)}</text>`).join("") };
    } },
};
const POSTER_SIZES = { poster: ["Poster", 600, 900], square: ["Square", 600, 600], story: ["Story", 600, 1066] };
const posterDefaults = (g) => ({
  style: "arena", size: "poster", logos: true, setnames: true, counts: true, songs: false, headliner: false,
  top: "RockWizard presents", when: new Date((g.started || g.t) * 1000).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }), where: "",
  foot: g.lineup.length > 1 ? "Battle of the bands · vote in RockWizard" : "Live in YARG",
});

async function posterSVG(g, o = posterDefaults(g)) {
  const st = POSTER_STYLES[o.style] || POSTER_STYLES.arena, [, W, H] = POSTER_SIZES[o.size] || POSTER_SIZES.poster, rnd = prand(g.id + o.style);
  const left = st.align === "start", cx = left ? 40 : W / 2, anchor = left ? "start" : "middle", tw = W - 80;
  let y = st.top || 44, head = "";
  if (o.top) { head += `<text x="${cx}" y="${y}" text-anchor="${anchor}" font-family="${st.body}" font-size="18" letter-spacing="5" fill="${st.sub}" ${st.subStroke ? `stroke="${st.subStroke}" stroke-width="3" paint-order="stroke"` : ""}${fitAttr(o.top.toUpperCase(), 18, tw, st.body, { ls: 5 })}>${esc(o.top.toUpperCase())}</text>`; y += 22; }
  const name = g.name.toUpperCase(), T = st.title(name, cx, y, o.size === "square" ? 60 : 72, W - 70, anchor, rnd);
  head += T.svg; y += T.h + 14;
  const info = [o.when, o.where].filter(Boolean).join(" · ");
  if (info) { head += `<text x="${cx}" y="${y + 12}" text-anchor="${anchor}" font-family="${st.body}" font-size="22" fill="${st.text}" ${st.nameStroke ? `stroke="${st.nameStroke}" stroke-width="4" paint-order="stroke"` : ""}${fitAttr(info, 22, tw, st.body)}>${esc(info)}</text>`; y += 38; }
  head += `<rect x="40" y="${y}" width="${W - 80}" height="3" fill="${st.accent}"/>`; y += 22;

  const footY = st.footerY ? st.footerY(H) : H - 40, bottom = (o.foot ? footY - 30 : H - 40);
  const order = o.headliner ? g.lineup.slice().reverse() : g.lineup, n = order.length || 1;
  const slot = Math.min(o.songs ? 210 : 160, (bottom - y) / n), size = o.logos ? Math.min(120, slot - 16) : 0;
  const rows = await Promise.all(order.map(async (x, i) => {
    const y0 = y + Math.max(0, (bottom - y - n * slot) / 2) + i * slot;
    const art = !o.logos ? "" : x.image
      ? `<image href="${await posterImg(`/api/bands/${encodeURIComponent(x.band)}/image?v=${x.image}`)}" x="40" y="${y0.toFixed(0)}" width="${size}" height="${size}" preserveAspectRatio="xMidYMid meet"/>`
      : logoSVG(gigBand(x)).replace('<svg viewBox="0 0 160 160"', `<svg x="40" y="${y0.toFixed(0)}" width="${size}" height="${size}" viewBox="0 0 160 160"`);
    const tx = o.logos ? 60 + size : left ? 40 : W / 2, ta = o.logos || left ? "start" : "middle", room = o.logos ? W - 40 - tx : tw;
    const big = Math.max(18, Math.min(i === 0 ? 40 : 30, slot * (i === 0 ? .32 : .26)));
    const sub = [o.setnames && x.setlist_name, o.counts && x.songs.length && plural(x.songs.length, "song"), o.counts && x.length && fmtLen(x.length)].filter(Boolean).join(" · ");
    // song titles, wrapped onto as many lines as the slot has room for
    const lines = [];
    if (o.songs && x.songs.length) {
      const most = Math.max(1, Math.floor((slot - big - (sub ? 26 : 0) - 24) / 17));
      let cur = "";
      for (const s of x.songs.map((s) => s.title || s.name || "")) {
        const add = cur ? `${cur} · ${s}` : s;
        if (textW(add, 13, st.body) > room && cur) { lines.push(cur); cur = s; } else cur = add;
        if (lines.length >= most) break;
      }
      if (cur && lines.length < most) lines.push(cur);
      if (lines.length >= most && x.songs.map((s) => s.title || s.name).join(" · ").length > lines.join(" · ").length) lines[lines.length - 1] = lines[lines.length - 1].replace(/ · [^·]*$/, "") + " …";
    }
    const block = big + (sub ? 26 : 0) + lines.length * 17, top = (o.logos ? y0 + size / 2 : y0 + slot / 2 - 8) - block / 2;
    const stroke = (c, w) => c ? ` stroke="${c}" stroke-width="${w}" paint-order="stroke"` : "";
    return `${art}<text x="${tx}" y="${(top + big * .5).toFixed(0)}" text-anchor="${ta}" font-family="${st.head}" font-size="${big.toFixed(0)}" fill="${st.text}" dominant-baseline="central" letter-spacing="${st.letter || 0}"${stroke(st.nameStroke, 5)}${st.nameFilter ? ` filter="${st.nameFilter}"` : ""}${fitAttr(x.name.toUpperCase(), big, room, st.head, { ls: st.letter, weight: st.headWeight })}>${esc(x.name.toUpperCase())}</text>
      ${sub ? `<text x="${tx}" y="${(top + big + 18).toFixed(0)}" text-anchor="${ta}" font-family="${st.body}" font-size="16" fill="${st.sub}"${stroke(st.subStroke, 3)}${fitAttr(sub, 16, room, st.body)}>${esc(sub)}</text>` : ""}
      ${lines.map((l, k) => `<text x="${tx}" y="${(top + big + (sub ? 26 : 0) + 14 + k * 17).toFixed(0)}" text-anchor="${ta}" font-family="${st.body}" font-size="13" fill="${st.text}" opacity=".85"${stroke(st.subStroke, 3)}${fitAttr(l, 13, room, st.body)}>${esc(l)}</text>`).join("")}`;
  }));
  const foot = o.foot ? `<text x="${cx}" y="${footY}" text-anchor="${anchor}" font-family="${st.body}" font-size="18" letter-spacing="3" fill="${st.footerFill || st.sub}" ${st.footStroke || st.subStroke ? `stroke="${st.footStroke || st.subStroke}" stroke-width="4" paint-order="stroke"` : ""}${fitAttr(o.foot.toUpperCase(), 18, tw, st.body, { ls: 3 })}>${esc(o.foot.toUpperCase())}</text>` : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${st.bg(W, H, rnd)}${head}${rows.join("")}${foot}</svg>`;
}

async function showPoster(g) {
  const keyOf = "poster_" + g.id;
  let o = posterDefaults(g);
  try { o = { ...o, ...JSON.parse(localStorage.getItem("poster_style") || "{}"), ...JSON.parse(localStorage.getItem(keyOf) || "{}") }; } catch (e) { /* defaults */ }
  const keep = () => { try { localStorage.setItem(keyOf, JSON.stringify(o)); localStorage.setItem("poster_style", JSON.stringify({ style: o.style, size: o.size })); } catch (e) { /* not kept */ } };
  const scrim = document.createElement("div"); scrim.className = "scrim";
  const m = document.createElement("div"); m.className = "modal card avmodal postmodal";
  const field = (k, label, ph) => `<label class="pfield"><span class="faint">${label}</span><input data-po="${k}" value="${esc(o[k])}" placeholder="${esc(ph)}" maxlength="60"></label>`;
  const check = (k, label) => `<label class="pcheck"><input type="checkbox" data-pc="${k}" ${o[k] ? "checked" : ""}> ${label}</label>`;
  m.innerHTML = `<div class="avtop"><div class="row spread"><h2 style="margin:0">Poster</h2><button class="btn small" id="px">Close</button></div>
      <div class="poster"><span class="spinner"></span></div></div>
    <div class="avbody">
      <div class="avsec"><div class="faint">Style</div><div class="pstyles">${Object.entries(POSTER_STYLES).map(([k, s]) =>
        `<button class="pstyle${o.style === k ? " on" : ""}" data-pst="${k}"><span style="background:${s.swatch}"></span>${s.label}</button>`).join("")}</div></div>
      <div class="avsec"><div class="faint">Shape</div><div class="tabs">${Object.entries(POSTER_SIZES).map(([k, [l]]) =>
        `<button class="${o.size === k ? "on" : ""}" data-psz="${k}">${l}</button>`).join("")}</div></div>
      <div class="avsec"><div class="faint">Words</div>${field("top", "Top line", "RockWizard presents")}${field("when", "When", "Friday night")}${field("where", "Where", "The basement, Mike's garage…")}${field("foot", "Bottom line", "Free entry · bring snacks")}</div>
      <div class="avsec"><div class="faint">Show</div><div class="pchecks">${check("logos", "Band logos")}${check("setnames", "Set list names")}${check("counts", "Song count and length")}${check("songs", "Song titles")}${check("headliner", "Headliner on top (last band first)")}</div></div>
    </div>
    <div class="avfoot"><button class="btn" id="preset">Reset</button><span class="grow"></span><button class="btn primary" id="psave" disabled>Save picture</button></div>`;
  document.body.append(scrim, m);
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close; $("#px", m).onclick = close;
  let svg = "", n = 0;
  const draw = async () => {
    const mine = ++n;
    let s2;
    try { s2 = await posterSVG(g, o); } catch (e) { $(".poster", m).innerHTML = `<p class="chip red">${esc(e.message)}</p>`; return; }
    if (mine !== n) return;  // a newer pick is already drawing
    svg = s2; $(".poster", m).innerHTML = svg; $("#psave", m).disabled = false;
  };
  const pick = (sel, attr, k) => $$(sel, m).forEach((b) => b.onclick = () => { o[k] = b.dataset[attr]; $$(sel, m).forEach((x) => x.classList.toggle("on", x === b)); keep(); draw(); });
  pick("[data-pst]", "pst", "style"); pick("[data-psz]", "psz", "size");
  let t;
  $$("[data-po]", m).forEach((x) => x.oninput = () => { o[x.dataset.po] = x.value.trim(); keep(); clearTimeout(t); t = setTimeout(draw, 250); });
  $$("[data-pc]", m).forEach((x) => x.onchange = () => { o[x.dataset.pc] = x.checked; keep(); draw(); });
  $("#preset", m).onclick = () => { try { localStorage.removeItem(keyOf); } catch (e) { /* fine */ } close(); showPoster(g); };
  $("#psave", m).onclick = async () => {
    try {
      const [, W, H] = POSTER_SIZES[o.size] || POSTER_SIZES.poster;
      const img = new Image();
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
      await img.decode();
      const c = document.createElement("canvas"); c.width = W * 2; c.height = H * 2;
      c.getContext("2d").drawImage(img, 0, 0, W * 2, H * 2);
      const blob = await new Promise((r) => c.toBlob(r, "image/png"));
      const file = new File([blob], `${g.name.replace(/[^\w\- ]+/g, "").trim() || "gig"} poster.png`, { type: "image/png" });
      if (navigator.canShare && navigator.canShare({ files: [file] })) { await navigator.share({ files: [file], title: g.name }); return; }
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = file.name; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } catch (e) { if (e.name !== "AbortError") toast("Couldn't save the poster: " + e.message); }
  };
  draw();
}

// from a song's drawer: pick one of your bands' set lists
async function pickSetlist(s) {
  let list;
  try { list = (await api("/api/bands")).filter((b) => inBand(b) || owner()); } catch (e) { toast(e.message); return; }
  const scrim = document.createElement("div"); scrim.className = "scrim pop";
  const m = document.createElement("div"); m.className = "modal card pop";
  const close = () => { scrim.remove(); m.remove(); };
  scrim.onclick = close;
  m.innerHTML = `<div class="row spread"><h2 style="margin:0">Add to a set list</h2><button class="btn small" id="pkx">Close</button></div>
    <p class="faint">${esc(s.title || s.name)}</p>
    ${list.length ? list.map((b) => `<div style="margin-top:10px"><b>${esc(b.name)}</b>${b.setlists.length ? b.setlists.map((sl) =>
      `<div class="item"><span class="grow">${esc(sl.name)} <span class="faint">· ${plural(sl.n, "song")}</span></span><button class="btn small" data-pb="${esc(b.id)}" data-ps="${esc(sl.id)}">+ Add</button></div>`).join("")
      : `<div class="faint">No set lists yet.</div>`}</div>`).join("")
      : `<p>You're not in a band yet.</p><button class="btn primary" id="pkstart">Start a band</button>`}`;
  document.body.append(scrim, m);
  $("#pkx", m).onclick = close;
  const st = $("#pkstart", m); if (st) st.onclick = () => { close(); closeDrawer(); partyTab = "bands"; location.hash = "party"; };
  $$("[data-pb]", m).forEach((x) => x.onclick = async () => {
    try { await bandOp(x.dataset.pb, { op: "song_add", setlist: x.dataset.ps, folder: s.folder }); toast("Added to the set list"); close(); }
    catch (e) { toast(e.message); }
  });
}

const isPhone = () => /iPhone|iPad|Android/i.test(navigator.userAgent);
const standalone = () => !!navigator.standalone || matchMedia("(display-mode: standalone)").matches;
const HOME_STEPS = `<ol class="steps"><li><b>iPhone:</b> in Safari tap <b>Share</b>, then <b>Add to Home Screen</b>.</li>
  <li><b>Android:</b> in Chrome tap the <b>&#8942;</b> menu, then <b>Add to Home screen</b>.</li></ol>`;
// Invite someone: on a phone (they scan a code) or with a RockWizard of their own (you send a link)
function inviteChooser() {
  const [m, close] = dialog(`<h2 style="margin-top:0">Invite someone</h2>
    <button class="btn inviteopt" id="invphone"><b>On a phone</b><span>They scan a code with their camera and type their name. Songs they add carry it.</span></button>
    <button class="btn inviteopt" id="invhub"><b>With their own RockWizard</b><span>You send a link that links your two apps: you see each other's cards, songs and scores.</span></button>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn" data-close>Cancel</button></div>`);
  $("#invphone", m).onclick = () => { close(); phoneInvite(); };
  $("#invhub", m).onclick = () => { close(); showInvite(""); };
}
async function phoneInvite() {
  let inv;
  try { inv = await api("/api/invite"); } catch (e) { toast(e.message); return; }
  const codes = inv.codes || [];
  const [m] = dialog(`<h2 style="margin-top:0">Invite someone on a phone</h2>
    ${codes.length ? `<p class="muted" style="margin-top:0">They scan a code with their phone's camera, type their name, and they're in. Songs they add carry their name.</p>
      <div class="row wrap" style="align-items:flex-start;gap:24px">${codes.map((c, i) => `<div class="invcode">
        <div class="qr" data-i="${i}">${c.qr}</div><b>${esc(c.label)}</b>
        <p class="faint" style="margin:4px 0 10px">${esc(c.hint)}</p>
        <button class="btn primary small showbig" data-i="${i}">Show it big</button></div>`).join("")}</div>
      ${codes.some((c) => c.kind !== "wifi") ? "" : `<p class="faint">This code works on your home Wi-Fi. To join from away from home, switch on <b>Reach my RockWizard from anywhere</b> in Me &rarr; Account.</p>`}`
      : `<p class="muted">No network address found for this PC, so there's no code to show.</p>`}
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn primary" data-close>Done</button></div>`);
  wireInvite(m);
}
function wireInvite(body) {
  body.querySelectorAll(".showbig").forEach((b) => b.onclick = () => {
    const box = b.closest(".invcode");
    const el = document.createElement("div"); el.className = "qrbig";
    el.innerHTML = `<h1>Scan to join RockWizard</h1><div class="qr">${$(".qr", box).innerHTML}</div><p class="muted">${esc($("b", box).textContent)}. Point your phone's camera at the code. Tap anywhere to close.</p>`;
    el.onclick = () => el.remove();
    document.body.append(el);
  });
}
// a nudge on phones that are still using it in the browser
function homeTip() {
  let seen = false;
  try { seen = !!localStorage.getItem("a2hs"); } catch (e) { /* asked again next time */ }
  if (!isPhone() || standalone() || seen || !$("#main .top")) return;
  $("#main .top").insertAdjacentHTML("afterend", `<div class="card tip" id="a2hs"><div class="row spread"><b>Add RockWizard to your home screen</b><button class="btn small" id="a2hsx">Got it</button></div>${HOME_STEPS}</div>`);
  $("#a2hsx").onclick = () => { try { localStorage.setItem("a2hs", "1"); } catch (e) { /* not kept */ } $("#a2hs").remove(); };
}

// ---------- watch the chart: a note highway that plays along with the song ----------
const FRET_COLORS = ["#22c55e", "#ef4444", "#eab308", "#3b82f6", "#f97316"], DRUM_COLORS = ["#ef4444", "#eab308", "#3b82f6", "#22c55e"];
const HW_AHEAD = 2.3;  // seconds of notes on screen
let hw = null;
const fixCount = (st) => Object.values(st.fix).reduce((n, m) => n + m.size, 0);
const fixSplit = (st) => { let f = 0, c = 0; Object.values(st.fix).forEach((m) => m.forEach((v) => { if (v.op === "ok") c++; else f++; })); return [f, c]; };
const SEC_NUDGES = [["busy", "Fewer notes"], ["between", "Fewer notes between chords"], ["sparse", "More notes"],
  ["chords_big", "Smaller chords"], ["chords_small", "Bigger chords"], ["holds_long", "Shorter holds"],
  ["holds_short", "Longer holds"], ["frets_jumpy", "Frets follow the melody"]];
const SEC_DRUMS = new Set(["busy", "sparse"]);
const SPOT_Q = { note: "Does this note belong here?", frets: "Are these the right frets?", missing: "Is a note missing here?" };
function closeHighway(force = false) {
  if (!hw) return;
  const n = fixCount(hw);
  if (n && !force && !confirm(`You have ${n} unsaved fix${n === 1 ? "" : "es"} or check${n === 1 ? "" : "s"}. Close without saving them?`)) return;
  cancelAnimationFrame(hw.raf);
  if (hw.audio) { hw.audio.pause(); hw.audio.removeAttribute("src"); hw.audio.load(); }
  document.removeEventListener("keydown", hw.onKey);
  window.removeEventListener("pointermove", hw.onMove);
  window.removeEventListener("pointerup", hw.onUp);
  hw.el.remove();
  hw = null;
}
// show: {part, from, to, review} opens it on a stretch a check flagged; review asks about each note there
async function openHighway(s, show) {
  closeHighway(true); stopPreview(); if (listening) listening.pause();
  const el = document.createElement("div"); el.className = "hw";
  el.innerHTML = `<div class="hw-top"><div class="grow ellipsis"><b>${esc(s.title || s.name)}</b> <span class="faint">${esc(s.artist || "")}</span></div>
      <div class="tabs" id="hwparts"></div><button class="btn small" id="hwx">Close</button></div>
    <div class="hw-stage"><canvas></canvas><div class="hw-msg"><span class="spinner"></span></div></div>
    <div class="hw-fix" id="hwfix" hidden></div>
    <div class="hw-ctl"><button class="btn primary" id="hwplay" disabled>Play</button><span id="hwtime" class="faint">0:00</span>
      <input type="range" id="hwseek" min="0" max="1" step="0.05" value="0" aria-label="Position in the song"><span id="hwlen" class="faint"></span></div>`;
  document.body.append(el);
  // fix: per part, the fixes not saved yet (key -> edit); sel: the chord picked to fix; undo: earlier states
  // check: {i} while stepping through check spots (chc.spots); seen: per part, the spots dealt with
  const st = hw = { el, audio: null, raf: 0, playing: false, at: 0, t0: 0, part: "", notes: [], fix: {}, sel: null, undo: [], geo: null,
    spots: null, check: null, seen: {}, finding: false, stopAt: null, sec: null, drag: null };
  const msg = $(".hw-msg", el), cv = $("canvas", el), ctx = cv.getContext("2d"), bar = $("#hwfix", el);
  $("#hwx", el).onclick = () => closeHighway();
  let data;
  try { data = await api("/api/chart?" + qs({ folder: s.folder })); }
  catch (e) { msg.innerHTML = `<span class="chip red">${esc(e.message)}</span>`; return; }
  if (hw !== st) return;
  const parts = ["guitar", "bass", "drums"].filter((k) => (data.parts[k] || []).length);
  if (!parts.length) { msg.innerHTML = `<span class="chip">This chart has no guitar, bass or drums part to show.</span>`; return; }
  msg.remove();
  // every note remembers what it is in the chart file: "t<tick>", or "a<n>" for one added here
  // and, on guitar and bass, how it's played (n[7]: chc.preview's hammer-on codes, "" a plain strum),
  // with the sustain and that code as the chart has them (n[8], n[9]) to know when a fix is undone
  let added = 0;
  const mark = (k) => { const hp = (data.hopo || {})[k] || {}; data.parts[k].forEach((n) => { n[4] = "t" + n[3]; n[7] = hp[n[3]] || ""; n[8] = n[2]; n[9] = n[7]; }); };
  parts.forEach((k) => { mark(k); st.fix[k] = new Map(); st.seen[k] = new Set(); });
  st.spots = data.spots ? data.spots.spots || {} : null;
  const setPart = (k) => {
    st.part = k; st.notes = data.parts[k]; st.sel = null; st.check = null;
    $("#hwparts", el).innerHTML = parts.map((p) => `<button class="${p === k ? "on" : ""}" data-part="${p}">${p}</button>`).join("");
    $$("[data-part]", el).forEach((b) => b.onclick = () => setPart(b.dataset.part));
    fixBar();
  };
  const len = data.length, seek = $("#hwseek", el), play = $("#hwplay", el);
  seek.max = len; $("#hwlen", el).textContent = mmss(len);
  // one audio file, the stems mixed by the server: separate files seek on their own and drift apart.
  // It keeps the time, so the highway waits while it loads.
  const audio = st.audio = new Audio("/api/chart/audio?" + qs({ folder: s.folder }));
  audio.preload = "auto";
  audio.onwaiting = () => { if (st.playing) play.textContent = "Loading…"; };
  audio.onplaying = () => { if (st.playing) play.textContent = "Pause"; };
  audio.onended = () => { if (st.playing) pause(); };
  audio.onerror = () => { if (hw === st) { toast("Couldn't load this song's audio"); if (st.playing) play.textContent = "Pause"; } };
  const now = () => {
    if (!st.playing) return st.at;
    return audio.error ? st.at + (performance.now() - st.t0) / 1000 : audio.currentTime;
  };
  const pause = () => {
    st.at = now(); st.playing = false; st.stopAt = null; audio.pause(); play.textContent = "Play";
    if (st.check && spotNow()) { const n = spotChord(spotNow()); st.sel = n ? n[4] : null; }
    fixBar();
  };
  const start = () => {
    if (st.at >= len - 0.2) st.at = 0;
    st.sel = null;
    st.t0 = performance.now(); st.playing = true; play.textContent = audio.readyState >= 3 ? "Pause" : "Loading…";
    audio.currentTime = st.at;
    audio.play().catch(() => {});
    fixBar();
  };
  const toggle = () => (st.playing ? pause() : start());
  play.disabled = false; play.onclick = toggle;
  let dragging = false;
  // while paused only the highway moves; the audio is lined up when it plays again
  const goTo = (t) => { st.at = Math.max(0, Math.min(len, t)); st.t0 = performance.now(); if (st.playing) audio.currentTime = st.at; };
  seek.oninput = () => { dragging = true; if (st.playing) audio.pause(); goTo(Number(seek.value)); };  // quiet while dragging
  seek.onchange = () => { dragging = false; if (st.playing) audio.play().catch(() => {}); };

  // ---- tap-to-fix (the owner, on RockWizard's own charts): pause, tap a note, change its lanes ----
  const drumsNow = () => st.part === "drums";
  const LANE_KEYS = () => (drumsNow() ? [["Kick", "#f59e0b"], ["Red", DRUM_COLORS[0]], ["Yellow", DRUM_COLORS[1]], ["Blue", DRUM_COLORS[2]], ["Green", DRUM_COLORS[3]]]
    : [["Green", FRET_COLORS[0]], ["Red", FRET_COLORS[1]], ["Yellow", FRET_COLORS[2]], ["Blue", FRET_COLORS[3]], ["Orange", FRET_COLORS[4]]]);
  const selNote = () => (st.sel ? st.notes.find((n) => n[4] === st.sel) : null);
  const snapshot = () => { st.undo.push({ part: st.part, notes: st.notes.map((n) => n.slice()), fix: new Map([...st.fix[st.part]].map(([k, v]) => [k, { ...v }])), sel: st.sel }); if (st.undo.length > 200) st.undo.shift(); };
  const record = (n, mask, why) => {  // what the file note n becomes (mask 0: it goes); why: what asked for it
    const m = st.fix[st.part], sp = spotNow();
    const tag = (e) => (why ? { ...e, spot: why } : sp && Math.abs(n[0] - sp.t) < 0.3 ? { ...e, spot: sp.kind } : e);
    for (const [k, v] of m) if (v.op === "ok" && (v.tick === n[3] || (v.time !== undefined && Math.abs(v.time - n[0]) < 0.09))) m.delete(k);
    const forced = n[7] === "H" || n[7] === "S" ? { hopo: hopoSet(n[7]) } : {};
    if (n[4][0] === "a") {
      if (mask) m.set(n[4], tag({ op: "add", time: n[0], mask, ...(n[2] > 0 ? { hold: n[2] } : {}), ...(n[6] ? { toms: n[6] } : {}), ...forced })); else m.delete(n[4]);
      return;
    }
    const holdCh = Math.abs(n[2] - n[8]) > 0.005, hopoCh = hopoSet(n[7]) !== hopoSet(n[9]);
    if (mask === (n[5] ?? n[1]) && !holdCh && !hopoCh) m.delete(n[4]);  // back to how the chart has it
    else m.set(n[4], tag(mask ? { op: "set", tick: n[3], mask, ...(holdCh ? { hold: n[2] } : {}), ...(hopoCh ? { hopo: hopoSet(n[7]) } : {}) }
      : { op: "delete", tick: n[3] }));
  };
  // ---- sustains and hammer-ons (guitar and bass) ----
  const hopoSet = (code) => (code === "H" ? "hopo" : code === "S" ? "strum" : code === "T" ? "tap" : "auto");
  const autoCode = (n) => (n[4][0] !== "t" ? "" : n[9] === "S" ? "h" : n[9] === "H" ? "" : n[9]);  // what the game does unforced
  const beatAt = (t) => {  // the beat a time falls on, fractions included
    const b = data.beats || []; if (b.length < 2) return t * 2;
    let lo = 0, hi = b.length - 1; while (lo < hi - 1) { const m = (lo + hi) >> 1; b[m] <= t ? lo = m : hi = m; }
    return lo + (t - b[lo]) / (b[lo + 1] - b[lo]);
  };
  const timeAtBeat = (x) => { const b = data.beats || []; if (b.length < 2) return x / 2; const i = Math.max(0, Math.min(b.length - 2, Math.floor(x))); return b[i] + (x - i) * (b[i + 1] - b[i]); };
  const holdFor = (n, beats) => {  // seconds of sustain: so many beats, or up to a 16th before the next chord
    if (beats === "next") { const nx = st.notes.find((x) => x[0] > n[0] + 0.001); return nx ? Math.max(0, timeAtBeat(beatAt(nx[0]) - 0.25) - n[0]) : 0; }
    return beats ? timeAtBeat(beatAt(n[0]) + beats) - n[0] : 0;
  };
  const setHold = (n, hold) => {
    snapshot();
    if (n[5] === undefined && n[4][0] === "t") n[5] = n[1];
    n[2] = Math.max(0, Math.round(hold * 1000) / 1000); record(n, n[1]); fixBar();
  };
  const setHopo = (n, v) => {
    if (n[7] === "T") return;
    snapshot();
    if (n[5] === undefined && n[4][0] === "t") n[5] = n[1];
    n[7] = v === "hopo" ? "H" : v === "strum" ? "S" : autoCode(n); record(n, n[1]); fixBar();
  };
  const setMask = (n, mask) => {
    snapshot();
    if (n[5] === undefined && n[4][0] === "t") n[5] = n[1];  // the chart's own lanes, to know when a fix is undone by hand
    record(n, mask);
    if (mask) n[1] = mask;
    else { st.notes.splice(st.notes.indexOf(n), 1); st.sel = null; }
    fixBar();
  };
  const addAt = (t, bit) => {
    snapshot();
    const n = [Math.round(t * 1000) / 1000, 1 << bit, 0, null, "a" + (++added)];
    let i = 0; while (i < st.notes.length && st.notes[i][0] < n[0]) i++;
    st.notes.splice(i, 0, n);
    record(n, n[1]); st.sel = n[4]; fixBar();
  };
  const undo = () => {
    const u = st.undo.pop(); if (!u) return;
    if (u.part !== st.part) setPart(u.part);
    data.parts[u.part].splice(0, data.parts[u.part].length, ...u.notes);
    st.fix[u.part] = u.fix; st.sel = u.sel; fixBar();
  };
  // ---- section feedback (chc.sections): say what's off in a stretch; it comes back as unsaved fixes ----
  const secOpen = () => {
    if (st.playing) pause();
    const t = now(), named = (data.redo && data.redo.sections) || [];
    const hold = named.find((x) => x.from <= t + 0.5 && t + 0.5 < x.to);
    st.sec = { from: hold ? hold.from : Math.max(0, t), to: hold ? hold.to : Math.min(len, t + 12), text: "", picked: new Set(),
      step: 1, nudges: [], applied: false, said: "", where: hold ? hold.name : "" };
    st.sec.near = { from: st.sec.from, to: st.sec.to };
    if (data.claude) Object.assign(st.sec, { whole: true, from: 0, to: len, where: "" });  // the whole song until a stretch is marked
    st.sel = null; st.check = null; fixBar();
  };
  const secApply = (r) => {  // the proposal in place of the old notes, as one undo step
    const sec = st.sec;
    if (sec.applied) { undo(); sec.applied = false; }
    const ch = r.change; if (!ch) return;
    snapshot();
    ch.remove.forEach((tick) => {
      const n = st.notes.find((x) => x[3] === tick && x[4][0] === "t"); if (!n) return;
      if (n[5] === undefined) n[5] = n[1];
      record(n, 0, "section"); st.notes.splice(st.notes.indexOf(n), 1);
    });
    ch.add.forEach(([t, mask, hold, toms]) => {
      const n = [t, mask, hold || 0, null, "a" + (++added)]; if (toms) n[6] = toms;
      let i = 0; while (i < st.notes.length && st.notes[i][0] < t) i++;
      st.notes.splice(i, 0, n); record(n, mask, "section");
    });
    sec.applied = true; st.sel = null;
  };
  const secTry = async (step) => {
    const sec = st.sec; if (!sec) return;
    const text = ($("#sectext", bar) || { value: sec.text }).value; sec.text = text;
    if (data.claude && !step && text.trim()) {
      const quick = SEC_NUDGES.filter(([k]) => sec.picked.has(k)).map(([, label]) => label).join(", ");
      sec.text = [text.trim(), quick].filter(Boolean).join(". ");
      return secAsk();
    }
    sec.busy = true; fixBar();
    let r;
    try { r = await post("/api/chart/section", { folder: s.folder, part: st.part, from: sec.from, to: sec.to, text, nudges: [...sec.picked], step: step || undefined }); }
    catch (e) { sec.busy = false; toast(e.message); fixBar(); return; }
    if (st.sec !== sec) return;
    sec.busy = false; if (r.from !== sec.from || r.to !== sec.to) sec.whole = false; sec.from = r.from; sec.to = r.to; sec.step = r.step; sec.nudges = r.nudges || [];
    if (r.where) sec.where = r.where;
    sec.listen = !!r.listen;
    if (r.listen) { sec.said = "RockWizard needs to listen to this song again first (a minute or two). Then try again."; fixBar(); return; }
    if (!r.change) { if (sec.applied) { undo(); sec.applied = false; } sec.said = r.message || ""; fixBar(); return; }
    secApply(r);
    const ch = r.change, moved = ch.before === ch.after ? `${ch.remove.length} note${ch.remove.length === 1 ? "" : "s"} changed` : `${ch.before} → ${ch.after} notes`;
    sec.said = `${r.labels.join(" + ")}${r.step > 1 ? ` (×${r.step})` : ""}: ${moved}.` + (ch.remove.length || ch.add.length ? " Play to hear it." : " Nothing needed changing there; try More.") + (r.later ? " " + r.later : "");
    goTo(sec.from - 1); fixBar();
  };
  // words go to Claude when it's on (the quick picks alone are RockWizard's own, at once); the answer comes back here
  const secAsk = async (again) => {
    const sec = st.sec, text = sec.text.trim();
    if (!text) { toast("Say what's still off first"); return; }
    if (st.fix[st.part].size && !sec.applied) { toast("Save or undo your own fixes first"); return; }
    if (sec.applied) { undo(); sec.applied = false; }
    sec.busy = true; fixBar();
    try {
      const id = again ? (await post("/api/songfixes/" + again, { state: "waiting", more: text })).id
        : (await post("/api/songfixes", { folder: s.folder, part: st.part, text, ...(!sec.whole ? { from: sec.from, to: sec.to }
          : /\b(?:here|this (?:part|section|bit|riff|solo|fill|spot))\b/i.test(text) ? sec.near : {}) })).id;
      sec.ask = { id, part: st.part, state: "waiting" }; sec.said = ""; sec.text = ""; fixSeen.add(secSeen); fixWatch(id);
    } catch (e) { toast(e.message); }
    sec.busy = false; fixBar();
  };
  const secSeen = async (got) => {
    if (hw !== st) { fixSeen.delete(secSeen); return; }
    const sec = st.sec, r = sec && sec.ask && got.requests.find((x) => x.id === sec.ask.id);
    if (!r || r.state === sec.ask.state) return;
    sec.ask = { ...r, note: fixNote(r, got.auto) };
    if (r.state === "fixed") await secReload(r.part);
    if (hw === st) fixBar();
  };
  const secReload = async (k) => {  // the chart as it is on disk now
    try {
      const d = await api("/api/chart?" + qs({ folder: s.folder }));
      if (hw !== st) return;
      data.hopo = d.hopo || data.hopo; data.beats = d.beats || data.beats; data.parts[k] = d.parts[k] || []; mark(k);
      st.fix[k] = new Map(); st.undo = st.undo.filter((u) => u.part !== k); st.sel = null;
      if (st.part === k) setPart(k);
    } catch (e) { toast(e.message); }
  };
  const secClose = (keep) => {
    if (!keep && st.sec && st.sec.applied) undo();
    st.sec = null; fixBar();
  };
  // ---- drag a note to another lane (or time) ----
  const moveNote = (n, mask, t) => {
    snapshot();
    if (n[5] === undefined && n[4][0] === "t") n[5] = n[1];
    if (Math.abs(t - n[0]) < 0.03) { record(n, mask); n[1] = mask; st.sel = n[4]; }
    else {
      record(n, 0); st.notes.splice(st.notes.indexOf(n), 1);
      const m = [Math.round(t * 1000) / 1000, mask, n[2], null, "a" + (++added)];
      if (n[7] === "H" || n[7] === "S") m[7] = n[7];
      let i = 0; while (i < st.notes.length && st.notes[i][0] < m[0]) i++;
      st.notes.splice(i, 0, m); record(m, mask); st.sel = m[4];
    }
    fixBar();
  };
  const shifted = (mask, by) => {  // a chord moved `by` lanes over, or null when it would fall off the board
    if (drumsNow()) { const pads = mask & 30, out = by > 0 ? pads << by : pads >> -by; return (out & ~30) || bitsOf(out) !== bitsOf(pads) ? null : out | (mask & 1); }
    if (mask & 32) return null;  // an open note has no lane to move to
    const out = by > 0 ? mask << by : mask >> -by;
    return out & ~31 || bitsOf(out) !== bitsOf(mask) ? null : out;
  };
  const bitsOf = (m) => { let k = 0; while (m) { k += m & 1; m >>= 1; } return k; };
  const step = (dir) => {  // the next or previous chord, brought to just above the strike line
    const base = selNote() ? selNote()[0] : now() + 0.5;
    const list = dir > 0 ? st.notes.filter((n) => n[0] > base + 0.001) : st.notes.filter((n) => n[0] < base - 0.001);
    const n = dir > 0 ? list[0] : list[list.length - 1];
    if (!n) return;
    st.sel = n[4]; goTo(n[0] - 0.5); fixBar();
  };
  const partSpots = () => (st.spots && st.spots[st.part]) || [];
  function spotNow() { return st.check ? partSpots()[st.check.i] || null : null; }
  function spotChord(sp) {  // the chart's chord at a spot (none for a "missing" one)
    if (!sp || sp.kind === "missing") return null;
    let best = null;
    for (const n of st.notes) if (Math.abs(n[0] - sp.t) < 0.09 && (!best || Math.abs(n[0] - sp.t) < Math.abs(best[0] - sp.t))) best = n;
    return best;
  }
  const goSpot = (i) => {
    if (st.playing) pause();
    const list = partSpots();
    st.check = { i: Math.max(0, Math.min(i, list.length)) };
    const sp = spotNow(), n = spotChord(sp);
    st.sel = n ? n[4] : null;
    if (sp) goTo(sp.t - 0.5);
    fixBar();
  };
  const looksRight = () => {
    const sp = spotNow(); if (!sp) return;
    const m = st.fix[st.part], n = spotChord(sp), key = "ok" + st.check.i;
    const touched = [...m.values()].some((v) => v.op !== "ok" && Math.abs((v.time ?? (st.notes.find((x) => x[3] === v.tick) || [Infinity])[0]) - sp.t) < 0.3);
    if (!touched) {
      if (sp.kind === "missing") { if (!st.notes.some((x) => Math.abs(x[0] - sp.t) < 0.09)) m.set(key, { op: "ok", time: sp.t, spot: sp.kind }); }
      else if (n && n[4][0] === "t") m.set(key, { op: "ok", tick: n[3], spot: sp.kind });
    }
    st.seen[st.part].add(st.check.i); goSpot(st.check.i + 1);
  };
  const hearSpot = () => {  // a couple of seconds before the spot, stopping just after it
    const sp = spotNow(); if (!sp) return;
    goTo(sp.t - 2); st.stopAt = sp.t + 0.8; start();
  };
  const findSpots = async () => {
    try { await post("/api/chart/spots", { folder: s.folder }); } catch (e) { toast(e.message); return; }
    st.finding = true; fixBar(); toast("Finding check spots. It's in the queue and takes a minute or two.");
    pollSpots();
  };
  const pollSpots = async () => {
    while (hw === st && st.finding) {
      await new Promise((r) => setTimeout(r, 4000));
      if (hw !== st) return;
      try {
        const r = await api("/api/chart?" + qs({ folder: s.folder }));
        if (r.spots) { st.spots = r.spots.spots || {}; st.finding = false; toast("Check spots are ready"); fixBar(); }
        else if (!r.spots_job) { st.finding = false; toast("Couldn't find check spots for this song"); fixBar(); }
      } catch (e) { /* server busy or restarting */ }
    }
  };
  const save = async () => {
    const todo = parts.filter((k) => st.fix[k].size);
    for (const k of todo) {
      try {
        const r = await post("/api/chart/fix", { folder: s.folder, part: k, edits: [...st.fix[k].values()] });
        data.hopo = r.hopo || data.hopo; data.beats = r.beats || data.beats;
        data.parts[k] = r.parts[k] || []; mark(k);
        st.fix[k] = new Map();
        const said = [r.fixes ? `${r.fixes} fix${r.fixes === 1 ? "" : "es"}` : "", r.checked ? `${r.checked} check${r.checked === 1 ? "" : "s"}` : ""].filter(Boolean).join(" and ");
        toast(`Saved ${said} on ${k}.${r.fixes ? " The old chart is in chart backups." : ""}`);
      } catch (e) { toast(e.message); return; }
    }
    const was = st.check;
    st.undo = []; st.sel = null; setPart(st.part);
    if (was) goSpot(was.i);
  };
  const HOLDS = [[0, "None"], [0.5, "½ beat"], [1, "1 beat"], [2, "2 beats"], [4, "4 beats"], ["next", "To next note"]];
  const noteOpts = (n) => {  // sustain and hammer-on for the picked guitar or bass chord
    let lit = false;
    const holds = HOLDS.map(([b, label]) => {
      const h = holdFor(n, b), on = !lit && (b === 0 ? n[2] === 0 : Math.abs(h - n[2]) < 0.03), off = b === "next" && h < holdFor(n, 0.4);
      if (on) lit = true;
      return `<button class="chipbtn${on ? " on" : ""}" data-hold="${b}"${off ? " disabled" : ""}>${label}</button>`;
    }).join("");
    const how = n[7] === "H" ? "hopo" : n[7] === "S" ? "strum" : "auto", auto = autoCode(n);
    const play = n[7] === "T" ? `<span class="faint">A tap note</span>`
      : [["auto", `Auto${n[4][0] === "t" ? (auto === "h" ? " (hammer-on)" : " (strum)") : ""}`], ["hopo", "Hammer-on"], ["strum", "Strum"]]
        .map(([v, label]) => `<button class="chipbtn${how === v ? " on" : ""}" data-hopo="${v}" title="H switches">${label}</button>`).join("");
    return `<div class="row wrap hw-opts"><span class="faint">Sustain${n[2] > 0 ? ` ${n[2].toFixed(2)} s` : ""}</span>${holds}</div>
      <div class="row wrap hw-opts"><span class="faint">Play as</span>${play}</div>`;
  };
  function fixBar() {
    if (!data.fixable) return;
    const n = selNote(), count = fixCount(st), [nf, nc] = fixSplit(st), keys = LANE_KEYS();
    const bit = (i) => (drumsNow() ? i : i);  // the buttons are in mask-bit order for both
    const list = partSpots(), sp = spotNow(), left = list.length - st.seen[st.part].size;
    bar.hidden = false;
    const q = sp ? (drumsNow() && sp.kind === "frets" ? "Are these the right pads?" : SPOT_Q[sp.kind]) : "";
    const banner = !st.check ? ""
      : sp ? `<div class="hw-spot"><b>Spot ${st.check.i + 1} of ${list.length}</b><span>${q}</span><span class="grow"></span>
          <button class="btn small" id="sphear">Hear it</button><button class="btn small" id="spback"${st.check.i ? "" : " disabled"}>Back</button>
          <button class="btn small" id="spskip">Skip</button><button class="btn small primary" id="spok" title="Enter">Looks right</button>
          <button class="btn small" id="spstop">Stop</button></div>`
      : `<div class="hw-spot"><b>That's all ${list.length} spots.</b><span>${count ? "Save to keep your fixes and checks." : ""}</span><span class="grow"></span>
          <button class="btn small" id="spback">Back</button><button class="btn small" id="spstop">Stop</button></div>`;
    const entry = st.check || st.playing ? ""
      : st.finding ? `<span class="faint">Finding check spots…</span>`
      : st.spots === null ? `<button class="btn small" id="spfind" title="The model listens to the song again and picks the moments it was least sure about">Find check spots</button>`
      : list.length ? `<button class="btn small" id="spgo">Check spots (${left > 0 ? left : list.length})</button>` : "";
    const fixWord = (k) => (k === 1 ? "fix" : "fixes"), checkWord = (k) => (k === 1 ? "check" : "checks");
    const saveLabel = nf && nc ? `Save ${nf} ${fixWord(nf)}, ${nc} ${checkWord(nc)}` : nf ? `Save ${nf} ${fixWord(nf)}` : `Save ${nc} ${checkWord(nc)}`;
    const sec = st.sec;
    if (sec && sec.ask) {  // sent to Claude: how it's going, then the answer
      const r = sec.ask, busy = fixBusy(r);
      bar.innerHTML = `<div class="hw-sec"><div class="row wrap" style="gap:8px">${busy ? `<span class="spinner"></span>` : ""}<b>${busy ? "Claude is on it" : r.state === "fixed" ? "Fixed. Play it to hear" : r.state === "cant" ? "The chart was left as it was" : "Called off"}</b></div>
        <div class="sec-said">${esc(busy ? r.note || "This can take a few minutes. You can keep watching, or close this: the answer is on the song's page too." : r.reply || "")}${r.change && r.state === "fixed" ? `<div class="faint">${esc(r.change)}</div>` : ""}</div>
        ${busy ? "" : `<textarea id="sectext" rows="1" maxlength="600" placeholder="What's still off?">${esc(sec.text)}</textarea>`}
        <div class="row wrap" style="gap:8px"><span class="grow"></span>${busy ? "" : `${r.state === "fixed" && r.backup ? `<button class="btn small" id="secback">Undo</button>` : ""}<button class="btn small" id="secmore2">Still not right</button>`}
          <button class="btn small primary" id="secok">${busy ? "Hide" : "Done"}</button></div></div>`;
      const tx = $("#sectext", bar); if (tx) tx.oninput = () => { sec.text = tx.value; };
      $("#secok", bar).onclick = () => { st.sec = null; fixBar(); };
      const again = $("#secmore2", bar), back = $("#secback", bar);
      if (again) again.onclick = () => secAsk(r.id);
      if (back) back.onclick = async () => {
        back.disabled = true;
        try { await post(`/api/songfixes/${r.id}/undo`, {}); await secReload(r.part); toast("The old chart is back"); st.sec = null; } catch (e) { toast(e.message); }
        fixBar();
      };
      return;
    }
    if (sec) {
      const named = (data.redo && data.redo.sections) || [];
      const offer = SEC_NUDGES.filter(([k]) => !drumsNow() || SEC_DRUMS.has(k));
      bar.innerHTML = `<div class="hw-sec">
        <div class="row wrap" style="gap:8px"><b>${sec.whole ? "What's off?" : "What's off in this section?"}</b><span class="faint">${sec.whole ? "Whole song" : `${esc(sec.where ? sec.where + " · " : "")}${mmss(sec.from) || "0:00"}–${mmss(sec.to)}`} · ${esc(st.part)}</span><span class="grow"></span>
          <button class="btn small" id="secA" title="Start the section where the highway is now">Start here</button>
          <button class="btn small" id="secB" title="End the section where the highway is now">End here</button>
          ${named.length ? `<select id="secname" aria-label="A named section"><option value="">Pick a section…</option>${named.map((x, i) => `<option value="${i}">${esc(x.name)} (${mmss(x.from)})</option>`).join("")}</select>` : ""}</div>
        <textarea id="sectext" rows="2" maxlength="600" placeholder="Say it in your own words, e.g. the chorus at 1:40 is way too busy, too many notes between the chords">${esc(sec.text)}</textarea>
        <div class="row wrap" style="gap:6px">${offer.map(([k, label]) => `<button class="chipbtn${sec.picked.has(k) ? " on" : ""}" data-nudge="${k}">${label}</button>`).join("")}</div>
        ${sec.said ? `<div class="sec-said">${esc(sec.said)}</div>` : ""}
        <div class="row wrap" style="gap:8px"><span class="grow"></span>
          ${sec.listen ? `<button class="btn small" id="spfind2">Listen again</button>` : ""}
          ${sec.applied ? `<button class="btn small" id="secless"${sec.step > 1 ? "" : " disabled"}>Less</button><button class="btn small" id="secmore"${sec.step < 4 ? "" : " disabled"}>More</button>` : ""}
          <button class="btn small" id="secx">${sec.applied ? "Undo it" : "Cancel"}</button>
          ${sec.applied ? `<button class="btn small" id="secdone">Done</button>` : ""}
          <button class="btn small primary" id="secgo2"${sec.busy ? " disabled" : ""}>${sec.busy ? "Working…" : "Fix it"}</button></div></div>
        <div class="row" style="gap:8px;margin-left:auto">${count ? `<button class="btn small primary" id="fxsave">${saveLabel}</button>` : ""}</div>`;
      const keepText = () => { const tx = $("#sectext", bar); if (tx) sec.text = tx.value; };
      $$("[data-nudge]", bar).forEach((b) => b.onclick = () => { keepText(); const k = b.dataset.nudge; sec.picked.has(k) ? sec.picked.delete(k) : sec.picked.add(k); fixBar(); });
      const tx = $("#sectext", bar);
      if (tx) tx.oninput = () => { sec.text = tx.value; };  // kept as you type, so a redraw of this panel (play, pause, a finished check) can't lose it
      const on2 = (id, f) => { const b = $(id, bar); if (b) b.onclick = f; };
      on2("#secA", () => { keepText(); sec.from = now(); if (sec.whole) { sec.whole = false; sec.to = Math.min(len, sec.from + 12); } if (sec.to <= sec.from) sec.to = Math.min(len, sec.from + 12); sec.where = ""; fixBar(); });
      on2("#secB", () => { keepText(); sec.to = now(); if (sec.whole) { sec.whole = false; sec.from = Math.max(0, sec.to - 12); } if (sec.to <= sec.from) sec.from = Math.max(0, sec.to - 12); sec.where = ""; fixBar(); });
      const pick = $("#secname", bar);
      if (pick) pick.onchange = () => { keepText(); const x = named[Number(pick.value)]; if (x) { sec.whole = false; sec.from = x.from; sec.to = x.to; sec.where = x.name; goTo(x.from - 1); } fixBar(); };
      on2("#secgo2", () => secTry());
      on2("#secmore", () => secTry(sec.step + 1));
      on2("#secless", () => secTry(sec.step - 1));
      on2("#secx", () => secClose(false));
      on2("#secdone", () => secClose(true));
      on2("#spfind2", () => { sec.listen = false; sec.said = "Listening again. It's in the queue; try again when it's done."; findSpots(); });
      on2("#fxsave", save);
      return;
    }
    const secBtn = !st.check && !st.playing && data.redo ? `<button class="btn small" id="secgo" title="Say what's off in a stretch of the song, and it's charted again that way">Something off?</button>` : "";
    bar.innerHTML = `${banner}` + (st.playing && !count && !st.check ? `<span class="faint">Pause to fix notes.</span>`
      : `${n && !st.playing ? `<div class="hw-note"><div class="row wrap" style="gap:6px">${keys.map(([name, c], i) => `<button class="lanebtn${n[1] & (1 << bit(i)) ? " on" : ""}" data-lane="${i}" style="--c:${c}" title="${name} (${i + 1})">${name}</button>`).join("")}
          <button class="btn small" id="fxdel" title="Delete">Delete</button></div>${drumsNow() ? "" : noteOpts(n)}</div>`
        : `<span class="faint">${st.playing ? "" : st.check ? (sp && sp.kind === "missing" ? "Tap a lane at the yellow line to add the missing note." : "") : "Tap a note to fix it, drag it to move it, or tap an empty spot on a lane to add one. ← → step through notes."}</span>`}
      <div class="row" style="gap:8px;margin-left:auto">${secBtn}${entry}${st.undo.length ? `<button class="btn small" id="fxundo">Undo</button>` : ""}
        ${count ? `<button class="btn small primary" id="fxsave">${saveLabel}</button>` : ""}</div>`);
    $$("[data-lane]", bar).forEach((b) => b.onclick = () => { const x = selNote(); if (x) setMask(x, x[1] ^ (1 << Number(b.dataset.lane))); });
    const on = (id, f) => { const b = $(id, bar); if (b) b.onclick = f; };
    on("#fxdel", () => { const x = selNote(); if (x) setMask(x, 0); });
    $$("[data-hold]", bar).forEach((b) => b.onclick = () => { const x = selNote(), v = b.dataset.hold; if (x) setHold(x, holdFor(x, v === "next" ? v : Number(v))); });
    $$("[data-hopo]", bar).forEach((b) => b.onclick = () => { const x = selNote(); if (x) setHopo(x, b.dataset.hopo); });
    on("#fxundo", undo);
    on("#fxsave", save);
    on("#spfind", findSpots);
    on("#spgo", () => { const i = [...Array(list.length).keys()].find((k) => !st.seen[st.part].has(k)); goSpot(i ?? 0); });
    on("#spok", looksRight);
    on("#spskip", () => { st.seen[st.part].add(st.check.i); goSpot(st.check.i + 1); });
    on("#spback", () => goSpot(st.check.i - 1));
    on("#sphear", hearSpot);
    on("#spstop", () => { st.check = null; st.sel = null; fixBar(); });
    on("#secgo", secOpen);
  }
  setPart(parts[0]);
  if (data.spots_job) { st.finding = true; fixBar(); pollSpots(); }
  const boardAt = (e) => {  // where on the board a pointer is: {x, y, t, pos (0..1 across), lane}, or null off it
    const g = st.geo, r = cv.getBoundingClientRect(), shrink = r.width ? cv.clientWidth / r.width : 1;
    const x = (e.clientX - r.left) * shrink, y = (e.clientY - r.top) * shrink;
    if (y < g.topY || y > g.strikeY + g.laneW * 0.3) return null;
    const k = g.far + (Math.min(y, g.strikeY) - g.topY) * (1 - g.far) / (g.strikeY - g.topY);
    const dt = (1 / k - 1) * HW_AHEAD / (1 / g.far - 1), t = now() + dt;
    const pos = ((x - g.cx) / (g.half * k) + 1) / 2;
    return { x, y, t, pos, lane: Math.max(0, Math.min(g.lanes - 1, Math.floor(pos * g.lanes))) };
  };
  st.onMove = (e) => {
    const d = st.drag; if (!d || hw !== st) return;
    const b = boardAt(e); if (!b) return;
    if (!d.moving && Math.hypot(b.x - d.x, b.y - d.y) < 8) return;
    d.moving = true; d.lane = b.lane; d.t = b.t;
  };
  st.onUp = () => {
    const d = st.drag; if (!d || hw !== st) return;
    st.drag = null;
    if (!d.moving) return;
    const mask = shifted(d.n[1], d.lane - d.lane0);
    if (mask === null) { toast("That would move it off the board"); return; }
    if (mask !== d.n[1] || Math.abs(d.t - d.t0) >= 0.03) moveNote(d.n, mask, d.n[0] + (d.t - d.t0));
  };
  window.addEventListener("pointermove", st.onMove);
  window.addEventListener("pointerup", st.onUp);
  cv.addEventListener("pointerdown", (e) => {
    if (!data.fixable || st.playing || !st.geo || st.sec) return;
    const g = st.geo, b = boardAt(e);
    if (!b) return;
    const { y, t, pos, lane } = b;
    if (pos < 0 || pos > 1) { st.sel = null; fixBar(); return; }
    // the chord whose gems are nearest the tap, within about a gem's height
    let best = null;
    for (const n of st.notes) {
      if (n[0] < t - 0.4) continue;
      if (n[0] > t + 0.4) break;
      const dn = Math.max(0, n[0] - now()), d = Math.abs(g.Y(dn) - y);
      if (d < Math.max(16, g.laneW * 0.3 * g.sc(dn)) && (!best || d < best[1])) best = [n, d];
    }
    if (best) { st.sel = best[0][4]; st.drag = { n: best[0], x: b.x, y: b.y, t0: t, t, lane0: lane, lane, moving: false }; e.preventDefault(); }
    else addAt(t, drumsNow() ? lane + 1 : lane);
    fixBar();
  });
  cv.addEventListener("wheel", (e) => {  // scrub while paused
    if (st.playing) return;
    e.preventDefault(); goTo(now() - Math.sign(e.deltaY) * 0.12);
  }, { passive: false });
  st.onKey = (e) => {
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.target.isContentEditable;
    if (e.key === "Escape") { if (typing) e.target.blur(); else if (st.sel) { st.sel = null; fixBar(); } else closeHighway(); }  // Escape in a text box just leaves it
    else if (e.key === " " && !typing && e.target.tagName !== "BUTTON") { e.preventDefault(); toggle(); }  // never while typing: a space is a space
    else if (data.fixable && !st.playing && !typing) {
      const n = selNote();
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
      else if (e.key === "Enter" && st.check && !["BUTTON"].includes(e.target.tagName)) { e.preventDefault(); looksRight(); }
      else if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
      else if (n && /^[1-5]$/.test(e.key)) setMask(n, n[1] ^ (1 << (Number(e.key) - 1)));
      else if (n && (e.key === "Delete" || e.key === "Backspace")) { e.preventDefault(); setMask(n, 0); }
      else if (n && !drumsNow() && e.key.toLowerCase() === "h") { const order = ["auto", "hopo", "strum"], cur = n[7] === "H" ? 1 : n[7] === "S" ? 2 : 0; setHopo(n, order[(cur + 1) % 3]); }
    }
  };
  document.addEventListener("keydown", st.onKey);

  const first = (t) => { let lo = 0, hi = st.notes.length; while (lo < hi) { const m = (lo + hi) >> 1; st.notes[m][0] < t ? lo = m + 1 : hi = m; } return lo; };
  st.draw = () => {
    const dpr = Math.min((window.devicePixelRatio || 1) * (cv.currentCSSZoom || 1), 2.5), w = cv.clientWidth, h = cv.clientHeight;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const t = now(), drums = st.part === "drums", colors = drums ? DRUM_COLORS : FRET_COLORS, lanes = colors.length;
    // the board in perspective: full width at the strike line, a third of it at the far end
    const strikeY = h - Math.max(46, h * 0.13), topY = Math.max(8, h * 0.04), far = 1 / 3.2;
    const half = Math.min(w * 0.47, (strikeY - topY) * 0.6), cx = w / 2;
    const sc = (dt) => 1 / (1 + (1 / far - 1) * dt / HW_AHEAD);
    const Y = (dt) => topY + (strikeY - topY) * (sc(dt) - far) / (1 - far);
    const X = (lane, dt) => cx + ((lane + 0.5) / lanes * 2 - 1) * half * sc(dt);
    const edge = (side, dt) => cx + side * half * sc(dt);
    ctx.beginPath(); ctx.moveTo(edge(-1, 0), strikeY); ctx.lineTo(edge(1, 0), strikeY); ctx.lineTo(edge(1, HW_AHEAD), topY); ctx.lineTo(edge(-1, HW_AHEAD), topY); ctx.closePath();
    const g = ctx.createLinearGradient(0, topY, 0, strikeY); g.addColorStop(0, "#0d0f22"); g.addColorStop(1, "#1b1f3f");
    ctx.fillStyle = g; ctx.fill();
    ctx.lineWidth = 1; ctx.strokeStyle = "rgba(255,255,255,.09)";
    for (let i = 0; i <= lanes; i++) {  // lane lines
      const f = i / lanes * 2 - 1;
      ctx.beginPath(); ctx.moveTo(cx + f * half, strikeY); ctx.lineTo(cx + f * half * far, topY); ctx.stroke();
    }
    for (let dt = 0.5 - (t % 0.5); dt < HW_AHEAD; dt += 0.5) {  // lines rolling towards you, so it moves even in a quiet bar
      ctx.beginPath(); ctx.moveTo(edge(-1, dt), Y(dt)); ctx.lineTo(edge(1, dt), Y(dt)); ctx.stroke();
    }
    const laneW = half * 2 / lanes, lit = new Array(lanes).fill(false);
    const sp = spotNow();
    if (sp && data.fixable) {
      const dd = sp.t - t;
      if (dd >= -0.05 && dd <= HW_AHEAD) {
        const d = Math.max(dd, 0), bh = Math.max(10, laneW * 0.5 * sc(d));
        ctx.fillStyle = "rgba(250, 204, 21, .16)"; ctx.fillRect(edge(-1, d), Y(d) - bh / 2, edge(1, d) - edge(-1, d), bh);
        ctx.strokeStyle = "rgba(250, 204, 21, .8)"; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(edge(-1, d), Y(d)); ctx.lineTo(edge(1, d), Y(d)); ctx.stroke();
      }
    }
    if (st.sec) {  // the section being described
      const a = Math.max(st.sec.from - t, 0), b = Math.min(st.sec.to - t, HW_AHEAD);
      if (b > a) {
        ctx.beginPath(); ctx.moveTo(edge(-1, a), Y(a)); ctx.lineTo(edge(1, a), Y(a)); ctx.lineTo(edge(1, b), Y(b)); ctx.lineTo(edge(-1, b), Y(b)); ctx.closePath();
        ctx.fillStyle = "rgba(168, 85, 247, .12)"; ctx.fill();
        ctx.strokeStyle = "rgba(168, 85, 247, .7)"; ctx.lineWidth = 2;
        [[st.sec.from, a], [st.sec.to, b]].forEach(([at, d]) => { if (at - t >= 0 && at - t <= HW_AHEAD) { ctx.beginPath(); ctx.moveTo(edge(-1, d), Y(d)); ctx.lineTo(edge(1, d), Y(d)); ctx.stroke(); } });
      }
    }
    st.geo = { strikeY, topY, far, half, cx, lanes, laneW, sc, Y };
    const editing = data.fixable && !st.playing;
    const shown = [];
    for (let i = first(t - 12); i < st.notes.length && st.notes[i][0] <= t + HW_AHEAD; i++) {
      if (st.notes[i][0] + st.notes[i][2] >= t - 0.12) shown.push(st.notes[i]);
    }
    const bits = (mask) => { const out = []; for (let l = 0; l < lanes; l++) if (mask & (1 << (drums ? l + 1 : l))) out.push(l); return out; };
    const wide = (mask) => (drums ? mask & 1 : mask & 32);  // a kick or an open note: a bar across the board
    for (let i = shown.length - 1; i >= 0; i--) {  // far notes first, so near ones sit on top
      const [nt, mask, hold] = shown[i], dt = nt - t, ls = bits(mask), picked = editing && shown[i][4] === st.sel;
      const hp = drums ? "" : shown[i][7] || "", hopo = hp === "H" || hp === "h" || hp === "T";
      if (hold > 0) {  // the tail of a held note
        const d1 = Math.max(dt, 0), d2 = Math.min(dt + hold, HW_AHEAD);
        if (d2 > d1) ls.forEach((l) => {
          const w1 = laneW * 0.13 * sc(d1), w2 = laneW * 0.13 * sc(d2);
          ctx.beginPath(); ctx.moveTo(X(l, d1) - w1, Y(d1)); ctx.lineTo(X(l, d1) + w1, Y(d1)); ctx.lineTo(X(l, d2) + w2, Y(d2)); ctx.lineTo(X(l, d2) - w2, Y(d2)); ctx.closePath();
          ctx.fillStyle = colors[l]; ctx.globalAlpha = dt <= 0 ? 1 : 0.75; ctx.fill(); ctx.globalAlpha = 1;
          if (dt <= 0 && !editing) lit[l] = true;
        });
      }
      if (dt < -0.1) continue;
      if (dt <= 0.02 && !editing) { ls.forEach((l) => { lit[l] = true; }); if (wide(mask)) lit.fill(true); continue; }  // it has reached the line
      const dd = Math.max(dt, 0);
      ctx.globalAlpha = Math.min(1, (HW_AHEAD - dd) / 0.35);
      const k = sc(dd), y = Y(dd);
      if (wide(mask)) {
        const bh = Math.max(3, laneW * 0.16 * k);
        ctx.fillStyle = drums ? "#f59e0b" : "#a855f7";
        ctx.fillRect(edge(-1, dd), y - bh / 2, edge(1, dd) - edge(-1, dd), bh);
        ctx.fillStyle = "rgba(255,255,255,.55)"; ctx.fillRect(edge(-1, dd), y - bh / 2, edge(1, dd) - edge(-1, dd), Math.max(1, bh * 0.25));
        if (picked) { ctx.lineWidth = 2; ctx.strokeStyle = "#fff"; ctx.strokeRect(edge(-1, dd) - 2, y - bh / 2 - 3, edge(1, dd) - edge(-1, dd) + 4, bh + 6); }
      }
      ls.forEach((l) => {
        const rx = laneW * 0.4 * k, ry = rx * 0.55, x = X(l, dd);
        ctx.beginPath(); ctx.ellipse(x, y, rx, ry, 0, 0, 7); ctx.fillStyle = colors[l]; ctx.fill();
        ctx.lineWidth = Math.max(1, 2 * k); ctx.strokeStyle = "rgba(0,0,0,.55)"; ctx.stroke();
        ctx.beginPath(); ctx.ellipse(x, y - ry * 0.12, rx * 0.5, ry * 0.5, 0, 0, 7);
        if (hopo) { ctx.fillStyle = "rgba(12,13,26,.9)"; ctx.fill(); ctx.lineWidth = Math.max(1, 1.6 * k); ctx.strokeStyle = hp === "T" ? "#c4b5fd" : "#fff"; ctx.stroke(); }
        else { ctx.fillStyle = "rgba(255,255,255,.85)"; ctx.fill(); }
      });
      if (picked) {  // the chord being fixed: a ring round the whole moment, empty lanes included
        const rx = laneW * 0.46 * k, ry = rx * 0.6;
        ctx.setLineDash([5, 4]); ctx.lineWidth = 2; ctx.strokeStyle = "#fff";
        for (let l = 0; l < lanes; l++) { ctx.beginPath(); ctx.ellipse(X(l, dd), y, rx, ry, 0, 0, 7); ctx.globalAlpha = ls.includes(l) ? 1 : 0.35; ctx.stroke(); }
        ctx.setLineDash([]); ctx.globalAlpha = 1;
      }
      ctx.globalAlpha = 1;
    }
    if (st.drag && st.drag.moving) {  // where a dragged note would land
      const d = st.drag, mask = shifted(d.n[1], d.lane - d.lane0), dd = Math.max(0, d.n[0] + (d.t - d.t0) - t);
      if (mask !== null && dd <= HW_AHEAD) {
        const k = sc(dd), y = Y(dd);
        ctx.setLineDash([4, 4]); ctx.lineWidth = 2; ctx.strokeStyle = "#fff";
        bits(mask).forEach((l) => { const rx = laneW * 0.4 * k; ctx.beginPath(); ctx.ellipse(X(l, dd), y, rx, rx * 0.55, 0, 0, 7); ctx.stroke(); });
        ctx.setLineDash([]);
      }
    }
    for (let l = 0; l < lanes; l++) {  // the targets on the strike line
      const x = X(l, 0), rx = laneW * 0.4, ry = rx * 0.55;
      ctx.beginPath(); ctx.ellipse(x, strikeY, rx, ry, 0, 0, 7);
      ctx.fillStyle = lit[l] ? colors[l] : "rgba(12,13,26,.9)"; ctx.fill();
      ctx.lineWidth = 3; ctx.strokeStyle = colors[l]; ctx.stroke();
      if (lit[l]) { ctx.beginPath(); ctx.ellipse(x, strikeY, rx * 1.35, ry * 1.35, 0, 0, 7); ctx.lineWidth = 2; ctx.strokeStyle = "rgba(255,255,255,.7)"; ctx.stroke(); }
    }
    $("#hwtime", el).textContent = mmss(t) || "0:00";
    if (!dragging) seek.value = t;
    if (st.playing && t >= len) { pause(); st.at = 0; }
    if (st.playing && st.stopAt !== null && t >= st.stopAt) { pause(); if (st.check) goSpot(st.check.i); }
  };
  if (show) {
    if (parts.includes(show.part)) setPart(show.part);
    const there = st.notes.filter((n) => n[0] >= show.from && n[0] < show.to);
    if (show.review && data.fixable && there.length) {  // each note there, asked about like a check spot
      st.spots = { ...(st.spots || {}), [st.part]: there.slice(0, 40).map((n) => ({ t: n[0], kind: "note" })) };
      st.seen[st.part] = new Set();
      goSpot(0);
    } else { goTo(show.from - 0.5); fixBar(); }
  }
  const loop = () => { if (hw !== st) return; st.draw(); st.raf = requestAnimationFrame(loop); };
  loop();
}

// ---------- who's using the app ----------
async function askName(again = false) {
  // someone who has been here before taps their name: the same profile, not a new one
  let known = [];
  if (!again) { try { known = await api("/api/names"); } catch (e) { /* they type it */ } }
  return new Promise((done) => {
    const scrim = document.createElement("div"); scrim.className = "scrim";
    const m = document.createElement("div"); m.className = "modal card";
    m.innerHTML = `<h2 style="margin-top:0">${again ? "Change your name" : "Welcome to RockWizard!"}</h2>
      <p class="muted">${again ? "" : "What's your name? Songs you add get your name on them, so everyone knows who suggested them."}</p>
      ${known.length ? `<div class="faint" style="margin-bottom:6px">Been here before? Tap your name.</div>
        <div class="row wrap" style="gap:8px;margin-bottom:12px">${known.map((p) => `<button class="btn small" data-known="${esc(p.name)}" style="border-color:${p.color}">${esc(p.name)}</button>`).join("")}</div>
        <div class="faint" style="margin-bottom:6px">New here? Type it.</div>` : ""}
      <input id="myname" type="text" maxlength="40" placeholder="Your name" value="${esc(again ? S.me.name : "")}" style="width:100%">
      <div class="row" style="margin-top:14px;justify-content:flex-end">${again ? `<button class="btn" id="nmcancel">Cancel</button>` : ""}
        <button class="btn primary" id="nmok">${again ? "Save" : "Let's go"}</button></div>`;
    document.body.append(scrim, m);
    const inp = $("#myname", m);
    if (!known.length) inp.focus();
    const close = () => { scrim.remove(); m.remove(); done(); };
    $$("[data-known]", m).forEach((b) => b.onclick = () => { inp.value = b.dataset.known; save(); });
    const save = async () => {
      try { S.me = await post("/api/me", { name: inp.value }); close(); } catch (e) { toast(e.message); }
    };
    $("#nmok", m).onclick = save;
    inp.onkeydown = (e) => { if (e.key === "Enter") save(); };
    const c = $("#nmcancel", m); if (c) c.onclick = close;
  });
}

// First run on this PC: who you are, an @handle, and reaching your RockWizard from anywhere (chc/hub.py, chc/relay.py).
// Shown once; "Skip for now" is always there, and everything in it is in Me > Account later.
function welcomeSetup(info) {
  return new Promise((done) => {
    const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9_]+/g, "").slice(0, 30);
    const scrim = document.createElement("div"); scrim.className = "scrim";
    const m = document.createElement("div"); m.className = "modal card";
    m.innerHTML = `<h2 style="margin-top:0">Welcome to RockWizard!</h2>
      <p class="muted" style="margin-top:0">A minute to set up who you are. You can change all of it later in Me &rarr; Account.</p>
      ${info.ask_name ? `<label class="field">Your name</label><input id="wname" type="text" maxlength="40" placeholder="Your name" value="${esc(info.suggest_name === "Me" ? "" : info.suggest_name)}" style="width:100%">` : ""}
      <label class="field" style="margin-top:12px">Your @handle</label>
      <input id="whandle" type="text" maxlength="31" placeholder="@yourname" style="width:100%">
      <div class="faint" style="margin-top:4px">How friends find you. 3 to 30 letters, numbers or _. It also becomes your web address: <b id="waddr">yourname.rockwizard.org</b></div>
      <label class="item check" style="border:0;padding:12px 0 4px"><input type="checkbox" id="wrelay" checked>
        <div class="grow">Let me reach my RockWizard from anywhere<div class="faint">Your phone, and friends you invite, can open it at that address whenever this PC is on. Nothing is kept online.</div></div></label>
      <p class="faint" style="margin:8px 0 0">This sends your name, look and games to the RockWizard hub. People only see it if you invite them or accept their invite. Never audio, folders or settings.</p>
      <div id="werr" class="chip red" style="margin-top:10px" hidden></div>
      <div class="row" style="margin-top:14px;justify-content:flex-end;gap:8px"><button class="btn" id="wskip">Skip for now</button><button class="btn primary" id="wok">Set me up</button></div>`;
    document.body.append(scrim, m);
    const nameEl = $("#wname", m), handleEl = $("#whandle", m), addr = $("#waddr", m), err = $("#werr", m);
    let touched = false;
    const sync = () => { addr.textContent = (slug(handleEl.value) || "yourname") + ".rockwizard.org"; };
    if (nameEl) nameEl.oninput = () => { if (!touched) { const s = slug(nameEl.value); handleEl.value = s ? "@" + s : ""; sync(); } };
    handleEl.oninput = () => { touched = true; sync(); };
    if (nameEl && nameEl.value) nameEl.oninput(); else { handleEl.value = "@" + slug(info.suggest_name === "Me" ? "" : info.suggest_name); if (handleEl.value === "@") handleEl.value = ""; sync(); }
    (nameEl || handleEl).focus();
    const close = () => { scrim.remove(); m.remove(); done(); };
    const finish = async () => {
      S.me = await api("/api/me"); applyMyTheme(); initPlaces(); close();   // the start code below draws the app once this closes
    };
    $("#wskip", m).onclick = async () => {
      try { if (nameEl && nameEl.value.trim()) await post("/api/welcome", { name: nameEl.value }); await post("/api/welcome", { done: true }); } catch (e) { /* asked again next time */ }
      await finish();
    };
    const go = $("#wok", m);
    go.onclick = async () => {
      err.hidden = true;
      const h = slug(handleEl.value);
      if (nameEl && !nameEl.value.trim()) { err.textContent = "Please type your name"; err.hidden = false; return; }
      if (h.length < 3) { err.textContent = "Pick an @handle of 3 or more letters, numbers or _"; err.hidden = false; return; }
      go.disabled = true; go.textContent = "Setting up…";
      try {
        if (nameEl) await post("/api/welcome", { name: nameEl.value });
        await post("/api/hub", { on: true });
        await post("/api/hub/handle", { handle: h });
        if ($("#wrelay", m).checked) await post("/api/relay", { on: true });
        await post("/api/welcome", { done: true });
        toast($("#wrelay", m).checked ? `You're @${h}: your RockWizard is at ${h}.rockwizard.org` : `You're @${h}`);
        await finish();
      } catch (e) { err.textContent = e.message; err.hidden = false; go.disabled = false; go.textContent = "Set me up"; }
    };
    m.onkeydown = (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT" && e.target.type === "text") go.onclick(); };
  });
}

// ---------- start ----------
(async () => {
  try { S.settings = await api("/api/settings"); S.me = await api("/api/me"); } catch (e) { $("#main").innerHTML = `<div class="card empty">${esc(e.message)}</div>`; return; }
  if (!S.me.owner && !S.me.name) await askName();
  applyMyTheme();
  initPlaces();
  if (S.me.owner) await loadUpdate();
  if (S.me.local) { try { const r = await api("/api/relay"); if (r.welcome) await welcomeSetup(r); } catch (e) { /* not now */ } }
  loadPeople().then(() => { if (["queue", "staging", "live"].includes(view())) render(); });  // names get their colours
  loadHearts();
  renderNav(); render(); refresh();
  setInterval(refresh, 1500);
  const h = location.hash.slice(1);
  if (h.startsWith("review=")) openReview(decodeURIComponent(h.slice(7)));
  const jc = hashArg("join");  // from the hub's invite page: "Open in my RockWizard"
  if (jc && S.me.owner) { history.replaceState(null, "", "#party"); joinSomeone(jc); }
})();
