// RockWizard hub (a Cloudflare Worker with a D1 database).
//
// It knows who is who (@handles), keeps each profile's card (chc/card.py: name, look, games and
// whatever parts its owner switched on), and who is whose guest. It never holds audio, charts,
// folders or settings, and it keeps no secrets: an app proves who it is by sending its profile
// secret, and the profile id is derived from that secret, so nobody can take an id they don't own.
//
// A card is only ever given to an app its owner accepted an invite from.

import { Relay } from "./relay.js";
export { Relay };

const enc = new TextEncoder();
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
export async function idOf(secret) {
  return hex(await crypto.subtle.digest("SHA-256", enc.encode("rockwizard profile:" + secret))).slice(0, 32);
}

const HANDLE = /^[a-z0-9_]{3,30}$/;
const RESERVED = new Set(["admin", "api", "about", "help", "hub", "invite", "invites", "me", "mod", "official",
  "root", "rockwizard", "staff", "support", "system", "team", "v1", "www"]);
const CARD_MAX = 1_000_000;          // bytes of card JSON (a card with a photo and 50 songs is ~40 KB)
const INVITE_MS = 7 * 86_400_000;    // an invite lasts a week
const INVITES_OPEN_MAX = 20;
const CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";  // 32: no 0/O or 1/I to misread

