"""The relay client: keeps this PC connected to the RockWizard hub so <handle>.rockwizard.org reaches this app.

The connection goes out from here (nothing connects in), so no router settings are needed. When a
phone or a guest opens <handle>.rockwizard.org, the hub sends the request down this connection, the
app answers it as if it had arrived over a tunnel (it is never "local", so it needs the pairing key
like any phone), and the answer goes back up. The wire format is described in hub/src/relay.js.

Guests. The hub marks a signed-in guest's requests with x-rw-guest and a signature made with a key it
gave this connection when it was opened. We check the signature, and that the guest is still a guest
here, and only then let the app know, by way of a header carrying INTERNAL: a random value made when
this process started and shared with nobody. Everything x-rw-* a visitor sent is dropped first.

It runs only when the owner turned the relay on (cfg["relay_on"]) and the hub is on with an @handle.
"""
import asyncio
import hashlib
import hmac
import http.client
import json
import secrets
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import guests, hub, identity

INTERNAL = secrets.token_urlsafe(24)   # see "Guests" above; sent to the app as x-rw-internal
CHUNK = 128 * 1024
WINDOW = 2 * 1024 * 1024               # response bytes we send before the hub says it passed them on
SKEW = 300                             # seconds a guest signature may differ from this PC's clock
MAX_BODY = 50 * 1024 * 1024
LOCAL_TIMEOUT = 600
DROP = {"host", "connection", "keep-alive", "transfer-encoding", "upgrade", "te", "trailer", "content-length",
        "proxy-authorization", "proxy-authenticate"}

_state = {"connected": False, "error": "", "since": 0.0, "key": ""}
_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None
_thread: threading.Thread | None = None
_poke = threading.Event()


def status() -> dict:
    with _lock:
        return {"connected": _state["connected"], "error": _state["error"], "since": _state["since"]}


def _set(**kw) -> None:
    with _lock:
        _state.update(kw)


def _ws_url(cfg: dict) -> str:
    u = hub.url_of(cfg)
    return ("wss://" + u[8:] if u.startswith("https://") else "ws://" + u[7:] if u.startswith("http://") else u) + "/v1/relay"


def wanted(cfg: dict) -> bool:
    return bool(cfg.get("hub_on") and cfg.get("relay_on") and identity.get().get("handle"))


def poke() -> None:
    """Settings changed: look again now (connect, or drop the connection)."""
    _poke.set()


def start(cfg: dict, port: int) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _thread = threading.Thread(target=_main, args=(cfg, port), daemon=True, name="relay")
    _thread.start()


# ---------- one request from the hub ----------
class _Req:
    __slots__ = ("id", "head", "body", "cancel", "cv", "sent", "acked", "overflow")

    def __init__(self, rid: int, head: dict):
        self.id, self.head, self.body = rid, head, bytearray()
        self.cancel = threading.Event()
        self.cv = threading.Condition()
        self.sent = self.acked = 0
        self.overflow = False


def _trusted_guest(headers: dict) -> str:
    """The guest this request is from if the hub vouched for them with a good signature, else ""."""
    gid, ts, sig = headers.get("x-rw-guest", ""), headers.get("x-rw-ts", ""), headers.get("x-rw-sig", "")
    key = _state.get("key", "")
    if not (gid and ts and sig and key):
        return ""
    try:
        if abs(time.time() - int(ts) / 1000) > SKEW:
            return ""
    except ValueError:
        return ""
    want = hmac.new(key.encode(), f"{gid}|{ts}".encode(), hashlib.sha256).hexdigest()
    return gid if hmac.compare_digest(want, sig) and guests.get(gid) else ""


def _local_headers(r: _Req, port: int) -> dict:
    h = {}
    for k, v in r.head.get("headers", {}).items():
        if k.lower() not in DROP:
            h[k.lower()] = str(v)
    guest = _trusted_guest(h)
    for k in [k for k in h if k.startswith("x-rw-")]:   # nothing a visitor sent counts
        del h[k]
    h.setdefault("x-forwarded-for", "relay")             # always marked: a relayed request is never "local"
    h.setdefault("x-forwarded-proto", "https")
    h["host"] = f"127.0.0.1:{port}"
    if guest:
        h["x-rw-internal"], h["x-rw-guest"] = INTERNAL, guest
    if r.body:
        h["content-length"] = str(len(r.body))
    return h


def trusted_guest(headers) -> str:
    """For the app: the guest id the relay vouched for on this request ("" for anyone else)."""
    got = headers.get("x-rw-internal", "")
    return headers.get("x-rw-guest", "") if got and hmac.compare_digest(got, INTERNAL) else ""


