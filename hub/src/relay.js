// The relay: one Durable Object per RockWizard, holding the connection that PC keeps open to the hub.
//
// The PC connects out (nothing connects in), so no router settings are needed. A visitor to
// <handle>.rockwizard.org is handed to that PC through this connection: the request goes down, the
// answer comes back up, and the hub never keeps either. When no PC is connected the Worker shows an
// "asleep" page instead.
//
// Who is visiting. The owner's phones carry the app's pairing key, exactly as through any tunnel, and
// the hub neither reads nor checks it. A guest (someone this RockWizard's owner invited) arrives by a
// one-time link their own app asked the hub for; the hub then marks each of their requests with
// "x-rw-guest" and a signature only this PC can check: when the PC connects the hub gives it a random
// key for that connection, and signs "<guest>|<time>" with it. Anything a visitor sends in an "x-rw-*"
// header is thrown away first, so nobody can pose as a guest.
//
// Frames on the connection are binary: [type: 1 byte][request id: 4 bytes, big-endian][payload].
//   1 request head   {method, path, headers}   hub -> PC
//   2 request body   bytes                     hub -> PC
//   3 request end                              hub -> PC
//   4 response head  {status, headers}         PC -> hub
//   5 response body  bytes                     PC -> hub
//   6 response end                             PC -> hub
//   7 error          {status, detail}          PC -> hub (the PC couldn't answer)
//   8 cancel                                   hub -> PC (the visitor went away)
//   9 ack            uint32 bytes              hub -> PC (that much response body has been passed on: flow control)
// The first message from the hub is text: {"t":"hello","key":"<hex>"}. The text "ping" is answered
// with "pong" by the platform even while the object sleeps.
import { DurableObject } from "cloudflare:workers";

const CHUNK = 256 * 1024;            // bytes per frame
const MAX_INFLIGHT = 24;             // requests at once for one PC: a visitor can't flood it
const MAX_BODY = 50 * 1024 * 1024;   // an upload (a song file) can be this big
const HEAD_MS = 90_000;              // how long the PC has to start answering
const VISIT_MS = 2 * 60_000;         // a visit link works for two minutes, once
const SESSION_MS = 30 * 86_400_000;  // a guest stays signed in on a browser for a month
const enc = new TextEncoder(), dec = new TextDecoder();
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const rand = (n) => hex(crypto.getRandomValues(new Uint8Array(n)));

const frame = (type, id, payload) => {
  const p = payload === undefined ? new Uint8Array(0) : typeof payload === "string" ? enc.encode(payload) : payload;
  const out = new Uint8Array(5 + p.length);
  out[0] = type; new DataView(out.buffer).setUint32(1, id >>> 0); out.set(p, 5);
  return out;
};
const u32 = (n) => { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, n >>> 0); return b; };

