"""RockWizard's local server: the desktop window and the phone web app both talk to it.

Runs on this PC (its GPU does the work). Requests from this PC are always allowed; from other
devices (a phone over the home network or Tailscale) only with the pairing key, which the phone
gets once from the QR code / link in Settings and then keeps as a cookie.

    python -m chc.server            (http://127.0.0.1:8765; the desktop app starts it itself, see rockwizard_server.pyw)
"""
import hashlib
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import audio, card, eta, feedback, fixbot, fixes, sections, shelf, songfixes, spots, gamescores, guests, hub, library, ml, pipeline, preview, identity, relay, rechart, review, samples, search, social, guitar, stage, startup, suggest, tidy, updater, version

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
CONFIG = library.config_path()  # shared with the earlier desktop app
PORT = int(os.environ.get("ROCKWIZARD_PORT") or 8765)  # the env var is for tests, which run beside the real app
AUDIO_EXT = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".opus", ".aac", ".wma"}
STEM_NAMES = {"bass", "drums", "other", "vocals", "guitar", "piano", "keys", "song", "crowd", "preview",
              "rhythm", "drums_1", "drums_2", "drums_3", "drums_4", "no_vocals", "instrumental"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------- settings ----------
def load_config() -> dict:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    changed = False
    if not cfg.get("songs_dir"):
        cfg["songs_dir"] = str(Path.home() / "Documents" / "Clone Hero" / "Songs")
        changed = True
    if not cfg.get("pair_key"):
        cfg["pair_key"] = secrets.token_urlsafe(16)
        changed = True
    songs = Path(cfg["songs_dir"])
    # guesses for a usual Clone Hero install: <Clone Hero>\songs\<staging>, \songs\Quickplay
    if not cfg.get("live_dir") and (songs.parent / "Quickplay").is_dir() and songs.name != "Quickplay":
        cfg["live_dir"] = str(songs.parent / "Quickplay")
        changed = True
    if not cfg.get("clonehero_exe"):
        for p in [songs, *songs.parents][:4]:
            if (p / "Clone Hero.exe").exists():
                cfg["clonehero_exe"] = str(p / "Clone Hero.exe")
                changed = True
                break
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except OSError:
        pass


cfg = load_config()


def staging_dir() -> Path:
    return Path(cfg.get("songs_dir"))


def live_dir() -> Path | None:
    return Path(cfg["live_dir"]) if cfg.get("live_dir") else None


# ---------- jobs ----------
@dataclass
class Job:
    id: str
    kind: str                 # "convert" or "update"
    title: str
    steps: list
    status: str = "queued"    # queued, running, done, failed, cancelled
    step: int = -1
    progress: float = 0.0
    message: str = ""
    result: dict = field(default_factory=dict)
    created: float = field(default_factory=time.time)
    args: dict = field(default_factory=dict)
    by: str = ""              # name of the friend who added it ("" for the owner)
    who: str = ""             # the name of whoever added it, the owner included (activity feed)
    votes: list = field(default_factory=list)  # names of the people who want it sooner
    note: str = ""            # something to show under it ("no drums")
    started: float = 0.0
    marks: list = field(default_factory=list)  # (step, when it began), for the time left (chc.eta)

    def __setattr__(self, name, value):
        if name == "step" and value >= 0 and value != self.step:
            self.marks.append((value, time.time()))
        object.__setattr__(self, name, value)


jobs: dict[str, Job] = {}
job_queue: "queue.Queue[str]" = queue.Queue()
stops: dict[str, threading.Event] = {}
CONVERT_STEPS = ["Downloading the song"] + pipeline.STEPS
GUARDED_ARTISTS = ("taylor swift",)  # charting these takes four popups and a quiz (web/app.js swiftGate)


def add_job(kind, label, steps, by="", who="", **args) -> Job:
    """label is what the queue shows; args (artist, title, path, url...) go to the job runner.
    (Not called 'title': the song's title arrives in args under that name.)"""
    note = "no " + " or ".join(args["skip"]) if args.get("skip") else ""
    j = Job(uuid.uuid4().hex[:10], kind, label, steps, args=args, by=by, who=who, note=note)
    jobs[j.id] = j
    stops[j.id] = threading.Event()
    job_queue.put(j.id)
    return j


def public(j: Job) -> dict:
    d = asdict(j)
    d.pop("args")
    d.pop("marks")
    if j.status == "running":
        d["elapsed"], d["left"] = time.time() - j.started, eta.left(j)
    elif j.status == "queued":
        running = [x for x in list(jobs.values()) if x.status == "running"]
        ahead = sorted((x for x in list(jobs.values()) if x.status == "queued"), key=_turn)
        ahead = ahead[:next((n for n, x in enumerate(ahead) if x.id == j.id), 0)]
        d["wait"] = sum(eta.left(x) for x in running) + sum(eta.total(x) for x in ahead)
        d["left"] = eta.total(j)
    return d


def run_convert(j: Job, stop: threading.Event):
    a = j.args
    tmp = Path(tempfile.mkdtemp(prefix="rw_job_"))
    try:
        src, offset = a.get("path"), 0
        if a.get("url"):
            j.step = 0
            src = search.youtube_download(a["url"], tmp, lambda f: setattr(j, "progress", 0.12 * f), stop)
            offset = 1
        artist, title = a.get("artist", ""), a.get("title", "") or Path(src).stem
        # proper spelling, names the right way round, and the album only of a song that matches
        artist, title, details = search.resolve(artist, title, seconds=a.get("seconds") or 0,
                                                hint=a.get("channel") or "")
        j.title = f"{artist + ' - ' if artist else ''}{title}"
        found = [] if a.get("anyway") else already_have(artist, title, queued=False)
        if found:  # stop before the graphics card does anything
            j.result = {"have": found}
            raise RuntimeError(f"Not made: you already have {found[0]['artist']} - {found[0]['title']} ({WHERE[found[0]['where']]})")
        cover = search.cover_art(details, tmp / "cover.jpg") if details else None
        start = 0.12 if a.get("url") else 0.0

        def on_step(i):
            j.step = i + offset

        def on_progress(f):
            j.progress = start + (1 - start) * f
        res = pipeline.make_song(Path(src), artist, title, staging_dir(), charter=a.get("charter") or cfg.get("charter", ""),
                                 on_step=on_step, on_progress=on_progress, stop=stop,
                                 details=details, cover=cover, skip=a.get("skip") or ())
        shutil.rmtree(res.preview_dir, ignore_errors=True)
        try:  # same names and capitals as the rest of the library
            res.song_dir = tidy.tidy_one(res.song_dir, artist_map=artist_map())
        except (FileExistsError, OSError):
            pass
        if j.by:  # shows on Clone Hero's loading screen, and in RockWizard
            tidy.write_ini(res.song_dir, {"chc_added_by": j.by, "loading_phrase": f"Suggested by {j.by}"})
        rep = review.check(res.song_dir, live_dir())
        j.result = {"folder": str(res.song_dir), "counts": res.counts, "verdict": rep.verdict,
                    "replaced": [str(p) for p in res.replaced]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_update(j: Job, stop: threading.Event):
    folder = Path(j.args["folder"])
    saved = pipeline.update_song(folder, on_step=lambda i: setattr(j, "step", i),
                                 on_progress=lambda f: setattr(j, "progress", f), stop=stop)
    rep = review.check(folder, live_dir())
    j.result = {"folder": str(folder), "backup": str(saved), "verdict": rep.verdict}


def run_spots(j: Job, stop: threading.Event):
    folder = Path(j.args["folder"])
    out = pipeline.find_spots(folder, on_step=lambda i: setattr(j, "step", i),
                              on_progress=lambda f: setattr(j, "progress", f), stop=stop)
    j.result = {"folder": str(folder), "spots": sum(len(v) for v in out["spots"].values())}


def run_fill(j: Job, stop: threading.Event):
    a = j.args
    folder = Path(a["folder"])
    added = pipeline.fill_gap(folder, a["inst"], a["spans"], j.who, on_step=lambda i: setattr(j, "step", i),
                              on_progress=lambda f: setattr(j, "progress", f), stop=stop)
    _reviews.pop(str(folder), None)
    j.result = {"folder": str(folder), "added": added}


def run_rechart(j: Job, stop: threading.Event):
    folder = Path(j.args["folder"])
    saved = rechart.run(folder, j.args["plan"], on_step=lambda i: setattr(j, "step", i),
                        on_progress=lambda f: setattr(j, "progress", f), stop=stop)
    j.result = {"folder": str(folder), "backup": str(saved)}


def next_job() -> Job | None:
    """The waiting job to run now: the one most people voted for, then the oldest."""
    waiting = [j for j in jobs.values() if j.status == "queued"]
    return min(waiting, key=_turn) if waiting else None


def _turn(j: Job):
    return -len(j.votes), j.created


def worker():
    while True:
        job_queue.get()  # one token per job added; which job runs is next_job's call
        j = next_job()
        if j is None:
            continue
        jid = j.id
        j.started = time.time()
        j.status = "running"
        try:
            {"convert": run_convert, "update": run_update, "rechart": run_rechart, "spots": run_spots, "fill": run_fill}[j.kind](j, stops[jid])
            j.status, j.progress, j.step = "done", 1.0, len(j.steps)
            eta.record(j)
            if j.kind == "convert":
                _people["t"] = 0
                social.log("ready", j.who, f"has a song ready: {j.title}", title=j.title,
                           folder=j.result.get("folder", ""))
        except pipeline.Cancelled:
            j.status = "cancelled"
        except Exception as e:
            traceback.print_exc()
            j.status = "cancelled" if stops[jid].is_set() else "failed"
            j.message = str(e).splitlines()[0] if str(e) else e.__class__.__name__
            if j.status == "failed" and j.kind == "convert" and not (j.result or {}).get("have"):
                social.log("failed", j.who, f"had a song that couldn't be charted: {j.title}", title=j.title)


threading.Thread(target=worker, daemon=True).start()


# ---------- devices ----------
# Every phone/browser gets its own id cookie (rw_dev). The owner's devices (and this PC) act as the
# owner; anyone else is asked their name once, and songs they add are tagged with it.
# One person on one kind of device is one record, however many times they scan the QR code: an
# iPhone keeps separate cookies for Safari, for each home-screen app and for private tabs, so a
# new scan arrives looking like a new phone. When it gives a name that a device of the same kind
# already has, its cookie becomes an alias of that record (cfg["device_alias"]).
DEVICE_COOKIE = "rw_dev"
UNNAMED_KEEP = 3600  # seconds a device that never gave a name is remembered
_devices_lock = threading.Lock()


def devices() -> dict:
    return cfg.setdefault("devices", {})


def aliases() -> dict:
    return cfg.setdefault("device_alias", {})


def device_id(request: Request) -> str:
    """The id of this browser's device record ("" when it has none yet)."""
    did = request.cookies.get(DEVICE_COOKIE, "")
    did = aliases().get(did, did)
    return did if did in devices() else ""


def _same_person(a: dict, b: dict) -> bool:
    return bool(a.get("name")) and social.key_of(a["name"]) == social.key_of(b.get("name", "")) \
        and a.get("kind") == b.get("kind")


def _fold(keep: str, drop: str) -> None:
    """Make device `drop` the same record as `keep`: its cookie, and any that pointed at it, now
    lead to `keep`."""
    devs, al = devices(), aliases()
    gone = devs.pop(drop, None) or {}
    k = devs[keep]
    k["last"] = max(k.get("last", 0), gone.get("last", 0))
    k["owner"] = bool(k.get("owner") or gone.get("owner"))
    for cookie, target in list(al.items()):
        if target == drop:
            al[cookie] = keep
    al[drop] = keep


def merge_devices() -> int:
    """Fold records of the same person on the same kind of device into the oldest one, and drop
    aliases that lead nowhere. Run at start, so doubles from before this rule are tidied too."""
    with _devices_lock:
        devs, n = devices(), 0
        for did in sorted(devs, key=lambda k: devs[k].get("first", 0)):
            if did not in devs:
                continue
            for other in [k for k, v in devs.items() if k != did and _same_person(devs[did], v)]:
                _fold(did, other)
                n += 1
        al = aliases()
        for cookie in [c for c, target in al.items() if target not in devs]:
            del al[cookie]
        if n:
            save_config(cfg)
        return n


TUNNEL_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "cf-ray", "tailscale-funnel-request")


def via_tunnel(request: Request) -> bool:
    """A tunnel (Cloudflare Tunnel, Tailscale Funnel) hands outside visitors to the app from this
    PC itself, but marks them with a forwarding header."""
    return any(h in request.headers for h in TUNNEL_HEADERS)


def is_local(request: Request) -> bool:
    """Only someone sitting at this PC: a loopback connection that no tunnel passed on."""
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost") and not via_tunnel(request)


def device_of(request: Request) -> dict | None:
    """The device record for this request; None on the PC itself (always the owner)."""
    return getattr(request.state, "device", None)


def is_owner(request: Request) -> bool:
    d = device_of(request)
    return d is None or bool(d.get("owner"))


def added_by(request: Request) -> str:
    """The friend's name to tag new songs with, or "" for the owner."""
    d = device_of(request)
    return "" if d is None or d.get("owner") else (d.get("name") or "a friend")


def charter_of(request: Request) -> str:
    """The "charted by" name for a song this request adds to the queue: the device's name, or
    the name in Settings on the PC itself (and for a device that has no name yet)."""
    d = device_of(request)
    return (d.get("name") if d else "") or cfg.get("charter", "")


def rater(request: Request) -> str:
    """Who is rating a chart: the device's name (the PC is the owner)."""
    d = device_of(request)
    if d is None:
        return owner_name()
    return d.get("name") or "a friend"


def owner_names() -> list:
    """The names this PC's owner goes by. A new install has none stored until the welcome asks, so
    until then it's the charter name, or the Windows user's name."""
    got = cfg.get("owner_names")
    return got if got else [cfg.get("charter") or os.environ.get("USERNAME", "").title() or "Me"]


def owner_name() -> str:
    return owner_names()[0]


def who(request: Request) -> str:
    """This person's name for the things friends see: the feed, votes, hearts, the setlist."""
    d = device_of(request)
    if d is None:
        return owner_name()
    return d.get("name") or "A friend"


def require_owner(request: Request):
    if not is_owner(request):
        raise HTTPException(403, "Only RockWizard's owner can do that")


def _track_device(request: Request) -> tuple[dict, str | None]:
    """Find or make this browser's device record; returns (record, new cookie id or None)."""
    did = request.cookies.get(DEVICE_COOKIE, "")
    now = time.time()
    with _devices_lock:
        devs = devices()
        did = aliases().get(did, did)
        if did in devs:
            d = devs[did]
            if now - d.get("last", 0) > 60:
                d["last"] = now
                save_config(cfg)
            return d, None
        if request.url.path != "/":
            # only the page itself registers a device: a phone's first page load fires several
            # requests at once, which would otherwise each make their own record
            return {"name": "", "owner": False, "kind": ""}, None
        # scans that never gave a name leave nothing behind
        for k in [k for k, v in devs.items() if not v.get("name") and now - v.get("last", 0) > UNNAMED_KEEP]:
            del devs[k]
        did = secrets.token_urlsafe(12)
        agent = request.headers.get("user-agent", "")
        kind = "iPhone" if "iPhone" in agent else "iPad" if "iPad" in agent else "Android" if "Android" in agent \
            else "Mac" if "Macintosh" in agent else "Windows" if "Windows" in agent else "Browser"
        # the phone that was already paired before devices were tracked is the owner's
        paired_before = request.cookies.get("rw_key") == cfg["pair_key"] and not request.query_params.get("key")
        first_owner = paired_before and not via_tunnel(request) and not any(x.get("owner") for x in devs.values())
        devs[did] = d = {"name": cfg.get("charter", "") if first_owner else "", "owner": first_owner,
                         "kind": kind, "first": now, "last": now}
        save_config(cfg)
        return d, did


def _relay_guest(gid: str) -> dict | None:
    """The device record for a guest who came in through the relay (a friend's powers, under the name
    they go by here), or None if they aren't a guest of this app."""
    rec = guests.get(gid) if gid else None
    if not rec:
        return None
    now, key = time.time(), "hub-" + gid
    with _devices_lock:
        devs = devices()
        d = devs.get(key)
        if d is None:
            d = devs[key] = {"name": guests.here_name(rec), "owner": False, "kind": "RockWizard", "first": now, "last": now}
            save_config(cfg)
        else:
            d["name"] = guests.here_name(rec)
            if now - d.get("last", 0) > 60:
                d["last"] = now
                save_config(cfg)
    return d


merge_devices()


# ---------- app + access ----------
app = FastAPI(title="RockWizard")
_seen = {"pc": 0.0}  # when this PC's own window last asked for anything
_people = {"t": 0.0, "added": {}, "songs": [], "shelf": []}  # every song, and who added it, read from the libraries now and then


@app.middleware("http")
async def access(request: Request, call_next):
    if request.url.path.startswith("/maker/"):  # the avatar maker's own files: the key in the address
        return await call_next(request)         # lets them through (see maker_file)
    local = is_local(request)
    guest = None   # a guest of this RockWizard whom the hub vouched for, through the relay
    if not local and request.client and request.client.host in ("127.0.0.1", "::1"):
        guest = _relay_guest(relay.trusted_guest(request.headers))
    key = request.query_params.get("key") or request.cookies.get("rw_key")
    if not local and guest is None and key != cfg["pair_key"]:
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": "This device isn't paired. Scan the invite code from RockWizard's Friends tab (Invite someone)."},
                                status_code=401)
        return HTMLResponse("<div style='font-family:system-ui;padding:24px;max-width:560px'>"
                            "<h2>RockWizard: this device isn't paired yet</h2>"
                            "<p>Ask the host to show the invite code (Friends &rarr; People &rarr; Invite someone) and scan it with your camera.</p>"
                            "<p style='color:#666'>On the PC that runs RockWizard, open "
                            "<a href='http://localhost:8765'>localhost:8765</a> instead.</p></div>",
                            status_code=401)
    new_id = None
    if guest is not None:
        request.state.device = guest
    elif not local:
        request.state.device, new_id = _track_device(request)
    else:
        _seen["pc"] = time.time()
    response = await call_next(request)
    https = request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
    if not local and request.query_params.get("key") == cfg["pair_key"]:
        response.set_cookie("rw_key", cfg["pair_key"], max_age=10 * 365 * 86400, samesite="lax", secure=https)
    if new_id:
        response.set_cookie(DEVICE_COOKIE, new_id, max_age=10 * 365 * 86400, samesite="lax", secure=https)
    return response


def _visiting(request: Request, name: str) -> dict | None:
    """A guest who has a RockWizard of their own and is using this one: the app says whose it is, and wears
    the host's theme and home line, so it's plain they're in someone else's. Plain guests (no card of
    their own here) and the host's own devices get None."""
    if not name or is_owner(request):
        return None
    key = social.key_of(name)
    rec = next((g for g in guests.all_guests() if social.key_of(guests.here_name(g)) == key), None)
    if not rec:
        return None
    host, mine = owner_name(), rec["card"].get("handle") or ""
    return {"host": host, "theme": social.theme_of(host), "home": social.home_of(host) or f"{host}'s home base",
            "back": f"https://{mine}.{hub.relay_domain(cfg)}" if mine else ""}