def _serve(r: _Req, port: int, send, reqs: dict) -> None:
    """Answer one request from the hub by making it to the app on this PC, and stream the answer up."""
    conn = None
    try:
        if r.overflow:
            send(7, r.id, json.dumps({"status": 413, "detail": "That upload is too big"}).encode())
            return
        h = _local_headers(r, port)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=LOCAL_TIMEOUT)
        conn.request(r.head.get("method", "GET"), r.head.get("path", "/"), body=bytes(r.body) or None, headers=h)
        res = conn.getresponse()
        out: dict = {}
        for k, v in res.getheaders():
            k = k.lower()
            if k in DROP and k != "content-length":
                continue
            if k == "set-cookie":
                out.setdefault(k, []).append(v)
            else:
                out[k] = v
        send(4, r.id, json.dumps({"status": res.status, "headers": out}).encode())
        while not r.cancel.is_set():
            chunk = res.read1(CHUNK)
            if not chunk:
                break
            with r.cv:   # don't run ahead of what the hub has passed on
                while r.sent - r.acked >= WINDOW and not r.cancel.is_set():
                    r.cv.wait(5)
            if r.cancel.is_set():
                break
            send(5, r.id, chunk)
            with r.cv:
                r.sent += len(chunk)
        if not r.cancel.is_set():
            send(6, r.id)
    except Exception as e:  # the app was busy or went away: tell the hub rather than hang the visitor
        try:
            send(7, r.id, json.dumps({"status": 502, "detail": f"RockWizard couldn't answer ({type(e).__name__})"}).encode())
        except Exception:
            pass
    finally:
        reqs.pop(r.id, None)
        if conn:
            conn.close()


# ---------- the connection ----------
async def _session(cfg: dict, port: int) -> None:
    import websockets
    reqs: dict[int, _Req] = {}
    pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="relay-req")
    loop = asyncio.get_running_loop()
    async with websockets.connect(_ws_url(cfg), additional_headers={"Authorization": "Bearer " + identity.secret()},
                                  user_agent_header="RockWizard", max_size=16 * 1024 * 1024, ping_interval=None,
                                  open_timeout=20, close_timeout=5) as ws:
        def send(t: int, rid: int, payload: bytes = b"") -> None:
            asyncio.run_coroutine_threadsafe(ws.send(struct.pack(">BI", t, rid) + payload), loop).result(120)

        async def keepalive():
            while True:
                await asyncio.sleep(30)
                await ws.send("ping")

        ka = asyncio.create_task(keepalive())
        try:
            while True:
                if not wanted(cfg):
                    return
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=1)
                except asyncio.TimeoutError:
                    continue
                if isinstance(msg, str):
                    if msg.startswith("{"):
                        try:
                            m = json.loads(msg)
                            if m.get("t") == "hello":
                                _set(key=str(m.get("key", "")), connected=True, error="", since=time.time())
                        except ValueError:
                            pass
                    continue
                if len(msg) < 5:
                    continue
                t, rid = struct.unpack(">BI", msg[:5])
                body = msg[5:]
                if t == 1:
                    try:
                        reqs[rid] = _Req(rid, json.loads(body))
                    except ValueError:
                        send(7, rid, b'{"status":400,"detail":"bad request"}')
                elif t == 2 and rid in reqs:
                    r = reqs[rid]
                    if len(r.body) + len(body) > MAX_BODY:
                        r.overflow = True
                    else:
                        r.body += body
                elif t == 3 and rid in reqs:
                    r = reqs[rid]
                    loop.run_in_executor(pool, _serve, r, port, send, reqs)
                elif t == 8 and rid in reqs:
                    reqs[rid].cancel.set()
                    with reqs[rid].cv:
                        reqs[rid].cv.notify_all()
                    del reqs[rid]
                elif t == 9 and rid in reqs and len(body) == 4:
                    r = reqs[rid]
                    with r.cv:
                        r.acked += struct.unpack(">I", body)[0]
                        r.cv.notify_all()
        finally:
            ka.cancel()
            for r in reqs.values():
                r.cancel.set()
                with r.cv:
                    r.cv.notify_all()
            pool.shutdown(wait=False, cancel_futures=True)


def _main(cfg: dict, port: int) -> None:
    global _loop
    _loop = asyncio.new_event_loop()
    asyncio.set_event_loop(_loop)
    delay = 2.0
    while True:
        if not wanted(cfg):
            _set(connected=False, error="", key="")
            _poke.wait(10)
            _poke.clear()
            continue
        began = time.time()
        try:
            _loop.run_until_complete(_session(cfg, port))
            _set(connected=False, key="")
        except Exception as e:
            msg = str(e) or type(e).__name__
            _set(connected=False, key="", error=("The hub turned the relay down: " + msg) if "403" in msg or "401" in msg else
                 f"Couldn't keep a line open to the hub ({msg[:80]}). Trying again.")
        if time.time() - began > 60:
            delay = 2.0   # it had been working: reconnect quickly
        _poke.wait(delay)
        _poke.clear()
        delay = min(delay * 2, 60.0)