async function sign(keyHex, text) {
  const k = await crypto.subtle.importKey("raw", enc.encode(keyHex), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", k, enc.encode(text)));
}

export class Relay extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.pending = new Map();   // request id -> {writer, chain, headDone, resolveHead}
    this.nextId = 1;
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  async fetch(req) {
    const url = new URL(req.url);
    if (url.pathname === "/connect") return this.connect(req);
    if (url.pathname === "/status") return Response.json({ awake: this.ctx.getWebSockets().length > 0 });
    if (url.pathname === "/visit") return this.makeVisit(url.searchParams.get("guest") || "");
    if (url.pathname === "/redeem") return this.redeem(url.searchParams.get("t") || "");
    return this.forward(req);
  }

  // ----- the PC's connection -----
  async connect(req) {
    if (req.headers.get("upgrade") !== "websocket") return new Response("Expected a WebSocket", { status: 426 });
    const pid = req.headers.get("x-profile") || "";
    const key = rand(32);
    await this.ctx.storage.put({ pid, key });
    for (const old of this.ctx.getWebSockets()) { try { old.close(1000, "replaced by a newer connection"); } catch (e) { /* gone */ } }
    this.failAll(503, "That RockWizard reconnected. Try again.");
    const [client, server] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(server);
    server.send(JSON.stringify({ t: "hello", key }));
    await this.seen(pid);
    return new Response(null, { status: 101, webSocket: client });
  }

  async seen(pid) {
    pid = pid || await this.ctx.storage.get("pid");
    if (pid) await this.env.DB.prepare("UPDATE profiles SET relay_seen = ? WHERE id = ?").bind(Date.now(), pid).run().catch(() => {});
  }

  // ----- guests -----
  async makeVisit(guest) {
    if (!/^[0-9a-f]{32}$/.test(guest)) return new Response("bad guest", { status: 400 });
    if (this.ctx.getWebSockets().length === 0) return new Response("asleep", { status: 503 });
    const token = rand(24), t = Date.now();
    const v = (await this.ctx.storage.get("visits")) || {};
    for (const k of Object.keys(v)) if (v[k].exp < t) delete v[k];
    v[token] = { guest, exp: t + VISIT_MS };
    await this.ctx.storage.put("visits", v);
    return Response.json({ token });
  }

  async redeem(token) {
    const v = (await this.ctx.storage.get("visits")) || {}, hit = v[token], t = Date.now();
    if (!hit || hit.exp < t) return new Response("expired", { status: 404 });
    delete v[token];
    await this.ctx.storage.put("visits", v);
    const sid = rand(24), s = (await this.ctx.storage.get("sessions")) || {};
    for (const k of Object.keys(s)) if (s[k].exp < t) delete s[k];
    s[sid] = { guest: hit.guest, exp: t + SESSION_MS };
    await this.ctx.storage.put("sessions", s);
    return Response.json({ sid, maxAge: Math.floor(SESSION_MS / 1000) });
  }

  // Who the guest signed in on this request is, or "" if nobody (or they aren't a guest any more).
  async guestOf(sid) {
    if (!/^[0-9a-f]{48}$/.test(sid)) return "";
    const s = (await this.ctx.storage.get("sessions")) || {}, hit = s[sid];
    if (!hit || hit.exp < Date.now()) return "";
    const pid = await this.ctx.storage.get("pid");
    const row = await this.env.DB.prepare("SELECT 1 AS ok FROM guests WHERE host = ? AND guest = ?").bind(pid, hit.guest).first().catch(() => null);
    return row ? hit.guest : "";
  }

  // ----- handing a visitor's request to the PC -----
  async forward(req) {
    const ws = this.ctx.getWebSockets()[0];
    if (!ws) return new Response("asleep", { status: 502, headers: { "x-relay": "asleep" } });
    if (this.pending.size >= MAX_INFLIGHT) return new Response("That RockWizard is busy. Try again in a moment.", { status: 503, headers: { "retry-after": "5" } });
    const url = new URL(req.url);
    const headers = {};
    const sid = req.headers.get("x-rw-session") || "";
    for (const [k, v] of req.headers) if (!k.toLowerCase().startsWith("x-rw-")) headers[k] = v;   // nobody gets to pose as a guest
    const guest = await this.guestOf(sid);
    if (guest) {
      const ts = String(Date.now()), key = await this.ctx.storage.get("key");
      headers["x-rw-guest"] = guest; headers["x-rw-ts"] = ts; headers["x-rw-sig"] = await sign(key, guest + "|" + ts);
    }
    const id = this.nextId; this.nextId = (this.nextId % 0xffffffff) + 1;
    const { readable, writable } = new TransformStream();
    const entry = { writer: writable.getWriter(), chain: Promise.resolve(), headDone: false, resolveHead: null };
    const head = new Promise((resolve) => { entry.resolveHead = resolve; });
    this.pending.set(id, entry);
    // the visitor going away (closing the tab, skipping a song) tells the PC to stop
    entry.writer.closed.catch(() => { if (this.pending.delete(id)) { try { ws.send(frame(8, id)); } catch (e) { /* gone */ } } });
    try {
      ws.send(frame(1, id, JSON.stringify({ method: req.method, path: url.pathname + url.search, headers })));
      let total = 0;
      if (req.body) {
        for await (const chunk of req.body) {
          total += chunk.length;
          if (total > MAX_BODY) throw new RangeError("too big");
          for (let o = 0; o < chunk.length; o += CHUNK) ws.send(frame(2, id, chunk.subarray(o, o + CHUNK)));
        }
      }
      ws.send(frame(3, id));
    } catch (e) {
      this.pending.delete(id);
      entry.writer.abort(e).catch(() => {});
      return new Response(e instanceof RangeError ? "That upload is too big for the relay" : "That RockWizard went away", { status: e instanceof RangeError ? 413 : 502 });
    }
    const timer = setTimeout(() => entry.resolveHead({ status: 504, headers: {}, text: "That RockWizard didn't answer in time" }), HEAD_MS);
    const h = await head;
    clearTimeout(timer);
    if (h.text !== undefined) { this.pending.delete(id); entry.writer.abort().catch(() => {}); return new Response(h.text, { status: h.status }); }
    const resHeaders = new Headers();
    for (const [k, v] of Object.entries(h.headers || {})) {
      if (Array.isArray(v)) v.forEach((x) => resHeaders.append(k, x)); else resHeaders.set(k, v);
    }
    const noBody = req.method === "HEAD" || [101, 204, 304].includes(h.status);
    if (noBody) { this.pending.delete(id); entry.writer.close().catch(() => {}); return new Response(null, { status: h.status, headers: resHeaders }); }
    return new Response(readable, { status: h.status, headers: resHeaders });
  }

  async webSocketMessage(ws, message) {
    if (typeof message === "string") return;
    const b = new Uint8Array(message);
    if (b.length < 5) return;
    const type = b[0], id = new DataView(b.buffer, b.byteOffset).getUint32(1), entry = this.pending.get(id);
    if (!entry) return;
    const payload = b.subarray(5);
    if (type === 4) {
      try { const h = JSON.parse(dec.decode(payload)); entry.headDone = true; entry.resolveHead({ status: Number(h.status) || 502, headers: h.headers || {} }); }
      catch (e) { entry.resolveHead({ status: 502, headers: {}, text: "That RockWizard sent something the relay couldn't read" }); }
    } else if (type === 5) {
      const chunk = payload.slice();   // the view is only valid during this call
      // tell the PC once the visitor's side has taken it, so a slow phone can't make the hub hold a whole song
      entry.chain = entry.chain.then(() => entry.writer.write(chunk)).then(() => { try { ws.send(frame(9, id, u32(chunk.length))); } catch (e) { /* gone */ } }).catch(() => {});
    } else if (type === 6) {
      entry.chain = entry.chain.then(() => entry.writer.close()).catch(() => {});
      this.pending.delete(id);
    } else if (type === 7) {
      let e = {}; try { e = JSON.parse(dec.decode(payload)); } catch (x) { /* below */ }
      this.pending.delete(id);
      if (!entry.headDone) entry.resolveHead({ status: Number(e.status) || 502, headers: {}, text: String(e.detail || "That RockWizard couldn't answer") });
      else entry.writer.abort(new Error("the PC couldn't finish")).catch(() => {});
    }
  }

  failAll(status, text) {
    for (const [id, entry] of this.pending) {
      this.pending.delete(id);
      if (!entry.headDone) entry.resolveHead({ status, headers: {}, text }); else entry.writer.abort(new Error(text)).catch(() => {});
    }
  }

  async webSocketClose(ws, code, reason) {
    try { ws.close(code, reason); } catch (e) { /* already closed */ }
    if (this.ctx.getWebSockets().length === 0) { this.failAll(502, "That RockWizard went to sleep"); await this.seen(); }
  }

  async webSocketError(ws) {
    if (this.ctx.getWebSockets().length === 0) { this.failAll(502, "That RockWizard went to sleep"); await this.seen(); }
  }
}