@app.get("/api/me")
def me(request: Request):
    d = device_of(request)
    name = who(request) if d is None or d.get("name") else ""
    return {"local": d is None, "owner": is_owner(request), "name": cfg.get("charter", "") if d is None else d.get("name", ""),
            "who": name, "color": social.color_of(name) if name else "", "colors": social.COLORS,
            "avatar": social.avatar_of(name) if name else None, "avatar_parts": social.AVATAR_PARTS,
            "photo": social.photo_of(name) if name else 0, "logo_parts": social.LOGO_PARTS,
            "theme": social.theme_of(name) if name else "wizard", "themes": social.THEMES,
            "home": social.home_of(name) if name else "", "visiting": _visiting(request, name)}


@app.post("/api/me")
async def set_me(request: Request):
    d = device_of(request)
    b = await request.json()
    try:
        if "color" in b:  # a person's colour in the feed and on their songs
            social.set_color(who(request), str(b["color"]))
        if "avatar" in b:  # built on their profile page; null goes back to initials
            social.set_avatar(who(request), b["avatar"])
        if "theme" in b:  # their colour theme for the whole app, wherever they're signed in
            social.set_theme(who(request), str(b["theme"]))
        if "home" in b:  # the line under the logo: whose home base this is
            social.set_home(who(request), b["home"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    if "photo" in b and not b["photo"]:  # back to the built avatar (or initials)
        photo_path(who(request)).unlink(missing_ok=True)
        social.set_photo(who(request), 0)
    if "name" not in b and any(k in b for k in ("color", "avatar", "photo", "theme", "home")):
        return me(request)
    if d is None:
        raise HTTPException(400, "This PC is the owner's")
    name = " ".join(str(b.get("name", "")).split())[:40]
    if not name:
        raise HTTPException(400, "Please type your name")
    with _devices_lock:
        d["name"] = name
        # the owner's own name gives full rights on any device (it's among friends)
        if name.lower() in {n.lower() for n in owner_names()}:
            d["owner"] = True
        # someone who is already here on this kind of device: the same profile, not a second one
        mine = next((k for k, v in devices().items() if v is d), "")
        known = min((k for k, v in devices().items() if v is not d and _same_person(d, v)),
                    key=lambda k: devices()[k].get("first", 0), default="")
        if mine and known:
            devices()[known]["name"] = name  # keeps the spelling just typed
            _fold(known, mine)
            request.state.device = devices()[known]
        save_config(cfg)
    return me(request)


# ---------- stage characters (beta): your own 3D character in YARG (chc.stage) ----------
def _my_name(request: Request) -> str:
    d = device_of(request)
    if d is not None and not d.get("name"):
        raise HTTPException(400, "Tell RockWizard your name first")
    return who(request)


def _nightly_ids(name: str) -> set:
    """The YARG Nightly profiles that count as this person's (linked in Settings, or by name)."""
    people = _people_names()
    return {p["id"] for p in stage.profiles()
            if social.key_of(_yarg_person(p["id"], p["name"], people) or "") == social.key_of(name)}


@app.get("/api/me/character")
def my_character(request: Request):
    name = _my_name(request)
    rec, ids = stage.record(name), _nightly_ids(name)
    return {"ready_to_convert": bool(stage.tools(cfg)), "character": rec, "profiles": len(ids),
            "installed": bool(rec) and stage.installed(name, ids), "name": name,
            "maker": f"/maker/{stage.MAKER_KEY}/" if stage.tools(cfg) and stage.maker_root(cfg) else ""}


@app.post("/api/me/character")
async def add_character(request: Request, file: UploadFile = File(...), picture: UploadFile | None = File(None)):
    """Someone's VRM 1.0 model: kept on this PC and converted for YARG."""
    name = _my_name(request)
    if not stage.tools(cfg):
        raise HTTPException(400, "The host PC isn't set up to convert characters yet")
    data = await file.read(stage.MAX_BYTES + 1)
    if len(data) > stage.MAX_BYTES:
        raise HTTPException(413, "That model is too big (80 MB at most)")
    shot = await picture.read(4 * 1024 * 1024) if picture else None
    try:
        stage.add(name, data, cfg, shot)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return my_character(request)


@app.get("/api/me/character/model")
def character_model(request: Request):
    """Their own model, so the maker can reopen it as they left it."""
    f = stage.model(_my_name(request))
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="model/gltf-binary", headers={"Cache-Control": "no-store"})


MAKER_TYPES = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
               ".wasm": "application/wasm", ".webp": "image/webp", ".jpg": "image/jpeg", ".png": "image/png",
               ".svg": "image/svg+xml", ".ico": "image/x-icon"}  # Windows' own guesses can stop scripts loading
# Added to the maker's page: hide what can't work inside RockWizard, and take a head-and-shoulders
# snapshot for the profile card when Send is pressed (its files carry no picture).
MAKER_EXTRA = """<style>#share,#download,#download-glb,#panel-glb,#fixlink,#panel-fixlink{display:none!important}</style>
<script>
document.addEventListener("click", (e) => {
  const host = new URLSearchParams(location.search).get("host"), ed = window.avatarEditor;
  if (!host || !ed || !e.target.closest("#send")) return;
  try {
    let top = 0;  // metres: the maker's parts are in their own units, scaled by the group that holds them
    ed.avatar.updateMatrixWorld(true);
    ed.avatar.traverse((m) => {
      if (!m.geometry) return;
      const at = m.geometry.attributes.position, drawn = m.geometry.index, e = m.matrixWorld.elements;
      // only the points that are drawn: the buffers also hold helpers above the head
      for (let i = 0, n = drawn ? drawn.count : at.count; i < n; i++) {
        top = Math.max(top, e[5] * at.getY(drawn ? drawn.getX(i) : i) + e[13]);
      }
    });
    const cam = ed.camera.clone(); cam.fov = 22; cam.position.set(0, top - 0.17, 1.2); cam.lookAt(0, top - 0.17, 0);
    const hidden = !ed.avatar.visible; ed.avatar.visible = true;  // Preview swaps in a copy: draw ours
    cam.updateProjectionMatrix(); ed.renderer.render(ed.scene, cam);
    ed.avatar.visible = !hidden;
    const view = ed.renderer.domElement, side = Math.min(view.width, view.height), out = document.createElement("canvas");
    out.width = out.height = 320;
    out.getContext("2d").drawImage(view, (view.width - side) / 2, (view.height - side) / 2, side, side, 0, 0, 320, 320);
    parent.postMessage({ type: "rockwizard:picture", png: out.toDataURL("image/png") }, host);
  } catch (err) { console.warn("No snapshot:", err); }
}, true);
</script>"""


@app.get("/maker/{key}/{path:path}")
def maker_file(key: str, path: str, request: Request):
    """The avatar maker is someone else's code, so the browser is told to wall it off: no cookies, no
    reach into RockWizard's pages or data, and it may only load from its own folder."""
    root = stage.maker_root(cfg)
    if not root or not secrets.compare_digest(key.encode(), stage.MAKER_KEY.encode()) \
            or ":" in path or "\\" in path or path.startswith("/"):
        raise HTTPException(404)
    f = (root / path).resolve()
    if f.is_dir():
        f = f / "index.html"
    if not f.is_relative_to(root) or not f.is_file():
        raise HTTPException(404)
    host = request.headers.get("host", "")
    if not re.fullmatch(r"[\w.\-\[\]:]+", host):
        raise HTTPException(400)
    proto = "https" if request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https" else "http"
    own = f"{proto}://{host}/maker/{key}/"
    headers = {"Access-Control-Allow-Origin": "*", "X-Content-Type-Options": "nosniff",
               "Content-Security-Policy": f"sandbox allow-scripts; default-src {own} blob: data: 'unsafe-inline' "
                                          "'wasm-unsafe-eval'; frame-src 'none'; form-action 'none'; base-uri 'none'"}
    kind = MAKER_TYPES.get(f.suffix.lower(), "application/octet-stream")
    if f == root / "editor" / "index.html":
        page = f.read_text(encoding="utf-8").replace("</body>", MAKER_EXTRA + "</body>")
        return HTMLResponse(page, headers=headers | {"Cache-Control": "no-store"})
    return FileResponse(f, media_type=kind, headers=headers)


@app.post("/api/me/character/use")
def use_character(request: Request):
    name = _my_name(request)
    try:
        stage.install(name, _nightly_ids(name))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f"Couldn't write to YARG's folder: {e}")
    return my_character(request)


@app.delete("/api/me/character")
def drop_character(request: Request):
    try:
        stage.remove(_my_name(request))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f"Couldn't write to YARG's folder: {e}")
    return my_character(request)


@app.get("/api/character/picture")
def character_picture(name: str):
    f = stage.thumb(name)
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/jpeg")


# ---------- stage guitar (beta): your own paint on YARG's guitar (chc.guitar) ----------
@app.get("/api/me/guitar")
def my_guitar(request: Request):
    name = _my_name(request)
    ids = _nightly_ids(name)
    rec, ready = guitar.record(name), bool(stage.tools(cfg))
    return {"ready_to_convert": ready, "layers": guitar.layers(cfg) if ready else {"ready": False, "error": ""},
            "layers_id": guitar.layers_dir().name, "guitar": rec, "profiles": len(ids),
            "installed": bool(rec) and guitar.installed(name, ids), "artwork": guitar.artwork(name).is_file()}


@app.post("/api/me/guitar")
async def make_guitar(request: Request, design: str = Form(...), art: UploadFile = File(...),
                      artwork: UploadFile | None = File(None)):
    """Their colours and the body art their browser drew; this PC builds the guitar."""
    name = _my_name(request)
    if not stage.tools(cfg):
        raise HTTPException(400, "The host PC isn't set up to make guitars yet")
    body = await art.read(guitar.MAX_BYTES + 1)
    extra = await artwork.read(guitar.MAX_BYTES + 1) if artwork else None
    if len(body) > guitar.MAX_BYTES or len(extra or b"") > guitar.MAX_BYTES:
        raise HTTPException(413, "That picture is too big (12 MB at most)")
    try:
        choices = json.loads(design)
        if not isinstance(choices, dict):
            raise ValueError("Pick every colour first.")
        guitar.save(name, choices, body, extra, cfg)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return my_guitar(request)


@app.post("/api/me/guitar/use")
def use_guitar(request: Request):
    name = _my_name(request)
    try:
        guitar.install(name, _nightly_ids(name))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f"Couldn't write to YARG's folder: {e}")
    return my_guitar(request)


@app.delete("/api/me/guitar")
def drop_guitar(request: Request):
    try:
        guitar.remove(_my_name(request))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f"Couldn't write to YARG's folder: {e}")
    return my_guitar(request)


@app.get("/api/me/guitar/art")
def guitar_artwork(request: Request):
    """Their own picture, so the card can redraw the design as they left it."""
    f = guitar.artwork(_my_name(request))
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/guitar/layer")
def guitar_layer(part: str, v: str = ""):
    f = guitar.layers_dir() / f"{part}.png"
    if part not in guitar.PARTS or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png")


# ---------- profile photos: kept on this PC, small and square ----------
PHOTOS = Path.home() / ".rockwizard_avatars"
PHOTO_MAX_BYTES = 25 * 1024 * 1024
PHOTO_SIZE = 320


def photo_path(name: str) -> Path:
    import hashlib
    return PHOTOS / (hashlib.sha1(social.key_of(name).encode()).hexdigest()[:16] + ".jpg")


@app.post("/api/me/photo")
async def set_photo(request: Request, file: UploadFile = File(...)):
    """Use a picture as this person's avatar: cropped to a square, made small, stored here."""
    name = who(request)
    if device_of(request) is not None and not device_of(request).get("name"):
        raise HTTPException(400, "Tell RockWizard your name first")
    data = await file.read(PHOTO_MAX_BYTES + 1)
    if len(data) > PHOTO_MAX_BYTES:
        raise HTTPException(413, "That picture is too big (25 MB at most)")
    try:
        import io
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 60_000_000:
            raise ValueError("too many pixels")
        img = ImageOps.exif_transpose(img).convert("RGB")
        img = ImageOps.fit(img, (PHOTO_SIZE, PHOTO_SIZE), Image.LANCZOS)
        PHOTOS.mkdir(parents=True, exist_ok=True)
        img.save(photo_path(name), "JPEG", quality=88)
    except Exception as e:
        raise HTTPException(400, f"That file isn't a picture RockWizard can read ({e.__class__.__name__}). "
                                 "Try a JPG or PNG.")
    social.set_photo(name, int(time.time() * 1000))
    return me(request)


@app.get("/api/avatar/photo")
def avatar_photo(name: str):
    f = photo_path(name)
    if not social.photo_of(name) or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=604800"})


@app.get("/api/devices")
def device_list(request: Request):
    require_owner(request)
    mine = device_id(request)
    return [{"id": k, "this": k == mine and device_of(request) is not None, **v}
            for k, v in sorted(devices().items(), key=lambda kv: -kv[1].get("last", 0))]


@app.post("/api/devices/{did}")
async def device_set(did: str, request: Request):
    require_owner(request)
    b = await request.json()
    d = devices().get(did) or {}
    if not d:
        raise HTTPException(404)
    if "owner" in b:
        d["owner"] = bool(b["owner"])
    if "name" in b:
        d["name"] = " ".join(str(b["name"]).split())[:40]
    save_config(cfg)
    return d


@app.delete("/api/devices/{did}")
def device_forget(did: str, request: Request):
    """Forget a device: next time it's asked for a name again (it stays paired)."""
    require_owner(request)
    with _devices_lock:
        devices().pop(did, None)
        for cookie in [c for c, target in aliases().items() if target == did]:
            del aliases()[cookie]
        save_config(cfg)
    return {"ok": True}


def body_folder(path: str, base: Path | None = None) -> Path:
    p = Path(path)
    if not p.exists():
        raise HTTPException(404, f"{p} not found")
    return p


def already_have(artist: str, title: str, queued: bool = True) -> list[dict]:
    """Every version of this song already here: in the game, on the shelf, in staging, or (queued)
    waiting to be made."""
    if not title:
        return []
    rows = song_index() + _people["shelf"]
    found = [{"where": r["where"], "artist": r["artist"], "title": r["title"], "ours": r["ours"]}
             for r in rows if library.same_song(artist, title, r["artist"], r["title"])]
    if queued:
        found += [{"where": "queue", "artist": j.args.get("artist", ""), "title": j.args.get("title", ""), "ours": True}
                  for j in list(jobs.values()) if j.kind == "convert" and j.status in ("queued", "running")
                  and library.same_song(artist, title, j.args.get("artist", ""), j.args.get("title", ""))]
    return found


def mark_have(songs: list) -> list:
    """Say, for each of a friend's songs (dicts with artist and title), whether it's already here (in the game,
    on the shelf, in staging or waiting in the queue): sets s["have"]. Indexed by title, so a card of
    thousands of songs is quick."""
    pairs = [(r["artist"], r["title"]) for r in song_index() + _people["shelf"]]
    pairs += [(j.args.get("artist", ""), j.args.get("title", "")) for j in list(jobs.values())
              if j.kind == "convert" and j.status in ("queued", "running")]
    idx: dict = {}
    for a, t in pairs:
        for k in library._title_keys(t):
            idx.setdefault(k, set()).add((a, t))
    for s in songs:
        cand = {c for k in library._title_keys(s.get("title", "")) for c in idx.get(k, ())}
        s["have"] = any(library.same_song(s.get("artist", ""), s.get("title", ""), a, t) for a, t in cand)
    return songs


WHERE = {"quickplay": "in the game", "shelf": "on the shelf", "staging": "in staging", "queue": "already in the queue"}


def have_gate(req: Request, artist: str, title: str, anyway) -> dict | None:
    """What to answer instead of adding a song that's already here: the owner is asked
    (and may send it again with anyway), friends are told. None: go ahead."""
    found = [] if anyway else already_have(artist, title)
    if not found:
        return None
    if not is_owner(req):
        first = found[0]
        raise HTTPException(409, f"{first['artist']} - {first['title']} is {WHERE[first['where']]}"
                                 + (": ask the owner to bring it back" if first["where"] == "shelf" else ""))
    return {"have": found, "artist": artist, "title": title}


# ---------- jobs API ----------
@app.get("/api/jobs")
def list_jobs():
    return [public(j) for j in sorted(jobs.values(), key=lambda j: -j.created)][:100]


def skipped(value) -> list:
    """The instruments asked to be left out of a new chart (a list, or "drums,bass")."""
    names = value.split(",") if isinstance(value, str) else value or []
    skip = sorted({str(n).strip() for n in names} & set(rechart.TRACK))
    if set(rechart.INSTS) <= set(skip):
        raise HTTPException(400, "Leave at least one of guitar, bass or drums on")
    return skip


@app.post("/api/jobs/upload")
async def job_upload(request: Request, file: UploadFile = File(...), artist: str = Form(""), title: str = Form(""),
                     skip: str = Form(""), anyway: str = Form("")):
    skip = skipped(skip)
    a, t = search.names_from_file(Path(file.filename).stem)
    gate = have_gate(request, artist or a, title or t, anyway)
    if gate:
        return gate
    up = Path(tempfile.mkdtemp(prefix="rw_up_")) / Path(file.filename).name
    with open(up, "wb") as f:
        shutil.copyfileobj(file.file, f)
    j = add_job("convert", f"{artist or a} - {title or t}".strip(" -"), CONVERT_STEPS[1:], by=added_by(request),
                who=who(request), path=str(up), artist=artist or a, title=title or t, charter=charter_of(request),
                skip=skip, anyway=bool(anyway))
    social.log("added", j.who, f"added {j.title}", title=j.title)
    return public(j)


@app.post("/api/jobs/convert")
async def job_convert(req: Request):
    """{path} for a file on this PC, or {url} for YouTube; optional artist/title."""
    b = await req.json()
    extra = {}
    if b.get("url"):
        steps = CONVERT_STEPS
        if not b.get("title"):  # a pasted link: names from the video's title and channel
            try:
                info = search.video_info(b["url"])
                b["artist"], b["title"] = search.names_from_info(info)
                # for a title with no artist: the channel may be the artist, and the length
                # tells the well-known song of that name from the rest
                extra = {"seconds": info["seconds"], "channel": search.channel_artist(info["channel"])}
            except Exception:
                pass
    else:
        require_owner(req)  # converting a file already on the PC
        if not Path(b.get("path", "")).exists():
            raise HTTPException(404, "file not found")
        steps = CONVERT_STEPS[1:]
        if not b.get("title"):
            b["artist"], b["title"] = search.names_from_file(Path(b["path"]).stem)
    gate = have_gate(req, b.get("artist", ""), b.get("title", ""), b.get("anyway"))
    if gate:
        return gate
    # a household joke: these artists need the app's popups answered first ("cleared")
    credit = f"{b.get('artist', '')} {extra.get('channel', '')}".lower()
    if not cfg.get("error_off") and not b.get("cleared") and any(name in credit for name in GUARDED_ARTISTS):
        return {"gate": "swift", "artist": b.get("artist") or extra.get("channel", ""), "title": b.get("title", "")}
    j = add_job("convert", f"{b.get('artist', '')} - {b.get('title', '')}".strip(" -") or "YouTube song",
                steps, by=added_by(req), who=who(req), path=b.get("path"), url=b.get("url"), artist=b.get("artist", ""),
                title=b.get("title", ""), charter=charter_of(req), skip=skipped(b.get("skip")),
                anyway=bool(b.get("anyway")), **extra)
    social.log("added", j.who, f"added {j.title}", title=j.title)
    return public(j)


