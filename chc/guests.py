"""Guests: other people's RockWizard profiles, added to this app from their profile card (chc.card).

For now a card arrives as a file someone handed over; later the hub brings it and keeps it fresh.
Each guest's card is kept in ~/.rockwizard_guests/<profile id>.json. On this app a guest is a
person like any other (social.claim_person gives them the card's profile id), so their colour,
avatar and photo work everywhere; the card adds what they did on their own RockWizard ("home").
A card belongs to one person here (here_as), picked when it's added: often someone whose phone was
here first, under the name you know them by (AJ), whatever their card says (Alex). No duplicates.

A card is someone else's file, so everything in it is checked and trimmed before it's kept.
"""
import base64
import json
import re
import threading
import time
from pathlib import Path

from . import card

DIR = Path.home() / ".rockwizard_guests"
GAMES = ("Clone Hero", "YARG")
INSTS = ("guitar", "bass", "drums", "vocals")
DIFFS = ("easy", "medium", "hard", "expert")
_ID = re.compile(r"^[0-9a-f]{32}$")
_HANDLE = re.compile(r"^[a-z0-9_]{0,30}$")
PHOTO_PREFIX = "data:image/jpeg;base64,"
PHOTO_MAX = 2 * 1024 * 1024

_lock = threading.Lock()


def _s(v, n: int) -> str:
    return " ".join(str(v if v is not None else "").split())[:n]


def _num(v, lo: float, hi: float, default=0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if lo <= v <= hi else default


def _list(v, n: int) -> list:
    return [x for x in v[:n] if isinstance(x, dict)] if isinstance(v, list) else []


def read(data) -> tuple[dict, bytes | None]:
    """Check a card someone handed over: (the cleaned card, its photo as JPEG bytes or None).
    Raises ValueError when it isn't a RockWizard profile card."""
    if not isinstance(data, dict) or data.get("what") != card.WHAT or not isinstance(data.get("v"), int):
        raise ValueError("That isn't a RockWizard profile card")
    pid, name = str(data.get("id", "")), _s(data.get("name"), 40)
    if not _ID.match(pid) or not name:
        raise ValueError("That card is missing who it belongs to")
    handle = str(data.get("handle") or "").lower()
    look = data.get("look") if isinstance(data.get("look"), dict) else {}
    photo = None
    ph = look.get("photo")
    if isinstance(ph, str) and ph.startswith(PHOTO_PREFIX) and len(ph) < PHOTO_MAX * 4 // 3 + 100:
        try:
            photo = base64.b64decode(ph[len(PHOTO_PREFIX):], validate=True)
        except ValueError:
            photo = None
        if photo is not None and not photo.startswith(b"\xff\xd8"):
            photo = None
    out = {"what": card.WHAT, "v": data["v"], "id": pid, "name": name, "handle": handle if _HANDLE.match(handle) else "",
           "games": [g for g in GAMES if g in (data.get("games") or [])],
           "made": round(_num(data.get("made"), 0, 4e9)),
           "look": {"color": _s(look.get("color"), 9), "avatar": look.get("avatar") if isinstance(look.get("avatar"), dict) else None},
           "shares": [k for k in card.PARTS if k in (data.get("shares") or [])]}
    if "songs" in out["shares"]:
        out["songs"] = [{"artist": _s(x.get("artist"), 200), "title": _s(x.get("title"), 200),
                         "length": round(_num(x.get("length"), 0, 36000)),
                         "parts": {k: _s(v, 4) for k, v in (x.get("parts") or {}).items() if k in INSTS} if isinstance(x.get("parts"), dict) else {},
                         "made_here": bool(x.get("made_here")), "live": bool(x.get("live")),
                         "added": round(_num(x.get("added"), 0, 4e9))} for x in _list(data.get("songs"), 5000)]
    if "scores" in out["shares"]:
        out["scores"] = [{"artist": _s(x.get("artist"), 200), "title": _s(x.get("title"), 200), "inst": x["inst"], "diff": x["diff"],
                          "pct": round(_num(x.get("pct"), 0, 100), 1), "t": round(_num(x.get("t"), 0, 4e9))}
                         for x in _list(data.get("scores"), 5000) if x.get("inst") in INSTS and x.get("diff") in DIFFS]
    if "favourites" in out["shares"]:
        out["favourites"] = [{"artist": _s(x.get("artist"), 200), "title": _s(x.get("title"), 200)} for x in _list(data.get("favourites"), 2000)]
    if "bands" in out["shares"]:
        out["bands"] = [{"name": _s(x.get("name"), 40), "genre": _s(x.get("genre"), 40), "bio": _s(x.get("bio"), 500),
                         "members": [_s(m, 40) for m in (x.get("members") or [])[:20] if _s(m, 40)] if isinstance(x.get("members"), list) else []}
                        for x in _list(data.get("bands"), 50) if _s(x.get("name"), 40)]
    return out, photo


def _file(pid: str) -> Path:
    return DIR / f"{pid}.json"


def here_name(rec: dict) -> str:
    """Who this guest is on this app: the person their card was added to (AJ, say, whose phone was
    here first), which can differ from the name on their card (Alex)."""
    return rec.get("here_as") or rec["card"]["name"]


def save(c: dict, here_as: str, via: str = "") -> dict:
    """Keep a checked card for the person `here_as` on this app; returns its record
    ({card, here_as, via, added, updated}). `via` is "hub" for a card the hub brings (it goes when
    they leave your app there) or "file" for one added from a file; kept as it was if not given."""
    with _lock:
        old = get(c["id"])
        rec = {"card": c, "here_as": here_as, "via": via or (old or {}).get("via") or "file",
               "added": old["added"] if old else time.time(), "updated": time.time()}
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = _file(c["id"]).with_suffix(".part")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_file(c["id"]))
        return rec


def get(pid: str) -> dict | None:
    if not _ID.match(pid or ""):
        return None
    try:
        return json.loads(_file(pid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def all_guests() -> list[dict]:
    out = []
    for f in sorted(DIR.glob("*.json")) if DIR.exists() else []:
        rec = get(f.stem)
        if rec:
            out.append(rec)
    return sorted(out, key=lambda r: here_name(r).lower())


def remove(pid: str) -> dict | None:
    with _lock:
        rec = get(pid)
        if rec:
            _file(pid).unlink(missing_ok=True)
        return rec