const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
const fail = (status, detail) => json({ detail }, status);
const now = () => Date.now();
const newCode = () => [...crypto.getRandomValues(new Uint8Array(8))].map((x) => CODE_CHARS[x % 32]).join("");
const cleanCode = (c) => String(c || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

class HttpError extends Error { constructor(status, detail) { super(detail); this.status = status; } }

async function callerId(req) {
  const m = /^Bearer ([A-Za-z0-9_-]{32,200})$/.exec(req.headers.get("authorization") || "");
  if (!m) throw new HttpError(401, "This needs your RockWizard's profile key");
  return idOf(m[1]);
}
async function profileOf(env, id) {
  const p = await env.DB.prepare("SELECT id, handle, name, card_updated FROM profiles WHERE id = ?").bind(id).first();
  if (!p) throw new HttpError(404, "Your RockWizard isn't on the hub yet: send your card first");
  return p;
}
async function body(req) {
  const text = await req.text();
  if (text.length > CARD_MAX + 10_000) throw new HttpError(413, "That's too big");
  try { const b = JSON.parse(text || "{}"); if (b && typeof b === "object") return [b, text.length]; } catch (e) { /* below */ }
  throw new HttpError(400, "That isn't JSON");
}
const who = (p) => ({ id: p.id, handle: p.handle || "", name: p.name });

// ---------- you ----------
async function putMe(req, env) {
  const id = await callerId(req);
  const [b] = await body(req);
  const c = b.card;
  if (!c || c.what !== "RockWizard profile card" || c.v !== 1) throw new HttpError(400, "That isn't a RockWizard profile card");
  if (c.id !== id) throw new HttpError(403, "That card is for a different profile");
  const name = typeof c.name === "string" ? c.name.trim().slice(0, 40) : "";
  if (!name) throw new HttpError(400, "The card has no name");
  const text = JSON.stringify(c);
  if (enc.encode(text).length > CARD_MAX) throw new HttpError(413, "That card is too big for the hub (1 MB at most)");
  const t = now();
  await env.DB.prepare(`INSERT INTO profiles (id, name, card, card_updated, created) VALUES (?1, ?2, ?3, ?4, ?4)
      ON CONFLICT(id) DO UPDATE SET name = excluded.name, card = excluded.card, card_updated = excluded.card_updated`)
    .bind(id, name, text, t).run();
  return json(await meOf(env, id));
}

async function isAwake(env, id) {
  try { return (await (await env.RELAY.get(env.RELAY.idFromName(id)).fetch("https://relay/status")).json()).awake === true; }
  catch (e) { return false; }
}

async function meOf(env, id) {
  const p = await profileOf(env, id), t = now();
  const [guests, hosts, invites] = await Promise.all([
    env.DB.prepare("SELECT p.id, p.handle, p.name FROM guests g JOIN profiles p ON p.id = g.guest WHERE g.host = ? ORDER BY g.created").bind(id).all(),
    env.DB.prepare("SELECT p.id, p.handle, p.name FROM guests g JOIN profiles p ON p.id = g.host WHERE g.guest = ? ORDER BY g.created").bind(id).all(),
    env.DB.prepare("SELECT code, created, expires FROM invites WHERE host = ? AND used_by IS NULL AND expires > ? ORDER BY created").bind(id, t).all(),
  ]);
  const [awake, hostsAwake] = await Promise.all([isAwake(env, id), Promise.all(hosts.results.map((h) => isAwake(env, h.id)))]);
  return { id, handle: p.handle || "", name: p.name, card_updated: p.card_updated, awake,
           guests: guests.results.map(who), hosts: hosts.results.map((h, i) => ({ ...who(h), awake: hostsAwake[i] })), invites: invites.results };
}

async function setHandle(req, env) {
  const id = await callerId(req);
  await profileOf(env, id);
  const [b] = await body(req);
  const h = String(b.handle || "").trim().replace(/^@/, "").toLowerCase();
  if (h && !HANDLE.test(h)) throw new HttpError(400, "A handle is 3 to 30 letters, numbers or _");
  if (RESERVED.has(h)) throw new HttpError(409, `@${h} is taken`);
  try {
    await env.DB.prepare("UPDATE profiles SET handle = ? WHERE id = ?").bind(h || null, id).run();
  } catch (e) {
    if (/UNIQUE/i.test(String(e && e.message))) throw new HttpError(409, `@${h} is taken`);
    throw e;
  }
  return json(await meOf(env, id));
}

async function deleteMe(req, env) {
  const id = await callerId(req);
  await env.DB.batch([
    env.DB.prepare("DELETE FROM guests WHERE host = ?1 OR guest = ?1").bind(id),
    env.DB.prepare("DELETE FROM invites WHERE host = ?").bind(id),
    env.DB.prepare("DELETE FROM profiles WHERE id = ?").bind(id),
  ]);
  return json({ deleted: true });
}

// ---------- invites: a host's app makes a code; the guest's app accepts it ----------
async function makeInvite(req, env) {
  const id = await callerId(req);
  await profileOf(env, id);
  const t = now();
  const open = await env.DB.prepare("SELECT COUNT(*) AS n FROM invites WHERE host = ? AND used_by IS NULL AND expires > ?").bind(id, t).first();
  if (open.n >= INVITES_OPEN_MAX) throw new HttpError(429, `You have ${INVITES_OPEN_MAX} invites waiting already. Cancel some first.`);
  for (let i = 0; i < 5; i++) {
    const code = newCode();
    try {
      await env.DB.prepare("INSERT INTO invites (code, host, created, expires) VALUES (?, ?, ?, ?)").bind(code, id, t, t + INVITE_MS).run();
      return json({ code, created: t, expires: t + INVITE_MS });
    } catch (e) { if (!/UNIQUE/i.test(String(e && e.message))) throw e; }
  }
  throw new HttpError(500, "Couldn't make an invite code");
}

async function inviteFor(env, code, me) {
  const inv = await env.DB.prepare("SELECT * FROM invites WHERE code = ?").bind(cleanCode(code)).first();
  if (!inv || inv.used_by || inv.expires <= now()) throw new HttpError(404, "That invite has expired or was used already. Ask for a new one.");
  if (inv.host === me) throw new HttpError(400, "That's your own invite");
  const host = await env.DB.prepare("SELECT id, handle, name FROM profiles WHERE id = ?").bind(inv.host).first();
  if (!host) throw new HttpError(404, "That invite has expired or was used already. Ask for a new one.");
  return [inv, host];
}

async function previewInvite(req, env, code) {
  const id = await callerId(req);
  await profileOf(env, id);
  const [inv, host] = await inviteFor(env, code, id);
  const already = await env.DB.prepare("SELECT 1 FROM guests WHERE (host = ?1 AND guest = ?2) OR (host = ?2 AND guest = ?1)").bind(host.id, id).first();
  return json({ code: inv.code, host: who(host), already: !!already, expires: inv.expires });
}

async function acceptInvite(req, env, code) {
  const id = await callerId(req);
  await profileOf(env, id);
  const [inv, host] = await inviteFor(env, code, id);
  const t = now(), link = "INSERT INTO guests (host, guest, code, created) VALUES (?, ?, ?, ?) ON CONFLICT(host, guest) DO UPDATE SET code = excluded.code";
  await env.DB.batch([   // a link goes both ways: each app gets the other's card
    env.DB.prepare(link).bind(host.id, id, inv.code, t),
    env.DB.prepare(link).bind(id, host.id, inv.code, t),
    env.DB.prepare("UPDATE invites SET used_by = ?, used_at = ? WHERE code = ?").bind(id, t, inv.code),
  ]);
  const card = await env.DB.prepare("SELECT card FROM profiles WHERE id = ?").bind(host.id).first();
  return json({ host: who(host), card: { ...JSON.parse(card.card), handle: host.handle || "" } });
}

async function cancelInvite(req, env, code) {
  const id = await callerId(req);
  await env.DB.prepare("DELETE FROM invites WHERE code = ? AND host = ? AND used_by IS NULL").bind(cleanCode(code), id).run();
  return json({ cancelled: true });
}

// ---------- guests: a host's app collects its guests' cards ----------
async function listGuests(req, env, url) {
  const id = await callerId(req);
  await profileOf(env, id);
  const since = Number(url.searchParams.get("since")) || 0;
  const rows = await env.DB.prepare(`SELECT p.id, p.handle, p.card, p.card_updated, g.code, g.created FROM guests g
      JOIN profiles p ON p.id = g.guest WHERE g.host = ? ORDER BY g.created`).bind(id).all();
  return json({ now: now(), guests: rows.results.map((r) => {
    const out = { id: r.id, handle: r.handle || "", code: r.code || "", linked: r.created, updated: r.card_updated };
    if (r.card_updated > since || r.created > since) out.card = { ...JSON.parse(r.card), handle: r.handle || "" };
    return out;
  }) });
}

async function unlink(env, a, b) {   // links go both ways, so ending one ends both
  await env.DB.prepare("DELETE FROM guests WHERE (host = ?1 AND guest = ?2) OR (host = ?2 AND guest = ?1)").bind(a, b).run();
}

async function removeGuest(req, env, guest) {   // someone takes a linked person off their app
  await unlink(env, await callerId(req), guest);
  return json({ removed: true });
}

async function leaveHost(req, env, host) {      // the same, from the other side
  await unlink(env, await callerId(req), host);
  return json({ left: true });
}

// What a person sees if they open the hub in a browser: what it is and where to go instead.
function homePage() {
  return new Response(`<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RockWizard hub</title><style>body{font:16px/1.55 system-ui,sans-serif;background:#0d0b18;color:#e8e6f0;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:480px;padding:28px}h1{margin:0 0 6px}h1 span{color:#c4a7ff}p,li{color:#a9a5bd}b{color:#e8e6f0}a{color:#c4a7ff}ol{padding-left:20px}
.ok{display:inline-block;padding:3px 10px;border-radius:99px;background:#163d2c;color:#35d08b;font-size:13px;font-weight:600}</style></head>
<body><main><span class="ok">Hub is up</span><h1>Rock<span>Wizard</span> hub</h1>
<p>This is where RockWizards find each other. There's nothing to do on this page: you use the hub from inside your own RockWizard.</p>
<ol><li>Open your RockWizard and go to <b>Me &rarr; Account &rarr; RockWizard hub</b>. Turn it on and claim an @handle.</li>
<li>To link with a friend, go to <b>Friends &rarr; People &rarr; Invite someone</b> and send them the link.</li>
<li>If they sent you a code, go to <b>Friends &rarr; People &rarr; Join someone's</b>.</li></ol>
<p>Only your profile card is kept here (your name, look and what you chose to share), never your songs or anything secret.</p></main></body></html>`,
    { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

// A link someone taps in a message: says what to do with the code, nothing about who sent it.
function invitePage(code) {
  const c = esc(cleanCode(code).slice(0, 12));
  return new Response(`<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RockWizard invite</title><style>body{font:16px/1.5 system-ui,sans-serif;background:#0d0b18;color:#e8e6f0;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:420px;padding:28px}code{display:block;font-size:30px;letter-spacing:4px;margin:18px 0;color:#c4a7ff}p{color:#a9a5bd}</head>
.go{display:block;text-align:center;padding:14px;border-radius:12px;background:linear-gradient(135deg,#7c5cff,#b14cff 55%,#ff4ca8);color:#fff;font-weight:700;text-decoration:none;margin:20px 0 8px}
small{color:#a9a5bd}a{color:#c4a7ff}</style></head>
<body><main><h1>Link up on RockWizard</h1><p>Someone wants to link their RockWizard with yours. Once you're linked, each of you sees the other's songs and card.</p>
<a class="go" href="http://127.0.0.1:8765/#party?join=${c}">Open in my RockWizard</a>
<small>Open this on the PC that runs your RockWizard, with RockWizard running. On a phone or another PC? In RockWizard go to <b>Friends &rarr; People &rarr; Join someone's</b> and enter this code:</small>
<code>${c}</code><p>It works once and lasts a week. No RockWizard yet? <a href="https://github.com/mastroja/rock-wizard">Get it here</a>.</p></main></body></html>`,
    { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

// ---------- the relay: <handle>.rockwizard.org is handed to that handle's PC ----------
// Which handle a host name is for, or null: "jacob.rockwizard.org" is "jacob"; the hub's own name and www aren't handles.
function relayHandle(req, env, url) {
  let host = url.hostname.toLowerCase();
  if (env.RELAY_DEV && req.headers.get("x-relay-host")) host = req.headers.get("x-relay-host").toLowerCase();   // local testing only
  const dom = String(env.RELAY_DOMAIN || "").toLowerCase();
  if (!dom || !host.endsWith("." + dom)) return null;
  const label = host.slice(0, -dom.length - 1);
  return HANDLE.test(label) && !RESERVED.has(label) ? label : null;
}

function asleepPage(name, handle, seen) {
  const ago = seen ? (() => { const m = Math.max(1, Math.round((Date.now() - seen) / 60000));
    return m < 60 ? `${m} minute${m === 1 ? "" : "s"} ago` : m < 2880 ? `${Math.round(m / 60)} hours ago` : `${Math.round(m / 1440)} days ago`; })() : "";
  return new Response(`<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(name)}'s RockWizard is asleep</title><style>body{font:16px/1.55 system-ui,sans-serif;background:#0d0b18;color:#e8e6f0;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:440px;padding:28px;text-align:center}h1{margin:8px 0}p{color:#a9a5bd}.z{font-size:44px}</style></head>
<body><main><div class="z">&#128564;</div><h1>${esc(name)}'s RockWizard is asleep</h1>
<p>@${esc(handle)}${ago ? ` was last awake ${ago}` : ""}. It wakes up when ${esc(name)}'s PC is on and RockWizard is running; try again then.</p>
<p>Charts are made on each person's own PC, so there's nothing to see while it's off.</p></main></body></html>`,
    { status: 200, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

const HOP = new Set(["host", "connection", "keep-alive", "transfer-encoding", "upgrade", "te", "trailer", "proxy-authorization", "proxy-authenticate",
  "content-length", "cf-connecting-ip", "cf-ray", "cf-visitor", "cf-ipcountry", "cf-worker", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "x-real-ip", "forwarded"]);

async function relayVisit(req, env, handle) {
  const p = await env.DB.prepare("SELECT id, name, relay_seen FROM profiles WHERE handle = ?").bind(handle).first();
  if (!p) return new Response(`<!DOCTYPE html><meta charset="utf-8"><title>RockWizard</title><body style="font:16px system-ui;background:#0d0b18;color:#e8e6f0;display:grid;place-items:center;min-height:100vh;margin:0"><p>Nobody on RockWizard is called @${esc(handle)}.</p>`,
    { status: 404, headers: { "content-type": "text/html; charset=utf-8" } });
  // the PC sees an ordinary request marked as having come through a tunnel (so it is never "local"), from this visitor's address
  const stub = env.RELAY.get(env.RELAY.idFromName(p.id));
  const vurl = new URL(req.url);
  if (vurl.pathname === "/__visit" && req.method === "GET") {   // a guest's one-time link: sign them in, then go home
    const r = await stub.fetch("https://relay/redeem?t=" + encodeURIComponent(vurl.searchParams.get("t") || ""));
    if (!r.ok) return new Response(`<!DOCTYPE html><meta charset="utf-8"><title>RockWizard</title><body style="font:16px system-ui;background:#0d0b18;color:#e8e6f0;display:grid;place-items:center;min-height:100vh;margin:0"><p>That visit link has run out. Open ${esc(p.name)}'s RockWizard again from Places in your own app.</p>`,
      { status: 410, headers: { "content-type": "text/html; charset=utf-8" } });
    const { sid, maxAge } = await r.json();
    return new Response(null, { status: 302, headers: { location: "/", "cache-control": "no-store",
      "set-cookie": `rw_visit=${sid}; Path=/; Max-Age=${maxAge}; HttpOnly; Secure; SameSite=Lax` } });
  }
  const h = new Headers();
  for (const [k, v] of req.headers) { const kk = k.toLowerCase(); if (!HOP.has(kk) && !kk.startsWith("x-rw-")) h.set(k, v); }
  const sess = /(?:^|;\s*)rw_visit=([0-9a-f]{48})/.exec(req.headers.get("cookie") || "");
  if (sess) h.set("x-rw-session", sess[1]);
  h.set("x-forwarded-for", req.headers.get("cf-connecting-ip") || "0.0.0.0");
  h.set("x-forwarded-proto", "https");
  h.set("x-forwarded-host", req.headers.get("host") || "");
  h.set("x-rockwizard-relay", handle);
  const res = await stub.fetch(new Request(req.url, { method: req.method, headers: h, body: ["GET", "HEAD"].includes(req.method) ? null : req.body }));
  if (res.status === 502 && res.headers.get("x-relay") === "asleep") {
    const wantsPage = req.method === "GET" && (req.headers.get("accept") || "").includes("text/html");
    return wantsPage ? asleepPage(p.name, handle, p.relay_seen)
      : new Response(JSON.stringify({ error: `${p.name}'s RockWizard is asleep` }), { status: 503, headers: { "content-type": "application/json", "retry-after": "60" } });
  }
  return res;
}

// A guest's own app asks for a one-time link into a RockWizard they're a guest on (the Places menu).
async function visitHost(req, env, hostId) {
  const me = await callerId(req);
  const row = await env.DB.prepare("SELECT p.handle AS handle, p.name AS name FROM guests g JOIN profiles p ON p.id = g.host WHERE g.host = ? AND g.guest = ?").bind(hostId, me).first();
  if (!row) throw new HttpError(403, "You're not a guest there");
  if (!row.handle) throw new HttpError(409, `${row.name} hasn't picked an @handle yet`);
  const r = await env.RELAY.get(env.RELAY.idFromName(hostId)).fetch("https://relay/visit?guest=" + me);
  if (r.status === 503) throw new HttpError(503, `${row.name}'s RockWizard is asleep`);
  if (!r.ok) throw new HttpError(502, "The relay had a problem");
  const { token } = await r.json();
  return json({ url: `https://${row.handle}.${env.RELAY_DOMAIN}/__visit?t=${token}`, name: row.name, handle: row.handle });
}

async function relayConnect(req, env) {
  if (req.headers.get("upgrade") !== "websocket") throw new HttpError(426, "This is a WebSocket address");
  const id = await callerId(req);
  await profileOf(env, id);
  const h = new Headers(req.headers); h.set("x-profile", id);
  return env.RELAY.get(env.RELAY.idFromName(id)).fetch(new Request("https://relay/connect", { headers: h }));
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url), path = url.pathname.replace(/\/+$/, "") || "/", m = req.method;
    let g;
    try {
      const rh = relayHandle(req, env, url);
      if (rh) return await relayVisit(req, env, rh);
      if (path === "/v1/relay") return await relayConnect(req, env);
      if ((g = /^\/v1\/visit\/([0-9a-f]{32})$/.exec(path)) && m === "POST") return await visitHost(req, env, g[1]);
      if (path === "/" && m === "GET" && (req.headers.get("accept") || "").includes("text/html")) return homePage();
      if (path === "/" || path === "/v1") return json({ name: "RockWizard hub", v: 1 });
      if ((g = /^\/i\/([A-Za-z0-9-]{1,20})$/.exec(path)) && m === "GET") return invitePage(g[1]);
      if (path === "/v1/me") {
        if (m === "PUT") return await putMe(req, env);
        if (m === "GET") return json(await meOf(env, await callerId(req)));
        if (m === "DELETE") return await deleteMe(req, env);
      }
      if (path === "/v1/me/handle" && m === "PUT") return await setHandle(req, env);
      if (path === "/v1/invites" && m === "POST") return await makeInvite(req, env);
      if ((g = /^\/v1\/invites\/([A-Za-z0-9-]{1,20})$/.exec(path))) {
        if (m === "GET") return await previewInvite(req, env, g[1]);
        if (m === "DELETE") return await cancelInvite(req, env, g[1]);
      }
      if ((g = /^\/v1\/invites\/([A-Za-z0-9-]{1,20})\/accept$/.exec(path)) && m === "POST") return await acceptInvite(req, env, g[1]);
      if (path === "/v1/guests" && m === "GET") return await listGuests(req, env, url);
      if ((g = /^\/v1\/guests\/([0-9a-f]{32})$/.exec(path)) && m === "DELETE") return await removeGuest(req, env, g[1]);
      if ((g = /^\/v1\/hosts\/([0-9a-f]{32})$/.exec(path)) && m === "DELETE") return await leaveHost(req, env, g[1]);
      return fail(404, "Not found");
    } catch (e) {
      if (e instanceof HttpError) return fail(e.status, e.message);
      console.error(e);
      return fail(500, "The hub had a problem");
    }
  },
};