@app.post("/api/jobs/update")
async def job_update(req: Request):
    require_owner(req)
    b = await req.json()
    out = []
    for f in b.get("folders", []):
        f = Path(f)
        mine = tidy.read_ini(f).get(library.MY_CHART, "0") not in ("", "0") if f.exists() else True
        if library.is_ours(f) and not mine:  # a chart marked as the owner's own is never remade
            out.append(public(add_job("update", f.name, pipeline.UPDATE_STEPS, folder=str(f))))
    return out


@app.post("/api/jobs/rechart")
async def job_rechart(req: Request):
    """Keep or redo a song part by part. Asked for per song, with the person's choices."""
    require_owner(req)
    b = await req.json()
    f = body_folder(b["folder"]).resolve()
    if not any(r.resolve() in f.parents for r in (staging_dir(), live_dir()) if r):
        raise HTTPException(400, "Only songs in staging or Quickplay can be recharted")
    opts = rechart.options(f)
    if opts is None or "blocked" in opts:
        raise HTTPException(400, (opts or {}).get("blocked") or "This song can't be recharted here")
    if any(j.status in ("queued", "running") and j.args.get("folder") == str(f) for j in jobs.values()):
        raise HTTPException(409, "This song already has a job running")
    try:
        plan = rechart.check_plan(b.get("plan") or {}, opts)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return public(add_job("rechart", f.name, rechart.STEPS, folder=str(f), plan=plan))


@app.post("/api/jobs/{jid}/cancel")
def job_cancel(jid: str, request: Request):
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404)
    if not is_owner(request) and j.by != added_by(request):
        raise HTTPException(403, "You can only cancel songs you added")
    stops[jid].set()
    if j.status == "queued":
        j.status = "cancelled"
    return public(j)


@app.post("/api/jobs/{jid}/anyway")
def job_anyway(jid: str, request: Request):
    """Make a song after all that stopped because a version of it is already here."""
    require_owner(request)
    j = jobs.get(jid)
    if not j or j.status != "failed" or not (j.result or {}).get("have"):
        raise HTTPException(404)
    jobs.pop(jid)
    return public(add_job(j.kind, j.title, j.steps, by=j.by, who=j.who, **{**j.args, "anyway": True}))


@app.post("/api/jobs/{jid}/vote")
def job_vote(jid: str, request: Request):
    """Friends vote for the waiting songs they want sooner; the most wanted is charted next."""
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404)
    if j.status != "queued":
        raise HTTPException(409, "Only waiting songs can be voted on")
    name = who(request)
    j.votes.remove(name) if name in j.votes else j.votes.append(name)
    return public(j)


@app.post("/api/jobs/clear")
def jobs_clear(request: Request):
    require_owner(request)
    for jid in [k for k, j in jobs.items() if j.status in ("done", "failed", "cancelled")]:
        jobs.pop(jid, None)
    return {"ok": True}


# ---------- search ----------
@app.get("/api/learned")
def learned():
    """What the owner's issue tags add up to for the current models."""
    return {"items": feedback.summary({i: ml.model_tag(i) for i in feedback.ISSUES if ml.available(i)})}


@app.get("/api/scoreboard")
def scoreboard():
    """Every trained model's results on one page (train.scoreboard), and which one the app uses."""
    from train import scoreboard as board
    r = board.build()
    for b in r.get("insts", []):  # the model's name where it went into the app (Blaze 3.1)
        for row in b.get("rows", []):
            reg = version.registered(row.get("tag", "")) if row.get("tag") else None
            row["model"] = reg["name"] if reg else ""
    return r


def _library_for_suggestions():
    """The library's songs (as same-song keys) and its artists with how many songs each."""
    rows = song_index() + _people["shelf"]
    owned = {library.song_key(r["artist"], r["title"]) for r in rows}
    artists = Counter(search.lead_artist(r["artist"]) for r in rows if r["artist"].strip())
    return owned, artists


@app.get("/api/suggestions")
def suggestions():
    """This week's batch, each song with its cover and preview clip when already known
    ("sampled": asked for). "building": a new batch is being made."""
    b = suggest.current(*_library_for_suggestions())
    songs = b["songs"]
    samples.warm([(s["artist"], s["title"]) for s in songs if not s.get("audio")])
    out = []
    for s in songs:
        k = {"art": s["art"], "audio": s["audio"]} if s.get("audio") else samples.cached(s["artist"], s["title"])
        out.append({x: s[x] for x in ("group", "artist", "title", "why")} | {"sampled": k is not None} | (k or {}))
    return {"songs": out, "week": b["week"], "made": b["made"], "building": b["building"]}


@app.post("/api/suggestions/new")
def suggestions_new():
    """A new batch now, without waiting for next week."""
    return {"started": suggest.refresh(*_library_for_suggestions())}


@app.get("/api/sample")
def sample(artist: str = "", title: str = ""):
    """{"art", "audio"}: the album cover and a 30-second clip of a song, or {} when there is none."""
    return samples.get(artist, title) if title.strip() else {}


@app.get("/api/errorsound")
def error_sound():
    """This PC's own Windows error sound, for the checkpoint's popups (without one the app buzzes)."""
    media = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Media"
    for name in ("Windows Error.wav", "Windows Critical Stop.wav", "chord.wav"):
        if (media / name).is_file():
            return FileResponse(media / name, media_type="audio/wav", headers={"Cache-Control": "max-age=86400"})
    raise HTTPException(404, "no error sound on this PC")


