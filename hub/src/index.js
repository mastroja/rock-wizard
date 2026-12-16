// RockWizard hub (a Cloudflare Worker with a D1 database).
//
// It knows who is who (@handles), keeps each profile's card (chc/card.py: name, look, games and
// whatever parts its owner switched on), and who is whose guest. It never holds audio, charts,
// folders or settings, and it keeps no secrets: an app proves who it is by sending its profile
// secret, and the profile id is derived from that secret, so nobody can take an id they don't own.
//
// A card is only ever given to an app its owner accepted an invite from.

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

async function meOf(env, id) {
  const p = await profileOf(env, id), t = now();
  const [guests, hosts, invites] = await Promise.all([
    env.DB.prepare("SELECT p.id, p.handle, p.name FROM guests g JOIN profiles p ON p.id = g.guest WHERE g.host = ? ORDER BY g.created").bind(id).all(),
    env.DB.prepare("SELECT p.id, p.handle, p.name FROM guests g JOIN profiles p ON p.id = g.host WHERE g.guest = ? ORDER BY g.created").bind(id).all(),
    env.DB.prepare("SELECT code, created, expires FROM invites WHERE host = ? AND used_by IS NULL AND expires > ? ORDER BY created").bind(id, t).all(),
  ]);
  return { id, handle: p.handle || "", name: p.name, card_updated: p.card_updated,
           guests: guests.results.map(who), hosts: hosts.results.map(who), invites: invites.results };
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
  const already = await env.DB.prepare("SELECT 1 FROM guests WHERE host = ? AND guest = ?").bind(host.id, id).first();
  return json({ code: inv.code, host: who(host), already: !!already, expires: inv.expires });
}

async function acceptInvite(req, env, code) {
  const id = await callerId(req);
  await profileOf(env, id);
  const [inv, host] = await inviteFor(env, code, id);
  const t = now();
  await env.DB.batch([
    env.DB.prepare("INSERT INTO guests (host, guest, code, created) VALUES (?, ?, ?, ?) ON CONFLICT(host, guest) DO UPDATE SET code = excluded.code")
      .bind(host.id, id, inv.code, t),
    env.DB.prepare("UPDATE invites SET used_by = ?, used_at = ? WHERE code = ?").bind(id, t, inv.code),
  ]);
  return json({ host: who(host) });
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

async function removeGuest(req, env, guest) {   // the host takes someone off their app
  const id = await callerId(req);
  await env.DB.prepare("DELETE FROM guests WHERE host = ? AND guest = ?").bind(id, guest).run();
  return json({ removed: true });
}

async function leaveHost(req, env, host) {      // a guest leaves someone's app
  const id = await callerId(req);
  await env.DB.prepare("DELETE FROM guests WHERE host = ? AND guest = ?").bind(host, id).run();
  return json({ left: true });
}

// A link someone taps in a message: says what to do with the code, nothing about who sent it.
function invitePage(code) {
  const c = esc(cleanCode(code).slice(0, 12));
  return new Response(`<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RockWizard invite</title><style>body{font:16px/1.5 system-ui,sans-serif;background:#0d0b18;color:#e8e6f0;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:420px;padding:28px}code{display:block;font-size:30px;letter-spacing:4px;margin:18px 0;color:#c4a7ff}p{color:#a9a5bd}</style></head>
<body><main><h1>You're invited to someone's RockWizard</h1><p>Open your own RockWizard, go to <b>Backstage &rarr; People &rarr; Join someone's</b>, and enter this code:</p>
<code>${c}</code><p>It works once and lasts a week. Don't have RockWizard yet? Ask whoever sent this.</p></main></body></html>`,
    { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url), path = url.pathname.replace(/\/+$/, "") || "/", m = req.method;
    let g;
    try {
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