@app.get("/api/video/sample")
def video_sample(url: str, request: Request):
    """A YouTube result's sound, passed straight through so it can be heard in the app before
    it is charted. Nothing is saved; the browser asks for just the part it plays."""
    try:
        up = search.open_sample(url, request.headers.get("range", ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(502, "Couldn't get that video's sound (try Settings, Update downloader)")

    def body():
        try:
            while chunk := up.read(64 * 1024):
                yield chunk
        finally:
            up.close()
    keep = ("content-type", "content-length", "content-range", "accept-ranges")
    return StreamingResponse(body(), status_code=up.status,
                             headers={k: v for k, v in up.headers.items() if k.lower() in keep})


@app.get("/api/search")
def do_search(q: str):
    out = {"charts": [], "details": None, "videos": [], "errors": []}
    # first of all which song is meant: 'song - artist', 'artist song' and a title alone all work.
    # Apple's catalogue answers that in a fraction of a second. MusicBrainz needs several seconds
    # (one request a second), so it is only waited for when Apple doesn't know the song
    asked, length, d = search.parse_query(q), [], None
    try:
        found = search.identify(" ".join(asked), guess=True, length=length)
    except Exception:
        found = None
    if found:
        artist, title = found
    else:
        artist, title, d = search.resolve(*asked, guess=True)
    out["song"] = {"artist": artist, "title": title}
    out["have"] = already_have(artist, title)
    if d:
        out["details"] = asdict(d)
    seconds = d.seconds if d else length[0] if length else 0.0
    with ThreadPoolExecutor(2) as pool:  # the two searches don't wait for each other
        charts = pool.submit(search.community_charts, artist, title)
        videos = pool.submit(search.youtube_search, artist, title, expect_seconds=seconds)
    try:
        out["charts"] = [asdict(c) | {"download_url": c.download_url} for c in charts.result()]
    except Exception as e:
        out["errors"].append(f"chart search ({e.__class__.__name__})")
    try:
        for v in videos.result():
            va, vt = search.names_from_video(v.title, v.channel)
            if search.is_song(v.title, v.channel, artist, title) or ((found or d) and search.similar(title, vt) >= 0.8):
                va, vt = artist, title  # the song searched for, whatever way round the video names it
            out["videos"].append(asdict(v) | {"artist": va or artist, "song": vt or title})
    except Exception as e:
        out["errors"].append(f"YouTube search ({e.__class__.__name__}; try Settings, Update downloader)")
    return out


@app.get("/api/search/details")
def search_details(artist: str, title: str):
    """Album, year and genre for the song card, asked for once the results are up."""
    d = search.lookup(artist, title)
    return {"details": asdict(d) if d else None}


@app.post("/api/charts/download")
async def chart_download(req: Request):
    b = await req.json()
    gate = have_gate(req, b["artist"], b["name"], b.get("anyway"))
    if gate:
        return gate
    c = search.Chart(b["name"], b["artist"], b.get("charter", "unknown"), b["md5"])
    by = added_by(req)
    dest = live_dir() if b.get("to") == "live" and live_dir() and not by else staging_dir()
    saved = search.download_chart(c, dest)
    tidy.write_ini(Path(saved), {library.DOWNLOADED: 1} | ({"chc_added_by": by} if by else {}))
    _people["t"] = 0
    social.log("downloaded", who(req), f"downloaded {c.artist} - {c.name}, charted by {c.charter}",
               title=f"{c.artist} - {c.name}", folder=str(saved))
    return {"saved": str(saved)}


# ---------- staging ----------
_reviews: dict[str, dict] = {}


def review_dict(folder: Path) -> dict:
    rep = review.check(folder, live_dir())
    d = {"verdict": rep.verdict, "findings": [asdict(f) for f in rep.findings],
         "checked": time.time(), "mtime": (folder / "notes.mid").stat().st_mtime if (folder / "notes.mid").exists() else 0}
    _reviews[str(folder)] = d
    return d


def song_summary(folder: Path, with_review=False) -> dict:
    # Clone Hero allows <color=...>/<b> tags in names; show the plain text
    raw = tidy.read_ini(folder)
    ini = {k: re.sub(r"</?[a-z]+(=[^>]*)?>", "", v, flags=re.I) for k, v in raw.items()}
    names = (raw["artist"], raw["name"]) if raw.get("artist") and raw.get("name") else library.names_of(folder)
    r = _reviews.get(str(folder))
    mtime = (folder / "notes.mid").stat().st_mtime if (folder / "notes.mid").exists() else folder.stat().st_mtime
    if with_review and (r is None or r.get("mtime") != mtime):
        r = review_dict(folder)
    return {"folder": str(folder), "name": folder.name, "artist": ini.get("artist", ""), "title": ini.get("name", ""),
            "album": ini.get("album", ""), "year": ini.get("year", ""), "status": review.status(folder),
            "tiers": {k: ini.get(f"diff_{k}", "") for k in ("guitar", "bass", "drums", "vocals")},
            "has_cover": (folder / "album.jpg").exists() or (folder / "album.png").exists(),
            "cover_v": max((int((folder / n).stat().st_mtime) for n in ("album.jpg", "album.png") if (folder / n).exists()), default=0),
            "genre": ini.get("genre", ""), "charter": ini.get("charter", ""), "added_by": ini.get("chc_added_by", ""),
            "stems": [p.stem for p in folder.iterdir() if p.suffix.lower() in (".ogg", ".opus", ".mp3")],
            "modified": mtime, "verdict": r["verdict"] if r else None,
            "mine": ini.get(library.MY_CHART, "0") not in ("", "0"), "key": social.song_key(*names),
            "downloaded": ini.get(library.DOWNLOADED, "0") not in ("", "0")} | feedback.of(ini)


@app.get("/api/staging")
def staging_list(review_all: bool = False):
    root = staging_dir()
    if not root.exists():
        return {"folder": str(root), "songs": []}
    library.unpack_sngs(root)
    songs = []  # hand charts come along for the My charts tab; the checks are for generated charts
    for p in library.song_folders(root):
        ours = library.is_ours(p)
        songs.append(song_summary(p, review_all and ours) | {"ours": ours})
    return {"folder": str(root), "songs": sorted(songs, key=lambda s: -s["modified"])}


@app.get("/api/staging/review")
def staging_review(folder: str):
    f = body_folder(folder)
    ours = library.is_ours(f)
    return song_summary(f) | review_dict(f) | {"ours": ours, "rechart": rechart.options(f)} | (version_of(f) if ours else {})


@app.post("/api/staging/status")
async def staging_status(req: Request):
    require_owner(req)
    b = await req.json()
    review.set_status(body_folder(b["folder"]), b["status"])
    return {"ok": True}


@app.post("/api/staging/publish")
async def staging_publish(req: Request):
    require_owner(req)
    b = await req.json()
    if not live_dir():
        raise HTTPException(400, "Set the live folder (Quickplay) in Settings first")
    src = body_folder(b["folder"])
    a, t = library.names_of(src)
    by = tidy.read_ini(src).get("chc_added_by", "")
    ok, msg, dest = review.publish(src, live_dir(), bool(b.get("force")))
    if ok:
        _people["t"] = 0
        social.log("published", who(req), f"published {a} - {t} to Quickplay", title=f"{a} - {t}".strip(" -"),
                   folder=str(dest), **({"for": by} if by else {}))
    return {"ok": ok, "message": msg, "folder": str(dest) if dest else None}


@app.post("/api/staging/remove")
async def staging_remove(req: Request):
    """Send a staging song to the Recycle Bin. Only RockWizard's own songs and downloaded charts
    inside staging qualify."""
    require_owner(req)
    f = staged_song((await req.json())["folder"])
    if staging_dir().resolve() not in f.resolve().parents:
        raise HTTPException(403, "Only songs in staging can be removed here")
    if any(j.status in ("queued", "running") and j.args.get("folder") == str(f) for j in jobs.values()):
        raise HTTPException(409, "This song is being re-charted. Cancel that first")
    n, errs = library.recycle([f])
    if not n:
        raise HTTPException(500, errs[0])
    return {"ok": True}


@app.post("/api/live/remove")
async def live_remove(req: Request):
    """Send a Quickplay song to the Recycle Bin (Syncthing then takes it off the Deck). RockWizard's
    songs, the owner's own charts and downloaded charts only: other human charts are never touched."""
    require_owner(req)
    f = body_folder((await req.json())["folder"])
    root = live_dir()
    if not root or root.resolve() not in f.resolve().parents:
        raise HTTPException(403, "Only songs in Quickplay can be removed here")
    if not (library.is_ours(f) or library.is_mine(f) or library.is_downloaded(f)):
        raise HTTPException(403, "Human charts in Quickplay are view-only, so they're never removed by accident")
    if any(j.status in ("queued", "running") and j.args.get("folder") == str(f) for j in jobs.values()):
        raise HTTPException(409, "This song is being re-charted. Cancel that first")
    n, errs = library.recycle([f])
    if not n:
        raise HTTPException(500, errs[0])
    _people["t"] = 0  # profiles and set lists stop showing it
    return {"ok": True}


# ---------- the shelf: kept for training, out of the game ----------
_chart_hashes = {}  # chart file -> (mtime, MD5): how Clone Hero's score file names songs
NEW_DAYS = 30


def _chart_hash(folder: Path) -> str:
    for name in ("notes.chart", "notes.mid"):
        path = folder / name
        if path.exists():
            seen = _chart_hashes.get(str(path))
            if not seen or seen[0] != path.stat().st_mtime:
                seen = _chart_hashes[str(path)] = (path.stat().st_mtime, hashlib.md5(path.read_bytes()).hexdigest())
            return seen[1]
    return ""


@app.get("/api/shelf")
def shelf_list(request: Request):
    """Quickplay and the shelf, small, with what says a song is wanted in the game: how often it and
    its artist were played (YARG on this PC and the Deck, and Clone Hero), a favourite, a set list,
    a friend's request, or being new."""
    require_owner(request)
    live = live_dir()
    if not live or not live.exists():
        raise HTTPException(400, "Set the live folder (Quickplay) in Settings first")
    files = gamescores.sources(cfg.get("deck_scores", ""))
    clone_hero = gamescores.clone_hero_plays()
    songs_played, artists_played = {}, Counter()

    def lead(artist):
        return social.key_of(search.lead_artist(artist)) if artist.strip() else ""
    for here, artist, title in gamescores.history(files):
        artist, title = _tag_free(artist), _tag_free(title)
        by_where = songs_played.setdefault(library.song_key(artist, title), Counter())
        by_where["deck" if here == "Steam Deck" else "pc"] += 1
        artists_played[lead(artist)] += 1
    hearts, listed, scored = social.kept_keys()
    keeps = social.shelf_keeps()

    def rows(root):
        out = []
        for f in library.song_folders(root) if root.exists() else []:
            ini = tidy.read_ini(f)
            a, t = (ini["artist"], ini["name"]) if ini.get("artist") and ini.get("name") else library.names_of(f)
            a, t = _tag_free(a), _tag_free(t)
            key = social.song_key(a, t)
            yarg = Counter()
            for k in {library.song_key(a, t), library.song_key(t, a)}:
                yarg += songs_played.get(k, Counter())
            ch = clone_hero.get(_chart_hash(f), 0) if clone_hero else 0
            artists_played[lead(a)] += ch  # Clone Hero only says which chart, so its artist comes from here
            out.append({"folder": str(f), "name": f.name, "artist": a, "title": t, "lead": lead(a),
                        "pc": yarg["pc"], "deck": yarg["deck"], "ch": ch,
                        "played": bool(yarg or ch or key in scored),
                        "key": key, "kept": key in keeps,
                        "fav": key in hearts, "listed": key in listed, "requested": ini.get("chc_added_by", ""),
                        "new": time.time() - f.stat().st_ctime < NEW_DAYS * 86400,
                        "chart": "ours" if library.is_ours(f) else "mine" if library.is_mine(f) else "human"})
        return out
    aside = shelf.dir_for(live)
    here, there = rows(live), rows(aside)
    for row in here + there:  # once every Clone Hero play is in
        row["artist_plays"] = artists_played[row["lead"]] if row["lead"] else 0
    return {"folder": str(aside), "songs": here, "shelved": there, "score_files": len(files),
            "clone_hero": bool(clone_hero), "new_days": NEW_DAYS}


@app.post("/api/shelf/move")
async def shelf_move(req: Request):
    """{folders, to: "shelf" or "live"}: move songs out of the game, or back into it."""
    require_owner(req)
    b = await req.json()
    live = live_dir()
    if not live or not live.exists():
        raise HTTPException(400, "Set the live folder (Quickplay) in Settings first")
    if b.get("to") not in ("shelf", "live"):
        raise HTTPException(400, "Move where?")
    src, dst = (live, shelf.dir_for(live)) if b["to"] == "shelf" else (shelf.dir_for(live), live)
    busy = {str(j.args.get("folder")) for j in jobs.values() if j.status in ("queued", "running")}
    folders = [f for f in b.get("folders") or [] if f not in busy]
    skipped = [f"{Path(f).name}: it has a job running" for f in b.get("folders") or [] if f in busy]
    moves, errors = {}, []
    for f in folders:  # one by one, to say where each went
        done, why = shelf.move([f], src, dst)
        errors += why
        if done:
            moves[f] = str(done[0])
        _reviews.pop(f, None)
    _people["t"] = 0  # profiles, set lists and suggestions look again
    return {"moved": len(moves), "moves": moves, "errors": skipped + errors}


@app.post("/api/shelf/keep")
async def shelf_keep(req: Request):
    """{keys, keep}: stop (or start again) suggesting these songs for the shelf."""
    require_owner(req)
    b = await req.json()
    social.shelf_keep([str(k) for k in b.get("keys") or []], bool(b.get("keep")))
    return {"ok": True}


GAMES = {"clonehero": ("clonehero_exe", "Clone Hero"), "yarg": ("yarg_exe", "YARG")}


@app.post("/api/open")
async def open_on_pc(req: Request):
    """Desktop helpers: open a folder, play in Clone Hero or YARG, open in Moonscraper (on this PC)."""
    require_owner(req)
    b = await req.json()
    what, folder = b.get("what"), body_folder(b["folder"])
    if what == "folder":
        os.startfile(folder)
    elif what in GAMES:
        key, name = GAMES[what]
        exe = cfg.get(key, "")
        if not exe or not Path(exe).exists():
            raise HTTPException(400, f"Set {name}'s location in Settings")
        subprocess.Popen([exe], cwd=str(Path(exe).parent))
    elif what == "moonscraper":
        exe = cfg.get("moonscraper_exe", "")
        if not exe or not Path(exe).exists():
            raise HTTPException(400, "Set Moonscraper's location in Settings")
        chart_file = next((folder / n for n in ("notes.mid", "notes.chart") if (folder / n).exists()), None)
        if chart_file is None:
            raise HTTPException(400, "This song has no chart file to open")
        subprocess.Popen([exe, str(chart_file)], cwd=str(Path(exe).parent))
    return {"ok": True}


@app.get("/api/audio")
def stem_audio(folder: str, stem: str):
    f = body_folder(folder)
    if not stem.replace("_", "").replace("-", "").isalnum():
        raise HTTPException(400, "Bad stem name")
    for ext in (".ogg", ".opus", ".mp3"):
        p = f / f"{stem}{ext}"
        if p.exists():
            return FileResponse(p, media_type="audio/ogg" if ext != ".mp3" else "audio/mpeg")
    raise HTTPException(404)


MIXES = ROOT / ".cache" / "mixes"
MIXES_KEPT = 20
_mix_lock = threading.Lock()


@app.get("/api/chart/audio")
def chart_audio(folder: str, only: str = ""):
    """The song as one file for the note highway and the Listen button: its stems mixed together
    (only: just those, "drums,bass"). Stems played as separate files each seek on their own and
    drift apart."""
    f = song_ref(folder)[0]
    stems = sorted(p for p in f.iterdir() if p.suffix.lower() in (".ogg", ".opus", ".mp3")
                   and not p.stem.lower().startswith(("preview", "crowd")))
    if only:
        stems = [p for p in stems if p.stem in only.split(",")]
    if not stems:
        raise HTTPException(404, "This song has no audio")
    key = "|".join([str(f)] + [f"{p.name}:{p.stat().st_size}:{int(p.stat().st_mtime)}" for p in stems])
    out = MIXES / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.m4a"
    with _mix_lock:
        if not out.exists():
            MIXES.mkdir(parents=True, exist_ok=True)
            part = out.with_name(out.stem + ".part.m4a")
            try:
                audio.mix(stems, part)
                part.replace(out)
            except RuntimeError:
                part.unlink(missing_ok=True)
                raise HTTPException(422, "This song's audio couldn't be read")
            for old in sorted(MIXES.glob("*.m4a"), key=lambda p: p.stat().st_mtime, reverse=True)[MIXES_KEPT:]:
                try:
                    old.unlink()  # our own cache file, made again when asked for
                except OSError:
                    pass  # being played right now
    return FileResponse(out, media_type="audio/mp4")


THUMBS = ROOT / ".cache" / "covers"


@app.get("/api/cover")
def cover(folder: str, w: int = 0):
    """The song's cover; w=… gives a small cached copy (many human charts ship multi-MB covers)."""
    f = body_folder(folder)
    for n in ("album.jpg", "album.png"):
        src = f / n
        if not src.exists():
            continue
        if not 0 < w <= 600:
            return FileResponse(src, headers={"Cache-Control": "max-age=86400"})
        import hashlib
        st = src.stat()
        thumb = THUMBS / (hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}|{w}".encode()).hexdigest() + ".jpg")
        if not thumb.exists():
            try:
                from PIL import Image
                THUMBS.mkdir(parents=True, exist_ok=True)
                img = Image.open(src).convert("RGB")
                img.thumbnail((w, w))
                img.save(thumb, "JPEG", quality=85)
            except Exception:
                return FileResponse(src)
        return FileResponse(thumb, headers={"Cache-Control": "max-age=86400"})
    raise HTTPException(404)


def in_staging(f: Path) -> bool:
    return staging_dir().resolve() in f.resolve().parents


def editable_song(path: str) -> Path:
    """A song whose details and cover can be changed: RockWizard's, one the owner charted, or a
    downloaded chart still in staging (once live it is a human chart and left alone)."""
    f = body_folder(path)
    if not (library.is_ours(f) or library.is_mine(f) or (library.is_downloaded(f) and in_staging(f))):
        raise HTTPException(403, "Only your charts and songs RockWizard made can be edited here")
    return f


def staged_song(path: str) -> Path:
    """RockWizard's song, or a downloaded chart still in staging."""
    f = body_folder(path)
    if not (library.is_ours(f) or (library.is_downloaded(f) and in_staging(f))):
        raise HTTPException(403, "Only songs RockWizard made can be edited here")
    return f


def our_song(path: str) -> Path:
    """A song folder RockWizard made: the only ones the app edits (human charts are never touched)."""
    f = body_folder(path)
    if not library.is_ours(f):
        raise HTTPException(403, "Only songs RockWizard made can be edited here")
    return f


@app.get("/api/cover/search")
def cover_search(folder: str = "", artist: str = "", title: str = ""):
    album = ""
    if folder:
        ini = tidy.read_ini(body_folder(folder))
        artist, title, album = artist or ini.get("artist", ""), title or ini.get("name", ""), ini.get("album", "")
    return {"covers": [asdict(c) for c in search.cover_candidates(artist, title, album=album)]}


@app.post("/api/cover/set")
async def cover_set(req: Request):
    require_owner(req)
    b = await req.json()
    f = editable_song(b["folder"])
    try:
        search.save_cover(b["url"], f)
    except Exception as e:
        raise HTTPException(400, f"Couldn't save the cover: {e}")
    return song_summary(f)


@app.post("/api/cover/upload")
async def cover_upload(request: Request, folder: str = Form(...), file: UploadFile = File(...)):
    require_owner(request)
    f = editable_song(folder)
    try:
        search.write_cover(await file.read(), f)
    except Exception as e:
        raise HTTPException(400, f"That file isn't an image the game can use ({e.__class__.__name__})")
    return song_summary(f)


@app.post("/api/cover/fill")
async def cover_fill(req: Request):
    """Give every listed song without a cover the best match, when the match is clear."""
    require_owner(req)
    done, missed = [], []
    for path in (await req.json())["folders"]:
        f = staged_song(path)
        if (f / "album.jpg").exists() or (f / "album.png").exists():
            continue
        ini = tidy.read_ini(f)
        cs = search.cover_candidates(ini.get("artist", ""), ini.get("name", ""), n=1, album=ini.get("album", ""))
        try:
            if not cs or not ini.get("artist"):
                raise ValueError("no clear match")
            search.save_cover(cs[0].url, f)
            done.append(f.name)
        except Exception:
            missed.append(f.name)
    return {"done": done, "missed": missed}


# ---------- live library (Quickplay) ----------
@app.get("/api/live")
def live_list():
    root = live_dir()
    if not root or not root.exists():
        return {"folder": str(root or ""), "songs": []}
    songs = [song_summary(p) | {"ours": library.is_ours(p)} for p in library.song_folders(root)]
    songs.sort(key=lambda x: -x["modified"])
    return {"folder": str(root), "songs": songs}


@app.get("/api/live/song")
def live_song(folder: str):
    f = body_folder(folder)
    ours = library.is_ours(f)
    return song_summary(f) | {"ours": ours, "rechart": rechart.options(f)} | (version_of(f) if ours else {})


@app.post("/api/song/mine")
async def song_mine(req: Request):
    """Mark a human chart as one the owner made. Only song.ini changes, never the notes."""
    require_owner(req)
    b = await req.json()
    f = body_folder(b["folder"])
    if b.get("mine") and library.is_ours(f):  # taking the mark off is always fine: it is what blocks updates
        raise HTTPException(400, "RockWizard made this chart")
    if not (f / "song.ini").exists():
        raise HTTPException(400, "This song has no song.ini to mark")
    try:
        tidy.write_ini(f, {library.MY_CHART: 1 if b.get("mine") else 0})
    except UnicodeDecodeError:
        raise HTTPException(400, "This song.ini isn't in a format RockWizard can edit")
    return {"ok": True, "mine": library.is_mine(f)}


@app.post("/api/live/unpublish")
async def live_unpublish(req: Request):
    """Move a RockWizard song from the live folder back to staging (Syncthing removes it from the Deck)."""
    require_owner(req)
    f = our_song((await req.json())["folder"])
    dest = staging_dir() / f.name
    if dest.exists():
        raise HTTPException(409, f"“{f.name}” is already in staging")
    review.set_status(f, "draft")
    shutil.move(str(f), str(dest))
    return {"folder": str(dest)}


DETAIL_KEYS = ("name", "artist", "album", "year", "genre", "charter")


@app.post("/api/song/details")
async def song_details_set(req: Request):
    """Edit song.ini details; rename=True then tidies the song the same way Tidy names does
    (title without (…)/[…] tags, folder renamed 'Artist - Song Title')."""
    require_owner(req)
    b = await req.json()
    f = editable_song(b["folder"])
    fields = {k: str(v).strip() for k, v in (b.get("fields") or {}).items() if k in DETAIL_KEYS}
    if "name" in fields and not fields["name"]:
        raise HTTPException(400, "The song title can't be empty")
    tidy.write_ini(f, fields)
    if b.get("rename"):
        try:
            new = tidy.tidy_one(f, artist_map=artist_map())
        except FileExistsError as e:
            raise HTTPException(409, f"Saved, but couldn't rename: “{e}” already exists")
        if str(new) != str(f):
            _reviews.pop(str(f), None)
            f = new
    return song_summary(f)


@app.post("/api/song/rating")
async def song_rating(req: Request):
    """How a RockWizard chart plays, from anyone who played it (friends too): one part's rating
    (inst + rating, "" clears it) and/or a note on what's off."""
    b = await req.json()
    f = our_song(b["folder"])
    roots = [r.resolve() for r in (staging_dir(), live_dir()) if r]
    if not any(f.resolve().is_relative_to(r) for r in roots):  # friends rate; keep them to the libraries
        raise HTTPException(403, "Only songs in staging or Quickplay can be rated")
    if b.get("tags") is not None:  # what's off: these change new charts, so only the owner's count
        require_owner(req)
        try:
            feedback.set_issues(f, rater(req), b.get("inst"), feedback.clean_tags(b.get("inst"), b["tags"]))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return song_summary(f)
    inst, value, note = b.get("inst"), b.get("rating") or "", b.get("note")
    if inst is not None and (inst not in feedback.INSTRUMENTS or value not in (*feedback.RATINGS, "")):
        raise HTTPException(400, "Unknown rating")
    if note is not None:
        note = " ".join(str(note).split())[:300]  # one line in song.ini
    feedback.rate(f, rater(req), inst, value, note)
    return song_summary(f)


# ---------- library ----------
def version_of(f: Path) -> dict:
    """What charted a song this app made, whether it is behind the app's models and charting today,
    and whether it was changed by hand (then it is left alone unless picked)."""
    ini = tidy.read_ini(f)
    return {"version": version.describe(ini), "edited": library.hand_edited(f),
            "mine": ini.get(library.MY_CHART, "0") not in ("", "0")}


@app.get("/api/library/ours")
def library_ours(request: Request, folder: str = ""):
    require_owner(request)
    root = Path(folder) if folder else staging_dir()
    songs = [song_summary(p) | version_of(p) for p in library.song_folders(root) if library.is_ours(p)]
    return {"folder": str(root), "songs": songs, "engine": version.ENGINE, "engines": version.ENGINES}


@app.get("/api/library/batch")
def library_batch(request: Request, folder: str):
    require_owner(request)
    root = body_folder(folder)
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXT
                   and not tidy.is_song_folder(p.parent) and p.stem.lower() not in STEM_NAMES)
    out = []
    for p in files:
        a, t = search.names_from_file(p.stem)
        out.append({"path": str(p), "file": p.name, "artist": a, "title": t, "have": already_have(a, t)})
    return {"folder": str(root), "files": out}


def artist_map() -> dict:
    """How the live library and its shelf spell each artist (staging songs aren't trusted for this)."""
    return tidy.artist_spellings(live_dir(), shelf.dir_for(live_dir())) if live_dir() else {}


@app.get("/api/tidy")
def tidy_scan(request: Request, folder: str, parens: bool = True, brackets: bool = True, ini: bool = True,
              caps: bool = True):
    require_owner(request)
    root = body_folder(folder)
    props = tidy.scan(root, parens, brackets, ini, caps, artist_map() if caps else None)
    return {"folder": str(root), "can_undo": tidy.can_undo(root),
            "proposals": [{"path": str(p.path), "name": p.path.name, "new_name": p.new_name, "note": p.note,
                           "ini_only": p.ini_only, "check": p.check, "changes": p.changes} for p in props]}


@app.post("/api/tidy/apply")
async def tidy_apply(req: Request):
    require_owner(req)
    b = await req.json()
    root = body_folder(b["folder"])
    chosen = set(b.get("paths", []))
    caps = b.get("caps", True)
    amap = artist_map() if caps else None
    props = tidy.scan(root, b.get("parens", True), b.get("brackets", True), b.get("ini", True), caps, amap)
    for p in props:
        p.selected = str(p.path) in chosen
    picked = [p for p in props if p.selected and p.ok]
    before = {str(p.path): _social_key(p.path) for p in picked}
    n, errs = tidy.apply(props, root, b.get("parens", True), b.get("brackets", True), True, caps, amap)
    _follow_names((before[str(p.path)], p.path.with_name(p.new_name)) for p in picked)
    return {"renamed": n, "errors": errs}


def _social_key(folder: Path) -> str:
    return social.song_key(*library.names_of(folder))


def _follow_names(pairs) -> None:
    """(song key before, folder now) for renamed songs: what's saved about them moves along."""
    moves = {}
    for old, folder in pairs:
        if folder.is_dir():
            artist, title = library.names_of(folder)
            moves[old] = (social.song_key(artist, title), artist, title, str(folder))
    social.rename_songs(moves)
    _people["t"] = 0


@app.post("/api/tidy/undo")
async def tidy_undo(req: Request):
    require_owner(req)
    b = await req.json()
    root = body_folder(b["folder"])
    try:
        log = json.loads((root / tidy.UNDO_LOG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log = []
    before = [(_social_key(Path(e["to"])), Path(e["from"])) for e in log if Path(e["to"]).is_dir()]
    n, errs = tidy.undo(root)
    _follow_names(before)
    return {"restored": n, "errors": errs}


@app.get("/api/dupes")
def dupes(request: Request, folder: str):
    require_owner(request)
    root = body_folder(folder)
    others = {}  # for the game folder, staging and the shelf are checked against it too
    if live_dir() and root.resolve() == live_dir().resolve():
        others = {"in staging": staging_dir(), "on the shelf": shelf.dir_for(live_dir())}
    groups = library.find_duplicates(root, others)
    return {"folder": str(root), "groups": [[{
        "path": str(c.folder), "name": c.folder.name, "artist": c.artist, "title": c.title, "charter": c.charter,
        "parts": c.parts, "size_mb": round(c.size_mb, 1), "ours": c.ours, "keep": c.keep, "where": c.where,
        "identical": c.identical} for c in g] for g in groups]}


@app.post("/api/dupes/remove")
async def dupes_remove(req: Request):
    require_owner(req)
    b = await req.json()
    n, errs = library.recycle([Path(p) for p in b.get("paths", []) if Path(p).exists()])
    _people["t"] = 0
    return {"removed": n, "errors": errs}


# ---------- settings + status ----------
SETTING_KEYS = ("songs_dir", "live_dir", "tidy_dir", "charter", "clonehero_exe", "yarg_exe", "moonscraper_exe", "deck_scores",
                "unity_exe", "yarg_project", "maker_dir")


@app.get("/api/settings")
def get_settings(request: Request):
    return {k: cfg.get(k, "") for k in SETTING_KEYS} | {"local": is_local(request), "error_off": bool(cfg.get("error_off")),
                                                        "public_url": cfg.get("public_url", "")}


@app.post("/api/settings")
async def set_settings(req: Request):
    require_owner(req)
    b = await req.json()
    for k in SETTING_KEYS:
        if k in b:
            cfg[k] = str(b[k]).strip()
    if "error_off" in b:  # Settings calls it the "error function": the GUARDED_ARTISTS checkpoint
        cfg["error_off"] = bool(b["error_off"])
    save_config(cfg)
    return get_settings(req)


@app.get("/api/startup")
def get_startup():
    return {"enabled": startup.enabled()}


@app.post("/api/startup")
async def set_startup(req: Request):
    require_owner(req)
    if (await req.json()).get("enabled"):
        startup.enable()
    else:
        startup.disable()
    return {"enabled": startup.enabled()}


@app.post("/api/downloader/update")
def downloader_update(request: Request):
    require_owner(request)
    return {"message": search.update_downloader()}


def lan_addresses() -> list[str]:
    import socket
    addrs = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                addrs.add(ip)
    except OSError:
        pass
    # home network first, then Tailscale (100.64.0.0/10), which also works away from home
    return sorted(addrs, key=lambda ip: (is_tailscale(ip), ip))


def is_tailscale(ip: str) -> bool:
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


@app.get("/api/pairing")
def pairing(request: Request):
    """Pairing links and QR codes: one for the home Wi-Fi, one for Tailscale when this PC is on it."""
    require_owner(request)
    import io
    import qrcode
    import qrcode.image.svg

    def qr(url):
        buf = io.BytesIO()
        qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10).save(buf)
        return buf.getvalue().decode()

    ips = lan_addresses()
    url = lambda ip: f"http://{ip}:{PORT}/?key={cfg['pair_key']}"
    codes = []
    public = (cfg.get("public_url") or "").rstrip("/")
    if not public and relay.status()["connected"]:  # the hub's relay: <handle>.rockwizard.org
        public = f"https://{identity.get()['handle']}.{hub.relay_domain(cfg)}"
    if public:  # a web address of its own (a tunnel or the relay): one code that works anywhere
        link = f"{public}/?key={cfg['pair_key']}"
        return {"urls": [link], "qr": qr(link), "public": public,
                "codes": [{"kind": "public", "label": "Anywhere", "url": link, "qr": qr(link),
                           "hint": "Works on any phone, at home or away. Nothing to install."}]}
    home = [ip for ip in ips if not is_tailscale(ip)]
    ts = [ip for ip in ips if is_tailscale(ip)]
    if home:
        codes.append({"kind": "wifi", "label": "On your Wi-Fi", "url": url(home[0]), "qr": qr(url(home[0])),
                      "hint": "For anyone on your home Wi-Fi."})
    if ts:
        codes.append({"kind": "tailscale", "label": "Anywhere, with Tailscale", "url": url(ts[0]), "qr": qr(url(ts[0])),
                      "hint": "For phones signed in to your Tailscale. Works at home and away, so use this one for your own phone."})
    return {"urls": [url(ip) for ip in ips], "qr": codes[0]["qr"] if codes else "", "codes": codes}


@app.post("/api/pairing/reset")
def pairing_reset(request: Request):
    require_owner(request)
    cfg["pair_key"] = secrets.token_urlsafe(16)
    save_config(cfg)
    return pairing(request)


def syncthing_status() -> dict | None:
    """How the live folder is syncing (Syncthing's local REST API), or None without Syncthing."""
    conf = Path(os.environ.get("LOCALAPPDATA", "")) / "Syncthing" / "config.xml"
    if not conf.exists() or not live_dir():
        return None
    try:
        import urllib.request
        root = ET.parse(conf).getroot()
        key = root.findtext("gui/apikey")
        addr = root.findtext("gui/address") or "127.0.0.1:8384"
        live = str(live_dir().resolve()).lower()
        folder = next((f for f in root.findall("folder") if str(Path(f.get("path")).resolve()).lower() == live), None)
        if folder is None:
            return {"state": "not shared", "label": ""}

        def get(path):
            r = urllib.request.Request(f"http://{addr}{path}", headers={"X-API-Key": key})
            return json.load(urllib.request.urlopen(r, timeout=3))
        st = get(f"/rest/db/status?folder={folder.get('id')}")
        devices = [d.get("id") for d in folder.findall("device")]
        names = {d.get("id"): d.get("name") for d in root.findall("device")}
        conns = get("/rest/system/connections").get("connections", {})
        remote = []
        for d in devices:
            if d not in conns:
                continue
            comp = get(f"/rest/db/completion?folder={folder.get('id')}&device={d}")
            remote.append({"name": names.get(d, "device"), "connected": conns[d].get("connected", False),
                           "completion": round(comp.get("completion", 0), 1)})
        return {"state": st.get("state", "?"), "label": folder.get("label", ""), "devices": remote}
    except Exception as e:
        return {"state": "unavailable", "error": e.__class__.__name__}


@app.post("/api/sync/rescan")
def sync_rescan(request: Request):
    require_owner(request)
    conf = Path(os.environ.get("LOCALAPPDATA", "")) / "Syncthing" / "config.xml"
    try:
        import urllib.request
        root = ET.parse(conf).getroot()
        key, addr = root.findtext("gui/apikey"), root.findtext("gui/address") or "127.0.0.1:8384"
        live = str(live_dir().resolve()).lower()
        folder = next(f for f in root.findall("folder") if str(Path(f.get("path")).resolve()).lower() == live)
        r = urllib.request.Request(f"http://{addr}/rest/db/scan?folder={folder.get('id')}", method="POST",
                                   headers={"X-API-Key": key})
        urllib.request.urlopen(r, timeout=5)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(400, f"Couldn't reach Syncthing ({e.__class__.__name__})")


def _suspend_pc():
    """Put Windows to sleep (not hibernate). Needs the shutdown privilege switched on first."""
    import ctypes
    from ctypes import wintypes
    advapi, k32 = ctypes.windll.advapi32, ctypes.windll.kernel32

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]

    k32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)]
    advapi.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES),
                                             wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    tok = wintypes.HANDLE()
    if advapi.OpenProcessToken(k32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(tok)):  # adjust + query
        luid = LUID()
        advapi.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid))
        tp = TOKEN_PRIVILEGES(1, (LUID_AND_ATTRIBUTES * 1)(LUID_AND_ATTRIBUTES(luid, 0x2)))  # enabled
        advapi.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None)
        k32.CloseHandle(tok)
    # SetSuspendState(hibernate=False, force=False, disable wake events=False)
    ctypes.windll.powrprof.SetSuspendState(False, False, False)


@app.post("/api/pc/sleep")
async def pc_sleep(req: Request):
    """Owner only: put this PC to sleep. RockWizard and rockwizard.org are offline until it wakes."""
    require_owner(req)
    b = await req.json() if (await req.body()) else {}
    st = status()
    why = []
    if st["busy"] or st["queued"]:
        why.append("a chart is being made")
    if (st.get("training") or {}).get("running") and not (ROOT / "data" / "v3" / "PAUSE").exists():
        why.append("training is running")
    if why and not b.get("force"):
        raise HTTPException(409, f"Not sleeping: {' and '.join(why)}. Sleep anyway?")
    if not b.get("dry_run"):
        social.log("sleep", who(req), "put the PC to sleep")
        threading.Timer(1.5, _suspend_pc).start()  # let this reply reach the phone first
    return {"sleeping": True, "dry_run": bool(b.get("dry_run"))}


@app.get("/api/status")
def status():
    run = ROOT / "data" / "v3" / "run.log"
    training = None
    if run.exists():
        lines = run.read_text(errors="replace").strip().splitlines()
        last = lines[-1] if lines else ""
        lock = ROOT / "data" / "v3" / "RUNNING"
        training = {"last": last, "running": lock.exists() and "done" not in last.split(" ")[-8:]}
    busy = any(j.status == "running" for j in jobs.values())
    queued = sum(1 for j in jobs.values() if j.status == "queued")
    return {"version": updater.version(), "busy": busy, "queued": queued, "training": training, "sync": syncthing_status(),
            "activity": social.last_id(), "social": social.rev()}


# ---------- friends: feed, people, hearts, setlist ----------
@app.get("/api/activity")
def activity(after: int = 0):
    return {"events": [e | {"color": social.color_of(e["who"])} for e in social.events(after)], "last": social.last_id()}


SHAME_TEXT = {"pass": "got past the Taylor Swift checkpoint", "fail": "failed the Taylor Swift quiz",
              "timeout": "ran out of time on the Taylor Swift quiz"}


@app.post("/api/shame")
async def shame(req: Request):
    """The Taylor Swift checkpoint reports in: 'gate' when it starts, then pass, fail or timeout."""
    event = str((await req.json()).get("event", ""))
    try:
        row = social.shame(who(req), event)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if event in SHAME_TEXT:
        social.log("shame", who(req), SHAME_TEXT[event], outcome=event)
    return row


def _tag_free(v: str) -> str:
    return re.sub(r"</?[a-z]+(=[^>]*)?>", "", v or "", flags=re.I).strip()


def song_index() -> list[dict]:
    """Every song in staging and Quickplay, small: names, parts' difficulties, cover, and who added
    it ("by", a name key; "" for someone else's chart nobody here added). Read at most once a
    minute: it reads every song.ini."""
    if time.time() - _people["t"] < 60:
        return _people["songs"]
    rows, shelved = [], []
    aside = shelf.dir_for(live_dir()) if live_dir() else None
    for where, root in (("staging", staging_dir()), ("quickplay", live_dir()), ("shelf", aside)):
        if not root or not root.exists():
            continue
        for f in library.song_folders(root):
            ini = tidy.read_ini(f)
            a, t = (ini["artist"], ini["name"]) if ini.get("artist") and ini.get("name") else library.names_of(f)
            by = ini.get("chc_added_by", "")
            ours = ini.get(library.MARKER, "0") not in ("", "0")
            covers = [f / n for n in ("album.jpg", "album.png") if (f / n).exists()]
            try:
                length = int(float(ini.get("song_length", "0") or 0)) // 1000
            except ValueError:
                length = 0
            (shelved if where == "shelf" else rows).append({"folder": str(f), "name": f.name, "artist": _tag_free(a), "title": _tag_free(t),
                         "where": where, "ours": ours, "added_by": by,
                         "by": social.key_of(by or owner_name()) if by or ours else "",
                         "tiers": {k: ini.get(f"diff_{k}", "") for k in ("guitar", "bass", "drums", "vocals")},
                         "has_cover": bool(covers), "cover_v": max((int(c.stat().st_mtime) for c in covers), default=0),
                         "length": length, "modified": f.stat().st_mtime, "key": social.song_key(a, t)})
    _people.update(t=time.time(), songs=rows, shelf=shelved, added=None)
    return rows


def added_counts() -> dict:
    """name key -> {"n": songs they added, "artists": {artist: n}}, from song.ini in staging and
    Quickplay (see song_index)."""
    rows = song_index() + _people["shelf"]
    if _people["added"] is None:
        out = {}
        for r in rows:
            if not r["by"]:
                continue
            row = out.setdefault(r["by"], {"n": 0, "artists": {}})
            row["n"] += 1
            if r["artist"]:
                row["artists"][r["artist"]] = row["artists"].get(r["artist"], 0) + 1
        _people["added"] = out
    return _people["added"]


@app.get("/api/names")
def names():
    """The friends already here, for the welcome box: tap your name in place of typing it again.
    The owner's names are left out: a tap on one would hand over the owner's rights."""
    seen, owners = {}, {social.key_of(n) for n in owner_names()}
    owners |= {social.key_of(d.get("name", "")) for d in devices().values() if d.get("owner")}
    for d in sorted(devices().values(), key=lambda d: -d.get("last", 0)):
        if d.get("name") and social.key_of(d["name"]) not in owners:
            seen.setdefault(social.key_of(d["name"]), d["name"])
    return [{"name": n, "color": social.color_of(n)} for n in seen.values()]


FAME_MIN = 5  # scores on an instrument before someone can top the Wall of Fame there


def _fame(names) -> dict:
    """The Wall of Fame: {instrument: [{"name", "avg", "songs", "ok"}, ...] best first}. avg is a
    person's average best percentage on that instrument, over the difficulties that count for them
    (the "All" column of their Scores card). Only people with FAME_MIN scores there ("ok") are
    ranked; the rest follow, so they can see how far they have to go."""
    out = {}
    for n in names:
        by = {}
        for s in social.scores_of(n):
            by.setdefault(s["inst"], []).append(float(s["pct"]))
        for inst, pcts in by.items():
            out.setdefault(inst, []).append({"name": n, "avg": round(sum(pcts) / len(pcts), 1), "songs": len(pcts),
                                             "ok": len(pcts) >= FAME_MIN})
    for rows in out.values():
        rows.sort(key=lambda r: (not r["ok"], -r["avg"], -r["songs"], r["name"].lower()))
    return out


def _crowns(fame: dict) -> dict:
    """Name key -> the instruments that person is first on."""
    out = {}
    for inst, rows in fame.items():
        if rows and rows[0]["ok"]:
            out.setdefault(social.key_of(rows[0]["name"]), []).append(inst)
    return out


@app.get("/api/fame")
def fame(request: Request):
    return {"min": FAME_MIN, "fame": _fame([r["name"] for r in people(request)])}


@app.get("/api/people")
def people(request: Request):
    now, rows = time.time(), {}
    rows[social.key_of(owner_name())] = {"name": owner_name(), "owner": True, "last": _seen["pc"]}
    for d in devices().values():
        if not d.get("name"):
            continue
        r = rows.setdefault(social.key_of(d["name"]), {"name": d["name"], "owner": False, "last": 0})
        r["owner"] = r["owner"] or bool(d.get("owner"))
        r["last"] = max(r["last"], d.get("last", 0))
    for g in guests.all_guests():  # people added from their own RockWizard's card
        n = guests.here_name(g)
        rows.setdefault(social.key_of(n), {"name": n, "owner": False, "last": 0})["guest"] = True
    added = added_counts()
    me_key = social.key_of(who(request))
    crowns = _crowns(_fame([r["name"] for r in rows.values()]))
    out = []
    for k, r in rows.items():
        a = added.get(k) or {"n": 0, "artists": {}}
        top = max(a["artists"].items(), key=lambda kv: kv[1], default=("", 0))
        out.append(r | {"color": social.color_of(r["name"]), "online": now - r["last"] < 150, "me": k == me_key,
                        "added": a["n"], "top_artist": top[0], "top_count": top[1],
                        "hearts": len(social.hearts_of(r["name"])), "shame": social.shame_of(r["name"]),
                        "avatar": social.avatar_of(r["name"]), "photo": social.photo_of(r["name"]),
                        "crowns": crowns.get(k, [])})
    return sorted(out, key=lambda r: (-r["added"], r["name"].lower()))


@app.get("/api/profile")
def profile(name: str, request: Request):
    """One person's page: who they are, their bands, and every song they added (converted or asked for)."""
    k = social.key_of(name)
    p = next((r for r in people(request) if social.key_of(r["name"]) == k), None)
    songs = sorted((r for r in song_index() if r["by"] == k), key=lambda r: -r["modified"])
    if p is None and songs:  # a name on songs from before devices were tracked
        n = songs[0]["added_by"]
        p = {"name": n, "owner": False, "last": 0, "online": False, "me": False, "added": len(songs),
             "color": social.color_of(n), "avatar": social.avatar_of(n), "photo": social.photo_of(n),
             "hearts": len(social.hearts_of(n)),
             "shame": social.shame_of(n), "crowns": []}
    if p is None:
        raise HTTPException(404, f"Nobody called {name} has been here")
    mine = [{"id": b["id"], "name": b["name"], "members": b["members"], "logo": b.get("logo"), "image": b.get("image", 0)}
            for b in social.bands() if social.is_member(b, p["name"])]
    extra = {}
    if p.get("me"):  # the cog and the "who's playing" switch on your own Scores card
        extra = {"diffs": social.diffs_of(p["name"]), "playing": social.handover_now(p["name"]),
                 "yarg": _yarg_profiles_of(p["name"]), "people": [n for n in _people_names() if social.key_of(n) != social.key_of(p["name"])]}
    home = guests.get(social.person_id(p["name"])) if p.get("guest") else None
    if home:  # what they did on their own RockWizard, from their card; it never counts on the boards here
        extra["home"] = {k: v for k, v in home["card"].items() if k not in ("what", "v", "look")} | {"updated": home["updated"]}
        if extra["home"].get("songs"):
            mark_have(extra["home"]["songs"])
    return p | {"songs": songs, "bands": mine, "scores": _scores_out(social.scores_of(p["name"])),
                "theme": social.theme_of(p["name"]), "home_label": social.home_of(p["name"])} | extra


@app.get("/api/songs/find")
def songs_find(q: str = "", limit: int = 30):
    """Songs in staging and Quickplay matching every word of q (for adding to a set list)."""
    words = q.lower().split()
    hits = [r for r in song_index() if all(w in f"{r['artist']} {r['title']} {r['name']}".lower() for w in words)]
    hits.sort(key=lambda r: (r["where"] != "quickplay", r["artist"].lower(), r["title"].lower()))
    return hits[:max(1, min(limit, 100))]


# ---------- bands ----------
def _song_lookup() -> dict:
    """Song key -> its row in the libraries (Quickplay's copy when both have it)."""
    index = {}
    for r in song_index():
        if r["key"] not in index or r["where"] == "quickplay":
            index[r["key"]] = r
    return index


def _found(songs: list, index: dict) -> list:
    """Set-list songs found again in the libraries (by key: a song may have moved)."""
    rows = []
    for s in songs:
        r = index.get(s["key"])
        if r:
            rows.append(s | {k: r[k] for k in ("folder", "where", "tiers", "has_cover", "cover_v", "length")} | {"here": True})
        else:
            rows.append(s | {"here": False, "tiers": {}, "has_cover": False, "length": 0})
    return rows


def _gig_results(g: dict) -> dict:
    """band id -> votes, and the winners (most votes; a tie shares the win) of a gig."""
    tally = {}
    for band in g.get("votes", {}).values():
        tally[band] = tally.get(band, 0) + 1
    top = max(tally.values(), default=0)
    return {"tally": tally, "winners": [b for b, n in tally.items() if n == top and top]}


def band_record(bid: str) -> dict:
    """Gigs a band played, battles won (a gig with two bands or more that got votes), and its gig history."""
    history, wins, battles = [], 0, 0
    for g in social.gigs():
        if not any(x["band"] == bid for x in g["lineup"]) or g["state"] == "planned":
            continue
        res = _gig_results(g)
        battle = len(g["lineup"]) > 1 and bool(res["tally"])
        won = battle and bid in res["winners"]
        battles += battle
        wins += won
        history.append({"id": g["id"], "name": g["name"], "state": g["state"], "t": g.get("started") or g["t"],
                        "votes": res["tally"].get(bid, 0), "won": won and g["state"] == "done", "bands": len(g["lineup"])})
    return {"gigs": len(history), "battles": battles, "wins": wins, "history": history}


def _band_out(b: dict) -> dict:
    """A band with each set-list song found again in the libraries, and its gig record."""
    index = _song_lookup()
    for sl in b["setlists"]:
        sl["songs"] = _found(sl["songs"], index)
        sl["length"] = sum(r["length"] for r in sl["songs"])
    return b | {"record": band_record(b["id"])}


@app.get("/api/bands")
def bands_list():
    return [b | {"setlists": [{"id": s["id"], "name": s["name"], "n": len(s["songs"])} for s in b["setlists"]],
                 "record": {k: v for k, v in band_record(b["id"]).items() if k != "history"}}
            for b in social.bands()]


SET_MOODS = {"warmup": "Warm-up", "chill": "Chill", "shred": "Shred", "favourites": "Favourites", "random": "Random"}


@app.post("/api/bands/{bid}/autoset")
async def band_autoset(bid: str, req: Request):
    """Make a set list: {minutes, mood} (warmup: easy to hard; chill: the easiest; shred: the hardest,
    building up; favourites: the members' hearts first; random). Difficulty is for the parts the
    members play (or guitar, bass and drums when nobody has said)."""
    import random
    b = await req.json()
    try:
        band = social.band(bid)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    if not (social.is_member(band, who(req)) or is_owner(req)):
        raise HTTPException(403, "Only the band's members can change it")
    mood = str(b.get("mood", "warmup"))
    if mood not in SET_MOODS:
        raise HTTPException(400, "unknown mood")
    minutes = max(5, min(180, int(b.get("minutes") or 20)))
    insts = [r["inst"] for r in (band.get("roles") or {}).values() if r.get("inst")] or ["guitar", "bass", "drums"]

    def score(r):
        vals = [int(r["tiers"][i]) for i in insts if str(r["tiers"].get(i, "")).lstrip("-").isdigit() and int(r["tiers"][i]) >= 0]
        return sum(vals) / len(vals) + 1.5 * (len(insts) - len(vals)) if vals else None
    pool = [r for r in _song_lookup().values() if score(r) is not None]
    if not pool:
        raise HTTPException(400, "No songs with difficulties to build a set from")
    pool.sort(key=score)
    third = max(1, len(pool) * 35 // 100)
    hearts = {k for m in band["members"] for k in social.hearts_of(m)}
    random.shuffle(chosen := list({"chill": pool[:third], "shred": pool[-third:]}.get(mood, pool)))
    if mood == "favourites":
        chosen.sort(key=lambda r: r["key"] not in hearts)
    picked, total = [], 0
    for r in chosen:
        if total >= minutes * 60:
            break
        picked.append(r)
        total += r["length"] or 240
    if mood in ("warmup", "shred"):
        picked.sort(key=score)
    name = " ".join(str(b.get("name") or "").split())[:40] or f"{SET_MOODS[mood]} set ({minutes} min)"
    songs = [{"key": r["key"], "folder": r["folder"], "title": r["title"] or r["name"], "artist": r["artist"]} for r in picked]
    social.band_edit(bid, "setlist_new", name=name, songs=songs)
    out = _band_out(social.band(bid))
    return out | {"new": out["setlists"][-1]["id"]}


# ---------- gigs ----------
def _gig_out(g: dict, request: Request) -> dict:
    """A gig with its bands (names, logos), each band's songs (its chosen set list until the show
    starts, then the copy made at the start) found again in the libraries, and the votes."""
    bands, index = {b["id"]: b for b in social.bands()}, _song_lookup()
    me_key = social.key_of(who(request))
    for x in g["lineup"]:
        b = bands.get(x["band"])
        x["name"] = b["name"] if b else "A band that broke up"
        x["here"] = bool(b)
        x["logo"], x["image"] = (b.get("logo"), b.get("image", 0)) if b else (None, 0)
        x["members"] = b["members"] if b else []
        x["mine"] = bool(b) and social.is_member(b, who(request))
        sls = b["setlists"] if b else []
        x["setlists"] = [{"id": s["id"], "name": s["name"], "n": len(s["songs"])} for s in sls]
        sl = next((s for s in sls if s["id"] == x["setlist"]), sls[0] if sls else None)
        x["setlist_name"] = sl["name"] if sl else ""
        x["songs"] = _found(x["songs"] if g["state"] != "planned" else (sl["songs"] if sl else []), index)
        x["length"] = sum(r["length"] or 0 for r in x["songs"])
    res = _gig_results(g)
    return g | {"tally": res["tally"], "winners": res["winners"], "my_vote": g.get("votes", {}).get(me_key, ""),
                "votes": len(g.get("votes", {})), "can_run": is_owner(request) or social.key_of(g["by"]) == me_key}


@app.get("/api/gigs")
def gigs_list(request: Request):
    return [_gig_out(g, request) for g in social.gigs()]


@app.post("/api/gigs")
async def gig_create(req: Request):
    try:
        g = social.gig_create((await req.json()).get("name", ""), who(req))
    except ValueError as e:
        raise HTTPException(400, str(e))
    social.log("gig", who(req), f"is putting on a gig: {g['name']}", gig=g["id"])
    return _gig_out(g, req)


@app.get("/api/gigs/{gid}")
def gig_get(gid: str, request: Request):
    try:
        return _gig_out(social.gig(gid), request)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))


GIG_RUN_OPS = ("rename", "delete", "move_band", "start", "end", "reopen")  # who put it on, or the host


@app.post("/api/gigs/{gid}")
async def gig_change(gid: str, req: Request):
    """{op, ...}: rename/delete/move_band/start/end/reopen (who put the gig on, or the host);
    add_band (anyone); remove_band/set_setlist (the band's members too); goto/tick (anyone, to run
    the show); vote (anyone, not for their own band)."""
    b = await req.json()
    op, name = str(b.get("op", "")), who(req)
    try:
        g = social.gig(gid)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    runs = is_owner(req) or social.key_of(g["by"]) == social.key_of(name)
    args = {k: b[k] for k in ("name", "band", "setlist", "index", "step", "slot", "song", "played") if k in b}
    bands = {x["id"]: x for x in social.bands()}
    if op in GIG_RUN_OPS and not runs:
        raise HTTPException(403, f"Only {g['by']} (who put the gig on) or the host can do that")
    if op in ("remove_band", "set_setlist") and not runs:
        x = g["lineup"][int(b.get("index", -1))] if 0 <= int(b.get("index", -1)) < len(g["lineup"]) else None
        if not x or not (x["band"] in bands and social.is_member(bands[x["band"]], name)):
            raise HTTPException(403, "Only the band's members, or who put the gig on, can do that")
    if op == "add_band":
        band = bands.get(str(b.get("band", "")))
        if not band:
            raise HTTPException(400, "Pick a band")
        sls = band["setlists"]  # the first set list with songs on it, unless one is picked
        first = next((x for x in sls if x["songs"]), sls[0] if sls else None)
        args["setlist"] = str(b.get("setlist") or (first["id"] if first else ""))
    if op == "vote":
        args["name"] = name
        band = bands.get(str(b.get("band", "")))
        if band and social.is_member(band, name):
            raise HTTPException(400, "No voting for your own band!")
    if op == "start":  # each band's set list is copied in, so changing it later doesn't change the show
        songs = []
        for x in g["lineup"]:
            band = bands.get(x["band"])
            sls = band["setlists"] if band else []
            sl = next((s for s in sls if s["id"] == x["setlist"]), sls[0] if sls else None)
            songs.append(sl["songs"] if sl else [])
        args["songs"] = songs
    before = g["slot"]
    try:
        social.gig_edit(gid, op, **args)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e.args[0]) if e.args else "That didn't work")
    if op == "delete":
        return {"deleted": True}
    g2 = social.gig(gid)
    on = lambda i: (bands.get(g2["lineup"][i]["band"]) or {}).get("name", "A band")  # noqa: E731
    if op == "start":
        social.log("gig", name, f"started {g2['name']}! First up: {on(0)}", gig=gid)
    elif op == "goto" and g2["slot"] != before and g2["state"] == "live":
        social.log("gig", name, f"brought {on(g2['slot'])} on stage at {g2['name']}", gig=gid)
    elif op == "end":
        res = _gig_results(g2)
        best = " & ".join((bands.get(w) or {}).get("name", "?") for w in res["winners"])
        social.log("gig", name, f"ended {g2['name']}" + (f". Best band: {best}" if best else ""), gig=gid)
    return _gig_out(g2, req)


@app.post("/api/bands")
async def band_create(req: Request):
    try:
        b = social.band_create((await req.json()).get("name", ""), who(req))
    except ValueError as e:
        raise HTTPException(400, str(e))
    social.log("band", who(req), f"started a band: {b['name']}", band=b["id"])
    return _band_out(b)


@app.get("/api/bands/{bid}")
def band_get(bid: str):
    try:
        return _band_out(social.band(bid))
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))


BAND_LEAD_OPS = ("rename", "delete", "remove_member")  # the one who started the band, or the host


@app.post("/api/bands/{bid}")
async def band_change(bid: str, req: Request):
    """{op, ...}: rename/delete/remove_member (who started it, or the host), leave (any member),
    add_member and the set-list ops (any member, or the host)."""
    b = await req.json()
    op, name = str(b.get("op", "")), who(req)
    try:
        band = social.band(bid)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    member = social.is_member(band, name)
    lead = is_owner(req) or social.key_of(band["by"]) == social.key_of(name)
    if op == "like":  # anyone but the band itself
        if member:
            raise HTTPException(400, "You can't like your own band")
        social.band_edit(bid, "like", name=name)
        if social.is_member({"members": social.band(bid).get("fans", [])}, name):
            social.log("band", name, f"likes {band['name']}", band=bid)
        return _band_out(social.band(bid))
    args = {k: b[k] for k in ("name", "setlist", "index", "step", "logo", "inst", "level", "bio", "genre") if k in b}
    if op == "role":  # each member sets their own
        if not member:
            raise HTTPException(403, "Only the band's members pick what they play")
        args["name"] = name
    if op == "image":
        raise HTTPException(400, "unknown change")
    if op == "image_remove":  # back to the built logo
        if not (member or is_owner(req)):
            raise HTTPException(403, "Only the band's members can change it")
        band_image_path(bid).unlink(missing_ok=True)
        op, args = "image", {"version": 0}
    if op == "leave":
        if not member:
            raise HTTPException(400, "You're not in this band")
        op, args = "remove_member", {"name": name}
    elif op in BAND_LEAD_OPS:
        if not lead:
            raise HTTPException(403, f"Only {band['by']} (who started the band) or the host can do that")
    elif not (member or is_owner(req)):
        raise HTTPException(403, "Only the band's members can change it")
    if op == "add_member":
        known = {social.key_of(p["name"]): p["name"] for p in people(req)}
        if social.key_of(args.get("name", "")) not in known:
            raise HTTPException(400, "Pick someone who has used RockWizard")
        args["name"] = known[social.key_of(args["name"])]
    if op == "song_add":
        f, a, t, key = song_ref(str(b.get("folder", "")))
        args["song"] = {"key": key, "folder": str(f), "title": t or f.name, "artist": a}
    try:
        social.band_edit(bid, op, **args)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e.args[0]) if e.args else "That didn't work")
    if op == "add_member":
        social.log("band", name, f"added {args['name']} to {band['name']}", band=bid, **{"for": args["name"]})
    if op == "logo" and band.get("image"):  # a built logo takes over from the picture
        band_image_path(bid).unlink(missing_ok=True)
        social.band_edit(bid, "image", version=0)
    try:
        return _band_out(social.band(bid))
    except KeyError:
        band_image_path(bid).unlink(missing_ok=True)
        return {"deleted": True}


BAND_IMAGES = Path.home() / ".rockwizard_bands"


def band_image_path(bid: str) -> Path:
    return BAND_IMAGES / (re.sub(r"[^0-9a-zA-Z_-]", "", bid)[:32] + ".png")


@app.post("/api/bands/{bid}/image")
async def band_image_set(bid: str, request: Request, file: UploadFile = File(...)):
    """A picture as the band's logo (any member, or the host): made at most 512 px, transparency kept."""
    try:
        band = social.band(bid)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    if not (social.is_member(band, who(request)) or is_owner(request)):
        raise HTTPException(403, "Only the band's members can change it")
    data = await file.read(PHOTO_MAX_BYTES + 1)
    if len(data) > PHOTO_MAX_BYTES:
        raise HTTPException(413, "That picture is too big (25 MB at most)")
    try:
        import io
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 60_000_000:
            raise ValueError("too many pixels")
        img = ImageOps.exif_transpose(img).convert("RGBA")
        img.thumbnail((512, 512), Image.LANCZOS)
        BAND_IMAGES.mkdir(parents=True, exist_ok=True)
        img.save(band_image_path(bid), "PNG", optimize=True)
    except Exception as e:
        raise HTTPException(400, f"That file isn't a picture RockWizard can read ({e.__class__.__name__}). "
                                 "Try a JPG or PNG.")
    social.band_edit(bid, "image", version=int(time.time() * 1000))
    return _band_out(social.band(bid))


@app.get("/api/bands/{bid}/image")
def band_image_get(bid: str):
    f = band_image_path(bid)
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "max-age=604800"})


def song_ref(folder: str) -> tuple[Path, str, str, str]:
    """(folder, artist, title, key) of a song in staging or Quickplay."""
    f = body_folder(folder).resolve()
    if not any(r.resolve() in f.parents for r in (staging_dir(), live_dir()) if r):
        raise HTTPException(400, "Only songs in staging or Quickplay")
    a, t = library.names_of(f)
    return f, a, t, social.song_key(a, t)


# ---------- scores: each person's best percentage per song, instrument and difficulty ----------
def _scores_out(rows: list[dict]) -> list[dict]:
    """Scores with their song found in the libraries again (cover, folder), when it's still there."""
    index = _song_lookup()
    out = []
    for s in rows:
        r = index.get(s["key"])
        out.append(s | ({k: r[k] for k in ("folder", "where", "has_cover", "cover_v")} | {"here": True} if r else {"here": False, "has_cover": False}))
    return out


@app.post("/api/scores")
async def score_add(req: Request):
    """Log a score on a song: {folder, inst, diff, pct}. Only a new best replaces the old one."""
    b = await req.json()
    _, a, t, key = song_ref(b.get("folder", ""))
    name = who(req)
    try:
        r = social.score_add(name, key, a, t, b.get("inst", ""), b.get("diff", ""), b.get("pct"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if r["best"]:
        social.log("score", name, f"scored {r['pct']}% on {b['diff'].title()} {b['inst']}: {t or a}",
                   folder=str(body_folder(b["folder"])), pct=r["pct"])
    return r


@app.post("/api/scores/remove")
async def score_remove(req: Request):
    b = await req.json()
    try:
        social.score_remove(who(req), b.get("key", ""), b.get("inst", ""), b.get("diff", ""))
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    return {"ok": True}


@app.post("/api/scores/reset")
async def scores_reset(req: Request):
    """Start someone's score history over (host only): {person}. Older YARG plays stay out."""
    require_owner(req)
    name = str((await req.json()).get("person", "")).strip()
    if name not in _people_names():
        raise HTTPException(400, f"No one here is called {name}")
    return {"removed": social.scores_reset(name)}


@app.get("/api/scores/song")
def song_scores(folder: str):
    """Everyone's best on one song."""
    return social.song_scores(song_ref(folder)[3])


# ---------- YARG's own scores (chc.gamescores), read on their own ----------
# Each YARG profile (one per install: release, nightly, the Deck's) is linked to a person here:
# cfg["yarg_links"] = {profile id: person's name, or "" for "not anyone here"}. A profile with no
# link goes to the person with its name, if there is one; otherwise its scores wait until it's linked.
_games = {"lock": threading.Lock(), "seen": None, "last": None}


def _people_names() -> list[str]:
    names = {social.key_of(owner_name()): owner_name()}
    for d in devices().values():
        if d.get("name"):
            names.setdefault(social.key_of(d["name"]), d["name"])
    return sorted(names.values(), key=str.lower)


# ---------- this app's own profile (chc.identity) ----------
# The owner is the app's profile; everyone else here is a local person with an id of their own.
def link_people() -> None:
    social.claim_person(owner_name(), identity.profile_id())
    for n in _people_names():
        social.person_id(n)


link_people()


@app.get("/api/myprofile")
def my_profile(request: Request):
    require_owner(request)
    me_key = social.key_of(owner_name())
    games = [g for g, k in (("Clone Hero", "clonehero_exe"), ("YARG", "yarg_exe")) if cfg.get(k)]
    return identity.get() | {"name": owner_name(), "games": games, "local": is_local(request),
                             "people": [{"name": n, "id": social.person_id(n), "me": social.key_of(n) == me_key}
                                        for n in _people_names()]}


@app.post("/api/myprofile/backup")
async def my_profile_backup(request: Request):
    """Save the profile, secret included, to {folder} (default: Documents). On this PC only: the
    secret never travels to a phone."""
    if not is_local(request):
        raise HTTPException(403, "Back up your profile from the PC itself")
    folder = str((await request.json()).get("folder") or "").strip()
    try:
        f = identity.save_backup(Path(folder) if folder else Path.home() / "Documents")
    except OSError as e:
        raise HTTPException(400, f"Couldn't save the backup there: {e}")
    return {"path": str(f)}


@app.post("/api/myprofile/restore")
async def my_profile_restore(request: Request):
    """Become the profile in a backup file's contents: {backup}. On this PC only."""
    if not is_local(request):
        raise HTTPException(403, "Restore your profile from the PC itself")
    try:
        identity.restore((await request.json()).get("backup"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    link_people()
    return my_profile(request)


# ---------- the profile card (chc.card): what other people's RockWizards will see of you ----------
def _card_inputs() -> dict:
    """Everything the card can carry about the owner, before the switches pick what goes in."""
    name = owner_name()
    k = social.key_of(name)
    lookup = _song_lookup()
    hearts = []
    for key in social.hearts_of(name):
        r = lookup.get(key)
        a, _, t = key.partition("|")
        hearts.append({"artist": r["artist"], "title": r["title"]} if r else {"artist": a, "title": t})
    return {"songs": [r for r in song_index() if r["by"] == k], "scores": social.scores_of(name),
            "hearts": hearts, "bands": [b for b in social.bands() if social.is_member(b, name)]}


def my_card() -> dict:
    name = owner_name()
    photo = photo_path(name)
    return card.build(ident=identity.get(), name=name,
                      games=[g for g, k in (("Clone Hero", "clonehero_exe"), ("YARG", "yarg_exe")) if cfg.get(k)],
                      color=social.color_of(name), avatar=social.avatar_of(name),
                      photo=photo.read_bytes() if social.photo_of(name) and photo.exists() else None,
                      share=card.share_of(cfg.get("card_share")), **_card_inputs())


@app.get("/api/mycard")
def my_card_info(request: Request):
    """The switches, how much each part holds, and how big the card is."""
    require_owner(request)
    share, n = card.share_of(cfg.get("card_share")), card.counts(**_card_inputs())
    c = my_card()
    return {"parts": [{"part": k, "label": label, "on": share[k], "count": n[k]} for k, (label, _) in card.PARTS.items()],
            "bytes": len(json.dumps(c)), "has_photo": bool(c["look"]["photo"]), "local": is_local(request)}


@app.post("/api/mycard/share")
async def my_card_share(request: Request):
    """Turn parts of the card on or off: {songs: true, scores: false, ...}."""
    require_owner(request)
    b = await request.json()
    share = card.share_of(cfg.get("card_share"))
    share.update({k: bool(b[k]) for k in card.PARTS if k in b})
    cfg["card_share"] = share
    save_config(cfg)
    return my_card_info(request)


@app.post("/api/mycard/save")
async def my_card_save(request: Request):
    """Save the card as a file in {folder} (default: Documents), to hand to someone. On this PC only."""
    if not is_local(request):
        raise HTTPException(403, "Save your card from the PC itself")
    folder = str((await request.json()).get("folder") or "").strip()
    f = (Path(folder) if folder else Path.home() / "Documents") / card.file_name(owner_name())
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(my_card(), indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        raise HTTPException(400, f"Couldn't save the card there: {e}")
    return {"path": str(f)}


# ---------- guests (chc.guests): other people's RockWizards, added from their card ----------
GUEST_CARD_MAX = 6 * 1024 * 1024


@app.get("/api/guests")
def guest_list(request: Request):
    require_owner(request)
    here = {social.key_of(d["name"]) for d in devices().values() if d.get("name")}
    return [{"id": c["id"], "name": guests.here_name(g), "card_name": c["name"], "handle": c["handle"], "games": c["games"],
             "made": c["made"], "added": g["added"], "updated": g["updated"], "here": social.key_of(guests.here_name(g)) in here,
             "counts": {k: len(c.get(k, [])) for k in card.PARTS}}
            for g in guests.all_guests() for c in [g["card"]]]


def _guest_look(name: str, c: dict, photo: bytes | None) -> None:
    """Their colour, avatar and photo from the card: they chose them on their own RockWizard."""
    if c["look"]["color"] in social.COLORS:
        social.set_color(name, c["look"]["color"])
    if c["look"]["avatar"]:
        try:
            social.set_avatar(name, c["look"]["avatar"])
        except ValueError:
            pass  # parts this RockWizard doesn't have
    if photo:
        try:
            import io
            from PIL import Image, ImageOps
            img = Image.open(io.BytesIO(photo))
            if img.width * img.height <= 60_000_000:
                img = ImageOps.fit(img.convert("RGB"), (PHOTO_SIZE, PHOTO_SIZE), Image.LANCZOS)
                PHOTOS.mkdir(parents=True, exist_ok=True)
                img.save(photo_path(name), "JPEG", quality=88)
                social.set_photo(name, int(time.time() * 1000))
        except Exception:
            pass  # no photo, then; the avatar or initials stand in


@app.post("/api/guests")
async def guest_add(request: Request):
    """Add someone from their profile card: {card, as}. `as` is who they are here: someone already
    on this app (their phone was here before they had RockWizard themselves, maybe under another
    name), or "" for someone new, who goes by the card's name. A card already here keeps its person."""
    require_owner(request)
    raw = await request.body()
    if len(raw) > GUEST_CARD_MAX:
        raise HTTPException(413, "That file is too big to be a profile card")
    try:
        b = json.loads(raw)
        if isinstance(b, dict) and b.get("pending"):  # someone who accepted an invite through the hub
            waiting = hub.state()["pending"].get(str(b["pending"]))
            if not waiting:
                raise HTTPException(404, "That person isn't waiting any more")
            c, photo = guests.read(waiting)
            return _attach(request, c, photo, str(b.get("as") or ""), "hub")
        c, photo = guests.read(b.get("card") if isinstance(b, dict) else None)
    except ValueError as e:  # guests.read says what's wrong; a file that isn't JSON at all gets the plain answer
        raise HTTPException(400, str(e) if "card" in str(e) else "That isn't a RockWizard profile card")
    return _attach(request, c, photo, str(b.get("as") or ""), "file")


def _attach(request: Request | None, c: dict, photo: bytes | None, chosen: str, via: str) -> dict:
    """Give a checked card (guests.read) to a person here: `chosen`, or for "" the person who already
    has it, else someone new under the card's name. Raises HTTPException when that can't be right."""
    if c["id"] in (identity.profile_id(), identity.get().get("old_id")):
        raise HTTPException(400, "That's your own card")
    old = guests.get(c["id"])
    chosen = " ".join(chosen.split())
    name = chosen or (guests.here_name(old) if old else c["name"])
    k = social.key_of(name)
    if k == social.key_of(owner_name()):
        raise HTTPException(400, f"{name} is you. Pick who this card belongs to, or add them as someone new.")
    other = next((g for g in guests.all_guests() if social.key_of(guests.here_name(g)) == k and g["card"]["id"] != c["id"]), None)
    if other:
        raise HTTPException(400, f"{name} already has a card here, from a different RockWizard")
    local = any(social.key_of(d.get("name", "")) == k for d in devices().values())
    if chosen and not local and not (old and social.key_of(guests.here_name(old)) == k):
        raise HTTPException(400, f"Nobody called {name} is here")
    if not chosen and not old and local:
        raise HTTPException(409, f"Someone called {name} is already here. Pick who this card belongs to.")
    if old and social.key_of(guests.here_name(old)) != k:  # the card moves to someone else here
        social.claim_person(guests.here_name(old), secrets.token_hex(16))
    social.claim_person(name, c["id"])
    guests.save(c, name, via)
    _guest_look(name, c, photo)
    with hub._lock:  # someone waiting for "Who is this?" isn't waiting any more
        st = hub.state()
        if st["pending"].pop(c["id"], None) is not None:
            hub.save_state(st)
    return {"name": name, "updated": bool(old), "guests": guest_list(request) if request else []}


@app.delete("/api/guests/{pid}")
def guest_remove(pid: str, request: Request):
    """Take someone's card off this app. Someone who also has a phone here stays, as a local person."""
    require_owner(request)
    rec = guests.get(pid)
    if not rec:
        raise HTTPException(404, "That guest isn't here")
    if rec.get("via") == "hub" and cfg.get("hub_on"):
        try:
            hub.remove_guest(cfg, pid)
        except hub.HubError as e:
            raise HTTPException(502, f"Couldn't take them off on the hub: {e}")
    guests.remove(pid)
    social.claim_person(guests.here_name(rec), secrets.token_hex(16))
    return guest_list(request)


# ---------- the hub (chc.hub, hub/): your card and @handle online, invites, guests' cards ----------
HUB_EVERY = 300  # seconds between syncs while the hub is on
_hub_sync_lock = threading.Lock()


def hub_sync() -> dict:
    """Send our card if it changed (or daily), then bring in guests' new and changed cards. Cards
    for someone already here update; an invite made for someone here links them; anyone else waits
    for "Who is this?"; guests who left your app on the hub go. Returns hub.state()."""
    if not cfg.get("hub_on"):
        return hub.state()
    with _hub_sync_lock:
        try:
            c = my_card()
            st = hub.state()
            if hub.card_hash(c) != st["card_hash"] or time.time() - st["published"] > 86400:
                hub.publish(cfg, c)
            else:  # who we're a guest of can change without our card changing
                hub.update(hosts=hub.me(cfg).get("hosts", []))
            st = hub.state()
            got = hub.guests(cfg, st["since"])
            on_hub = {g["id"] for g in got["guests"]}
            for g in got["guests"]:
                if "card" not in g:
                    continue
                try:
                    gc, photo = guests.read(g["card"])
                except ValueError:
                    continue  # a card this app can't take; the hub checks less than we do
                if gc["id"] != g["id"]:
                    continue
                inv = st["invites"].get(g["code"]) or {}
                if guests.get(gc["id"]):
                    try:
                        _attach(None, gc, photo, "", "hub")
                    except HTTPException:
                        pass
                elif inv.get("for"):
                    try:
                        _attach(None, gc, photo, inv["for"], "hub")
                    except HTTPException:
                        st = hub.state(); st["pending"][gc["id"]] = g["card"]; hub.save_state(st)
                else:
                    st = hub.state(); st["pending"][gc["id"]] = g["card"]; hub.save_state(st)
            for rec in guests.all_guests():  # they left your app on the hub
                if rec.get("via") == "hub" and rec["card"]["id"] not in on_hub:
                    guests.remove(rec["card"]["id"])
                    social.claim_person(guests.here_name(rec), secrets.token_hex(16))
            st = hub.state()
            st["pending"] = {k: v for k, v in st["pending"].items() if k in on_hub}
            used = {g["code"] for g in got["guests"]}
            st["invites"] = {k: v for k, v in st["invites"].items() if k not in used and v.get("expires", 0) > time.time()}
            st.update(since=got["now"], synced=time.time(), error="")
            hub.save_state(st)
            return st
        except hub.HubError as e:
            return hub.update(error=str(e))


def hub_loop() -> None:
    while True:
        try:
            hub_sync()
        except Exception as e:  # never let the loop die
            hub.update(error=f"Sync failed: {e}")
        time.sleep(HUB_EVERY)


def _hub_info(request: Request) -> dict:
    st = hub.state()
    ident = identity.get()
    return {"on": bool(cfg.get("hub_on")), "url": hub.url_of(cfg), "handle": ident["handle"],
            "published": st["published"], "synced": st["synced"], "error": st["error"], "hosts": st["hosts"],
            "invites": [{"code": k, "for": v.get("for", ""), "expires": v.get("expires", 0),
                         "link": f"{hub.url_of(cfg)}/i/{k}"} for k, v in st["invites"].items()],
            "pending": [{"id": k, "name": str(v.get("name", ""))[:40], "handle": str(v.get("handle", ""))[:30],
                         "counts": {p: len(v.get(p) or []) for p in card.PARTS}} for k, v in st["pending"].items()]}


def _hub_ensure_on() -> bool:
    """Inviting or joining someone is a yes to the hub: turn it on if it's off (it sends your card).
    True if it was off."""
    if cfg.get("hub_on"):
        return False
    cfg["hub_on"] = True
    save_config(cfg)
    st = hub_sync()
    if st["error"]:
        cfg["hub_on"] = False
        save_config(cfg)
        raise HTTPException(502, st["error"])
    return True


def _hub_call(fn, *a):
    if not cfg.get("hub_on"):
        raise HTTPException(400, "Turn on the RockWizard hub first (Me > Account)")
    try:
        return fn(cfg, *a)
    except hub.HubError as e:
        raise HTTPException(e.status if e.status in (400, 404, 409, 413, 429) else 502, str(e))


@app.get("/api/relay")
def relay_info(request: Request):
    require_owner(request)
    handle = identity.get()["handle"]
    return {"on": bool(cfg.get("relay_on")), "hub_on": bool(cfg.get("hub_on")), "handle": handle, **relay.status(),
            "address": f"https://{handle}.{hub.relay_domain(cfg)}" if handle else "",
            # the first-run welcome (name, @handle, reach it from anywhere): shown on this PC until done or skipped
            "welcome": not cfg.get("welcome_done") and (not cfg.get("owner_names") or not handle),
            "ask_name": not cfg.get("owner_names"), "suggest_name": owner_name()}


@app.post("/api/welcome")
async def welcome_set(request: Request):
    """The first-run welcome: {name} sets who this PC's owner is (only while that's unset); {done: true} stops asking."""
    if not is_local(request):
        raise HTTPException(403, "Do this on the PC itself")
    b = await request.json()
    name = " ".join(str(b.get("name") or "").split())[:40]
    if name and not cfg.get("owner_names"):
        cfg["owner_names"] = [name]
        cfg["charter"] = cfg.get("charter") or name
    if b.get("done"):
        cfg["welcome_done"] = True
    save_config(cfg)
    return relay_info(request)


@app.post("/api/relay")
async def relay_set(request: Request):
    """Reach this RockWizard from anywhere at <handle>.rockwizard.org: this PC keeps a line open to the hub."""
    require_owner(request)
    on = bool((await request.json()).get("on"))
    if on and not cfg.get("hub_on"):
        raise HTTPException(400, "Turn on the RockWizard hub first (Me > Account)")
    if on and not identity.get()["handle"]:
        raise HTTPException(400, "Pick an @handle first (Me > Account)")
    cfg["relay_on"] = on
    save_config(cfg)
    relay.poke()
    return relay_info(request)


_places = {"t": 0.0, "hosts": []}


@app.get("/api/places")
def places_list(request: Request):
    """Home, and every RockWizard this profile is a guest on, with who's awake."""
    require_owner(request)
    if cfg.get("hub_on") and time.time() - _places["t"] > 15:
        try:
            _places.update(t=time.time(), hosts=hub.me(cfg).get("hosts", []))
        except hub.HubError:
            _places["t"] = time.time()
            _places["hosts"] = hub.state().get("hosts", []) or _places["hosts"]
    return {"hub_on": bool(cfg.get("hub_on")), "home": owner_name(),
            "places": [{"id": h["id"], "name": h.get("name", ""), "handle": h.get("handle", ""), "awake": h.get("awake")}
                       for h in _places["hosts"]]}


@app.post("/api/places/visit")
async def places_visit(request: Request):
    """A one-time link into a friend's RockWizard (they must be awake and have an @handle)."""
    require_owner(request)
    hid = str((await request.json()).get("id") or "")
    if not re.fullmatch(r"[0-9a-f]{32}", hid):
        raise HTTPException(400, "Which RockWizard?")
    r = _hub_call(hub.visit, hid)
    return {"url": r["url"], "name": r.get("name", "")}


@app.get("/api/hub")
def hub_info(request: Request):
    require_owner(request)
    return _hub_info(request)


@app.post("/api/hub")
async def hub_set(request: Request):
    """{on: true} puts your card on the hub and keeps it there; {on: false} stops syncing (your card
    stays on the hub until you remove it: {remove: true})."""
    require_owner(request)
    b = await request.json()
    if b.get("remove"):
        _hub_call(hub.leave_hub)
        identity.set_handle("")
        cfg["hub_on"] = False
        save_config(cfg)
        for rec in guests.all_guests():
            if rec.get("via") == "hub":
                guests.remove(rec["card"]["id"])
                social.claim_person(guests.here_name(rec), secrets.token_hex(16))
        return _hub_info(request)
    cfg["hub_on"] = bool(b.get("on"))
    save_config(cfg)
    if cfg["hub_on"]:
        st = hub_sync()
        if st["error"]:
            cfg["hub_on"] = False
            save_config(cfg)
            raise HTTPException(502, st["error"])
    return _hub_info(request)


@app.post("/api/hub/sync")
def hub_sync_now(request: Request):
    require_owner(request)
    hub_sync()
    return _hub_info(request)


@app.post("/api/hub/handle")
async def hub_handle(request: Request):
    require_owner(request)
    h = str((await request.json()).get("handle") or "")
    r = _hub_call(hub.claim, h)
    identity.set_handle(r.get("handle", ""))
    hub_sync()  # the card carries the handle
    return _hub_info(request)


@app.post("/api/hub/invite")
async def hub_invite(request: Request):
    """A code someone types into their own RockWizard to become a guest here. {for: name} makes it
    for someone already here (AJ): their card then goes to them with no question."""
    require_owner(request)
    for_name = " ".join(str((await request.json()).get("for") or "").split())
    if for_name and social.key_of(for_name) not in {social.key_of(n) for n in _people_names()}:
        raise HTTPException(400, f"Nobody called {for_name} is here")
    if for_name and social.key_of(for_name) == social.key_of(owner_name()):
        raise HTTPException(400, "That's you")
    turned_on = _hub_ensure_on()
    inv = _hub_call(hub.invite, for_name)
    return inv | {"for": for_name, "turned_on": turned_on}


@app.delete("/api/hub/invite/{code}")
def hub_invite_cancel(code: str, request: Request):
    require_owner(request)
    _hub_call(hub.cancel_invite, code)
    return _hub_info(request)


@app.post("/api/hub/join")
async def hub_join(request: Request):
    """Someone's invite code: {code} says whose RockWizard it is; {code, accept: true, as: name}
    links the two apps both ways. Their card goes to `as` here ("" = the person with their name, or
    someone new); if that's unclear they wait in Friends for "Who is this?" (needs_who)."""
    require_owner(request)
    b = await request.json()
    turned_on = _hub_ensure_on()
    if not b.get("accept"):
        return _hub_call(hub.preview, str(b.get("code") or "")) | {"turned_on": turned_on}
    hub_sync()  # they get our card as it is now
    r = _hub_call(hub.accept, str(b.get("code") or ""))
    out = {"host": r["host"], "name": r["host"].get("name", ""), "needs_who": False}
    try:
        gc, photo = guests.read(r["card"])
        out["name"] = _attach(None, gc, photo, str(b.get("as") or ""), "hub")["name"]
    except (ValueError, KeyError, HTTPException):
        if isinstance(r.get("card"), dict) and r["card"].get("id"):
            st = hub.state(); st["pending"][r["card"]["id"]] = r["card"]; hub.save_state(st)
            out["needs_who"] = True
    return out | {"hub": _hub_info(request)}


@app.post("/api/hub/leave")
async def hub_leave_host(request: Request):
    """Unlink from someone's RockWizard: {id} of theirs. Both sides stop getting each other's card."""
    require_owner(request)
    pid = str((await request.json()).get("id") or "")
    _hub_call(hub.leave_host, pid)
    rec = guests.get(pid)
    if rec and rec.get("via") == "hub":  # their card goes now, not at the next sync
        guests.remove(pid)
        social.claim_person(guests.here_name(rec), secrets.token_hex(16))
    return _hub_info(request)


def _yarg_person(profile_id: str, player: str, people: list[str]) -> str | None:
    """Whose scores a YARG profile's are: its link, else the person with its name, else nobody yet."""
    links = cfg.get("yarg_links") or {}
    if profile_id in links:
        name = links[profile_id]
        return next((p for p in people if social.key_of(p) == social.key_of(name)), None) if name else None
    return next((p for p in people if social.key_of(p) == social.key_of(player)), None)


def import_game_scores(announce: bool = True) -> dict:
    """Log every YARG score that beats its person's best here. A play made while the profile's
    person had handed it over (social.handover_start) is the other person's; a play on a
    difficulty that person doesn't count on that instrument isn't logged."""
    with _games["lock"]:
        index, people = _song_lookup(), _people_names()
        files, added, unmatched, waiting, skipped = [], 0, 0, 0, 0
        for f in gamescores.sources(cfg.get("deck_scores", "")):
            try:
                rows = gamescores.read_yarg(f)
            except Exception as e:
                files.append({"path": str(f), "where": gamescores.where(f),
                              "error": str(e).splitlines()[0] if str(e) else e.__class__.__name__})
                continue
            new, bests = 0, {}
            for r in rows:
                name = _yarg_person(r["profile"], r["player"], people)
                if not name:
                    waiting += 1
                    continue
                name = social.player_at(name, r["t"]) or name
                if r["t"] < social.scores_from(name):  # from before their history was reset
                    continue
                if not social.counts(name, r["inst"], r["diff"]):
                    skipped += 1
                    continue
                song = index.get(social.song_key(r["artist"], r["title"]))
                if not song:
                    unmatched += 1
                    continue
                if name not in bests:
                    bests[name] = {(s["key"], s["inst"], s["diff"]): s["pct"] for s in social.scores_of(name)}
                k = (song["key"], r["inst"], r["diff"])
                if bests[name].get(k, -1) >= r["pct"]:
                    continue
                social.score_add(name, song["key"], song["artist"], song["title"], r["inst"], r["diff"], r["pct"])
                bests[name][k] = r["pct"]
                new += 1
                if announce:
                    social.log("score", name, f"scored {r['pct']:g}% on {r['diff'].title()} {r['inst']} in YARG: "
                               f"{song['title'] or song['artist']}", folder=song["folder"], pct=r["pct"])
            files.append({"path": str(f), "where": gamescores.where(f), "scores": len(rows), "new": new})
            added += new
        _games["last"] = {"t": time.time(), "files": files, "added": added, "unmatched": unmatched, "waiting": waiting,
                          "skipped": skipped}
        return _games["last"]


def _score_files_state() -> tuple:
    out = []
    for f in gamescores.sources(cfg.get("deck_scores", "")):
        try:
            out.append((str(f), f.stat().st_mtime))
        except OSError:
            pass
    return tuple(out) + (json.dumps(cfg.get("yarg_links") or {}, sort_keys=True), social.rev())


def game_scores_watch():
    """Reads YARG's score files whenever one changes (checked every two minutes). The first look
    after the server starts logs quietly: those scores aren't news."""
    while True:
        try:
            state = _score_files_state()
            if state != _games["seen"]:
                first = _games["seen"] is None
                _games["seen"] = state
                import_game_scores(announce=not first)
        except Exception:
            traceback.print_exc()
        time.sleep(120)


@app.get("/api/gamescores")
def game_scores(request: Request):
    """YARG's score files, their profiles and who each is linked to, and the last read."""
    require_owner(request)
    files = gamescores.sources(cfg.get("deck_scores", ""))
    people, links = _people_names(), cfg.get("yarg_links") or {}
    profs = [p | {"person": _yarg_person(p["id"], p["name"], people) or "", "linked": p["id"] in links}
             for p in gamescores.profiles(files)]
    return {"files": [str(f) for f in files], "profiles": profs, "people": people, "last": _games["last"]}


@app.post("/api/gamescores/link")
async def game_scores_link(req: Request):
    """Link a YARG profile to a person: {profile, person} ("" for nobody here); then read again."""
    require_owner(req)
    b = await req.json()
    pid, person = str(b.get("profile", "")), str(b.get("person", ""))
    if not pid:
        raise HTTPException(400, "Which YARG profile?")
    if person and person not in _people_names():
        raise HTTPException(400, f"No one here is called {person}")
    cfg["yarg_links"] = (cfg.get("yarg_links") or {}) | {pid: person}
    save_config(cfg)
    r = import_game_scores(announce=True)
    _games["seen"] = _score_files_state()
    return r


def _yarg_profiles_of(name: str) -> int:
    """How many YARG profiles count as this person's (linked, or by name)."""
    files, people = gamescores.sources(cfg.get("deck_scores", "")), _people_names()
    return sum(1 for p in gamescores.profiles(files) if _yarg_person(p["id"], p["name"], people) == name)


@app.post("/api/scores/diffs")
async def score_diffs(req: Request):
    """Which difficulties count for you on an instrument: {inst, diffs: [...]}."""
    b = await req.json()
    try:
        return social.set_diffs(who(req), b.get("inst", ""), b.get("diffs"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/handover")
async def handover(req: Request):
    """Someone else is playing on your YARG profile: {to: their name}, or {to: ""} when it's you again.
    Plays from then on are theirs, matched by when YARG says they happened."""
    me, to = who(req), str((await req.json()).get("to", "")).strip()
    if to and to not in _people_names():
        raise HTTPException(400, f"No one here is called {to}")
    h = social.handover_start(me, to) if to else social.handover_end(me)
    if to:
        social.log("handover", me, f"handed their YARG profile to {to}")
    return {"playing": h or None}


@app.post("/api/gamescores/import")
def game_scores_import(request: Request):
    require_owner(request)
    return import_game_scores(announce=True)


@app.get("/api/hearts")
def hearts(request: Request):
    return {"mine": social.hearts_of(who(request)), "counts": social.heart_counts()}


@app.post("/api/hearts")
async def heart(req: Request):
    _, _, _, key = song_ref((await req.json())["folder"])
    on = social.heart_toggle(who(req), key)
    return {"on": on, "key": key, "count": social.heart_counts().get(key, 0)}


def setlist_rows() -> list[dict]:
    rows = social.setlist()
    for s in rows:
        f = Path(s["folder"])
        s["here"] = f.exists()
        s["has_cover"] = s["here"] and ((f / "album.jpg").exists() or (f / "album.png").exists())
        s["color"] = social.color_of(s["by"])
    return rows


@app.get("/api/setlist")
def setlist_get():
    return {"songs": setlist_rows()}


@app.post("/api/setlist/add")
async def setlist_add(req: Request):
    f, a, t, key = song_ref((await req.json())["folder"])
    if not social.setlist_add(key, str(f), t or f.name, a, who(req)):
        raise HTTPException(409, "That song is already on tonight's setlist")
    social.log("setlist", who(req), f"put {a} - {t} on tonight's setlist", title=f"{a} - {t}".strip(" -"))
    return {"songs": setlist_rows()}


@app.post("/api/setlist/update")
async def setlist_update(req: Request):
    """{key, played} ticks a song off, {key, move: -1|1} reorders (owner), {key, remove} takes it
    off (whoever added it, or the owner), {clear: "all"|"played"} empties the list (owner)."""
    b = await req.json()
    if b.get("clear"):
        require_owner(req)
        social.setlist_clear(played_only=b["clear"] == "played")
        return {"songs": setlist_rows()}
    s = social.setlist_get(str(b.get("key", "")))
    if not s:
        raise HTTPException(404, "That song isn't on the setlist any more")
    if "played" in b:
        social.setlist_played(s["key"], bool(b["played"]))
    if b.get("move"):
        require_owner(req)
        social.setlist_move(s["key"], 1 if int(b["move"]) > 0 else -1)
    if b.get("remove"):
        if not is_owner(req) and social.key_of(s["by"]) != social.key_of(who(req)):
            raise HTTPException(403, "You can only take off songs you put on")
        social.setlist_remove(s["key"])
    return {"songs": setlist_rows()}


@app.get("/api/chart")
def chart_notes(folder: str, request: Request):
    """The Expert notes of a song in staging or Quickplay, for the note highway. "fixable": the
    owner can fix notes from the highway (RockWizard's own notes.mid charts only)."""
    f, a, t, _ = song_ref(folder)
    try:
        notes = preview.notes(f)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(422, f"This chart can't be shown: {e}")
    fixable = is_owner(request) and library.is_ours(f) and (f / "notes.mid").exists() and not (f / "notes.chart").exists()
    out = notes | {"artist": a, "title": t, "fixable": fixable}
    if fixable:  # check spots (chc.spots), and whether they're being found right now
        a = fixbot.status(cfg)
        out["claude"] = a["on"] and a["signed_in"]  # words typed about a section go to Claude
        out["spots"] = spots.load(f)
        heard = sections.heard(f)  # parts a section can be charted again for, and the named sections
        out["redo"] = {"parts": sorted(heard), "sections": sections.named_sections(f, next(iter(notes["parts"]), "guitar"))}
        job = next((j for j in jobs.values() if j.kind == "spots" and j.args.get("folder") == str(f)
                    and j.status in ("queued", "running")), None)
        out["spots_job"] = public(job) if job else None
    return out


@app.post("/api/chart/spots")
async def chart_spots(req: Request):
    """Find the check spots of an older RockWizard chart (a job: the models listen to its stems again)."""
    require_owner(req)
    f = our_song((await req.json()).get("folder", ""))
    for j in jobs.values():
        if j.kind == "spots" and j.args.get("folder") == str(f) and j.status in ("queued", "running"):
            return public(j)
    name = tidy.read_ini(f).get("name") or f.name
    return public(add_job("spots", f"Check spots: {name}", pipeline.SPOT_STEPS, folder=str(f)))


_fix_lock = threading.Lock()


@app.post("/api/chart/fix")
async def chart_fix(req: Request):
    """Save fixes made in the note highway: {folder, part, edits: [...]} (chc.fixes). Owner only,
    RockWizard's charts only; the old chart goes to chart backups first."""
    require_owner(req)
    b = await req.json()
    f = our_song(b.get("folder", ""))
    with _fix_lock:
        try:
            r = fixes.apply(f, str(b.get("part", "")), list(b.get("edits") or []), who(req))
        except fixes.Refused as e:
            raise HTTPException(400, str(e))
        except (KeyError, TypeError, ValueError) as e:
            raise HTTPException(400, f"Those fixes couldn't be read: {e}")
    if r["fixes"]:
        social.log("fixed", who(req), f"fixed {r['fixes']} note{'' if r['fixes'] == 1 else 's'} in {tidy.read_ini(f).get('name') or f.name}",
                   folder=str(f))
    return r | preview.notes(f)


@app.get("/api/songfixes")
def songfixes_list(request: Request, folder: str = ""):
    """What was asked for that the app couldn't do by itself, with any answers: of one song, or all."""
    require_owner(request)
    return {"requests": [r for r in songfixes.requests() if not folder or Path(r["folder"]) == Path(folder)], "auto": fixbot.status(cfg)}


@app.post("/api/songfixes")
async def songfixes_ask(req: Request):
    """Put a request on the list: {folder, part, text, from?, to?}. A time or section named in the
    words wins over from and to; with neither it's about the whole song."""
    require_owner(req)
    b = await req.json()
    f = our_song(b.get("folder", ""))
    part, text = str(b.get("part", "")), str(b.get("text", "")).strip()[:600]
    if part not in ("guitar", "bass", "drums"):
        raise HTTPException(400, "Pick guitar, bass or drums")
    if not text:
        raise HTTPException(400, "Say what's off first")
    try:
        said = sections.understand(text, sections.named_sections(f, part))
        t0 = float(said.get("from", b.get("from") or 0))
        t1 = float(said.get("to", b.get("to") or 0)) or preview.notes(f)["length"]
    except (TypeError, ValueError):
        raise HTTPException(400, "Pick where the section starts and ends")
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))
    ini = tidy.read_ini(f)
    row = {"folder": str(f), "title": ini.get("name", ""), "artist": ini.get("artist", ""), "part": part,
           "from": round(t0, 2), "to": round(t1, 2), "text": text, "nudges": [], "step": 1,
           "models": ini.get("chc_models", ""), "by": who(req), "later": [], "outcome": "sent"}
    sections.log(row)
    a = fixbot.status(cfg)
    return {"ok": True, "id": songfixes.rid_of(row), "auto": a["on"] and a["signed_in"]}


@app.post("/api/songfixes/auto")
async def songfixes_auto(req: Request):
    """Whether Claude Code on this PC starts on waiting requests by itself: {on}."""
    require_owner(req)
    cfg["fix_auto"] = bool((await req.json()).get("on"))
    save_config(cfg)
    return fixbot.status(cfg)


@app.post("/api/songfixes/{rid}/undo")
def songfixes_undo(rid: str, request: Request):
    """Put back the chart from before a fix."""
    require_owner(request)
    try:
        return fixbot.undo(rid, _fix_lock)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except fixes.Refused as e:
        raise HTTPException(400, str(e))


@app.post("/api/songfixes/{rid}")
async def songfixes_set(rid: str, req: Request):
    """Close a request, put it back to waiting with what's still off, or say its fix sounds right
    (then the models learn from it in full): {state: closed|waiting, more?} or {good: true}."""
    require_owner(req)
    b = await req.json()
    state = str(b.get("state", ""))
    if b.get("good"):
        try:
            if songfixes.get(rid)["state"] != "fixed":
                raise HTTPException(409, "There's no fix here to confirm")
            return songfixes.answer(rid, "fixed", good=True)
        except LookupError as e:
            raise HTTPException(404, str(e))
    if state not in ("closed", "waiting"):
        raise HTTPException(400, "Close it, or put it back to waiting")
    try:
        return songfixes.answer(rid, state, **({"more": str(b.get("more") or "").strip()[:600], "error": "", "tries": 0, "good": False} if state == "waiting" else {}))
    except LookupError as e:
        raise HTTPException(404, str(e))


@app.post("/api/chart/section")
async def chart_section(req: Request):
    """Chart one stretch of a part again the way someone asked (chc.sections), as a proposal the
    highway shows as unsaved fixes: {folder, part, from, to, text, nudges?, step?}. The words are
    read for a place and what's wrong; picked nudges add to what they say. Nothing is saved here."""
    require_owner(req)
    b = await req.json()
    f = our_song(b.get("folder", ""))
    part = str(b.get("part", ""))
    if part not in ("guitar", "bass", "drums"):
        raise HTTPException(400, "Pick guitar, bass or drums")
    text = str(b.get("text", ""))[:600]
    named = sections.named_sections(f, part)
    said = sections.understand(text, named)
    picked = [n for n in (b.get("nudges") or []) if n in sections.NUDGES]
    nudges = [n for n in dict.fromkeys(picked + said["nudges"]) if part in sections.NUDGES[n][1]]
    nudges = [n for n in nudges if sections.OPPOSITE.get(n) not in nudges or n in picked]
    step = int(b.get("step") or said["step"])
    t0 = float(said.get("from", b.get("from", 0)))
    t1 = float(said.get("to", b.get("to", t0 + sections.DEFAULT_SPAN)))
    if t1 <= t0:
        raise HTTPException(400, "Pick where the section ends, after where it starts")
    ini = tidy.read_ini(f)
    row = {"folder": str(f), "title": ini.get("name", ""), "artist": ini.get("artist", ""), "part": part,
           "from": round(t0, 2), "to": round(t1, 2), "text": text, "nudges": nudges, "step": step,
           "models": ini.get("chc_models", ""), "by": who(req)}
    later = [sections.NUDGES[n][0].lower() for n in nudges if n in sections.SAVED_ONLY]
    nudges = [n for n in nudges if n not in sections.SAVED_ONLY]
    base = {"from": t0, "to": t1, "where": said.get("where", ""), "nudges": nudges, "step": step,
            "labels": [sections.NUDGES[n][0] for n in nudges]}
    if later:
        base["later"] = f"{', '.join(later).capitalize()} can't be changed from here yet, so that part is saved on the song's page, under Something off."
    if not nudges:
        sections.log(row | {"nudges": nudges, "later": later, "outcome": "saved" if later else "not understood" if text.strip() else "nothing asked"})
        return base | {"change": None, "message": base.get("later") or (
            "I couldn't turn that into a change, so it's saved on the song's page, under Something off. You can also try one of the buttons, or say it another way."
            if text.strip() else "Say what's off, or pick one of the buttons.")}
    try:
        change = sections.propose(f, part, preview.notes(f)["parts"].get(part, []), t0, t1, nudges, step)
    except LookupError:
        return base | {"listen": True}
    sections.log(row | {"nudges": nudges, "later": later, "outcome": "proposed", "before": change["before"],
                        "after": change["after"], "removed": len(change["remove"]), "added": len(change["add"])})
    return base | {"change": change}


@app.post("/api/song/remove_part")
async def song_remove_part(req: Request):
    """Take an instrument the song doesn't have out of one of RockWizard's charts (backed up first)."""
    require_owner(req)
    b = await req.json()
    f = our_song(b.get("folder", ""))
    if any(j.status in ("queued", "running") and j.args.get("folder") == str(f) for j in jobs.values()):
        raise HTTPException(409, "This song has a job running")
    with _fix_lock:
        try:
            rechart.remove_part(f, str(b.get("part", "")))
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True}


async def check_of(req: Request):
    """(folder, finding) of one thing the checks found on a song, from {folder, key}."""
    require_owner(req)
    b = await req.json()
    f = our_song(b.get("folder", ""))
    if any(j.status in ("queued", "running") and j.args.get("folder") == str(f) for j in jobs.values()):
        raise HTTPException(409, "This song has a job running")
    hit = next((x for x in review.check(f, live_dir()).findings if x.key == b.get("key") and x.level != "info"), None)
    if hit is None:
        raise HTTPException(404, "That check isn't there any more")
    return f, hit


@app.post("/api/check/ok")
async def check_ok(req: Request):
    """The person looked and it's fine: stop flagging it."""
    f, hit = await check_of(req)
    fine = set(tidy.read_ini(f).get("chc_checks_ok", "").split()) | {hit.key}
    tidy.write_ini(f, {"chc_checks_ok": " ".join(sorted(fine))})
    _reviews.pop(str(f), None)
    return {"ok": True}


@app.post("/api/check/fix")
async def check_fix(req: Request):
    """Do what a check suggests: take out notes where the instrument is nearly silent (at once), or
    listen again to a stretch that has none (a job)."""
    f, hit = await check_of(req)
    if hit.kind == "missed":
        name = tidy.read_ini(f).get("name") or f.name
        return {"job": public(add_job("fill", f"Fill in {hit.inst}: {name}", pipeline.FILL_STEPS, who=who(req),
                                      folder=str(f), inst=hit.inst, spans=hit.times))}
    if hit.kind != "phantom":
        raise HTTPException(400, "There's no automatic fix for that one")
    chart_notes_now = preview.notes(f)["parts"].get(hit.inst, [])
    edits = [{"op": "delete", "tick": n[3]} for n in chart_notes_now if any(a <= n[0] < b for a, b in hit.times)]
    if not edits:
        raise HTTPException(400, "There are no notes there any more")
    with _fix_lock:
        try:
            fixes.apply(f, hit.inst, edits, who(req), record=False)
        except fixes.Refused as e:
            raise HTTPException(400, str(e))
    _reviews.pop(str(f), None)
    return {"removed": len(edits)}


@app.get("/api/invite")
def invite(request: Request):
    """The pairing QR for the owner; friends are told who to ask."""
    if not is_owner(request):
        return {"owner": owner_name(), "urls": [], "qr": ""}
    return pairing(request) | {"owner": owner_name()}


# ---------- web app ----------
@app.get("/")
def index():
    # stamp the script and styles with their change time so browsers (and the phone's home-screen
    # app) always load the current version after an update
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for name in ("app.js", "app.css"):
        html = html.replace(f"/static/{name}", f"/static/{name}?v={int((WEB / name).stat().st_mtime)}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    return Response((WEB / "manifest.webmanifest").read_text(encoding="utf-8"),
                    media_type="application/manifest+json")


app.mount("/static", StaticFiles(directory=WEB), name="static")


_uvicorn = None  # the running uvicorn.Server, so /api/server/stop can end it cleanly


def _update_busy() -> bool:
    """Is anything being made? Restarting for an update would end it."""
    return any(j.status in ("queued", "running") for j in list(jobs.values()))


@app.get("/api/update")
def update_info(request: Request):
    require_owner(request)
    return updater.state() | {"auto": cfg.get("update_check", True) is not False, "busy": _update_busy()}


@app.post("/api/update/check")
def update_check(request: Request):
    """Look for a newer release now (a look happens by itself twice a day, unless switched off in Settings)."""
    require_owner(request)
    return updater.check(cfg) | {"auto": cfg.get("update_check", True) is not False, "busy": _update_busy()}


@app.post("/api/update/auto")
async def update_auto(request: Request):
    require_owner(request)
    cfg["update_check"] = bool((await request.json()).get("on"))
    save_config(cfg)
    return {"auto": cfg["update_check"]}


@app.post("/api/update/apply")
def update_apply(request: Request):
    """Download what's new, check it, and restart on it. Refused while a chart is being made."""
    require_owner(request)
    if _update_busy():
        raise HTTPException(409, "A chart is being made: update when it's done, so it isn't cut off")
    if _uvicorn is None:
        raise HTTPException(400, "This server wasn't started by RockWizard, so it can't restart itself")

    def ready():
        updater.relaunch(PORT)  # starts again once this server has let go of the port, and applies the update
        threading.Timer(0.5, lambda: setattr(_uvicorn, "should_exit", True)).start()

    why = updater.start_apply(cfg, ready)
    if why:
        raise HTTPException(400, why)
    return {"started": True}


def update_loop() -> None:
    """Look for a new release a minute after starting, then every 12 hours (it fetches only the release's
    name and file list). Never installs anything by itself."""
    time.sleep(60)
    while True:
        try:
            if cfg.get("update_check", True) is not False and not updater.is_dev():
                updater.check(cfg)
        except Exception:
            pass
        time.sleep(12 * 3600)


@app.post("/api/server/stop")
def server_stop(request: Request):
    """Stop the server (only from this PC: a phone couldn't start it again). Any running job ends too."""
    if not is_local(request):
        raise HTTPException(403, "The server can only be stopped from the PC")
    if _uvicorn is None:
        raise HTTPException(400, "This server wasn't started by RockWizard")
    threading.Timer(0.3, lambda: setattr(_uvicorn, "should_exit", True)).start()
    return {"stopping": True}


def serve(host="0.0.0.0", port=PORT):
    global _uvicorn
    import uvicorn
    _uvicorn = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    threading.Thread(target=game_scores_watch, daemon=True).start()  # only in the real server, not on import
    threading.Thread(target=hub_loop, daemon=True).start()
    fixbot.start(cfg, _fix_lock)
    threading.Thread(target=update_loop, daemon=True).start()
    stage.resume(cfg)
    guitar.resume(cfg)
    threading.Timer(8, updater.confirm).start()  # still up after 8 seconds: a just-installed update is good
    relay.start(cfg, port)  # connects only when the owner turned the relay on
    _uvicorn.run()


if __name__ == "__main__":
    serve()
