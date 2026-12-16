"""This copy of RockWizard's own profile: who runs it, as other people's RockWizards (and later the
hub at rockwizard.org) will know it.

Made the first time the app starts and kept in ~/.rockwizard_profile.json, apart from the settings,
so a backup is that one file. It holds:
- secret: proves to the hub that this profile is ours. It never goes to phones, cards or guests;
  only the backup file and the hub (chc/hub.py, over https) see it.
- id: how other apps tell this profile apart from anyone else's. It's made from the secret
  (id_of), so the hub can check an id belongs to whoever sends it and keeps no secrets itself.
  Profiles from before the hub had a random id; they get the made-from-secret one on first load
  (version 2) and keep the old one as old_id.
- handle: the @name claimed on the hub, "" until then.

The person running this PC (server.owner_name()) is this profile; the other people here are
local people on this app (see social.person_id).
"""
import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path

PATH = Path.home() / ".rockwizard_profile.json"
BACKUP_NAME = "RockWizard profile backup.json"
BACKUP_WHAT = "RockWizard profile backup"
_ID = re.compile(r"^[0-9a-f]{32}$")

_lock = threading.Lock()
_data: dict | None = None


def _write(d: dict) -> None:
    tmp = PATH.with_suffix(".part")
    tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
    tmp.replace(PATH)


_SECRET = re.compile(r"^[A-Za-z0-9_-]{32,200}$")


def id_of(secret: str) -> str:
    """The profile id that goes with a secret. The hub works it out the same way (hub/src/index.js)."""
    return hashlib.sha256(("rockwizard profile:" + secret).encode()).hexdigest()[:32]


def _valid(d) -> bool:
    return isinstance(d, dict) and bool(_ID.match(str(d.get("id", "")))) and bool(_SECRET.match(str(d.get("secret", ""))))


def _v2(d: dict) -> dict:
    """A profile whose id is made from its secret (older ones had a random id: kept as old_id)."""
    if d.get("v") == 2 and d["id"] == id_of(d["secret"]):
        return d
    return {"v": 2, "id": id_of(d["secret"]), "secret": d["secret"], "handle": str(d.get("handle") or ""),
            "created": float(d.get("created") or time.time()),
            **({"old_id": d.get("old_id") or d["id"]} if d.get("id") != id_of(d["secret"]) else {})}


def _get() -> dict:
    """The profile, made on first use. A file that can't be read is kept aside, not overwritten."""
    global _data
    if _data is None:
        try:
            d = json.loads(PATH.read_text(encoding="utf-8"))
        except OSError:
            d = None
        except ValueError:
            PATH.replace(PATH.with_name(f"{PATH.stem}.unreadable-{int(time.time())}.json"))
            d = None
        if not _valid(d):
            sec = secrets.token_urlsafe(32)
            d = {"v": 2, "id": id_of(sec), "secret": sec, "handle": "", "created": time.time()}
            _write(d)
        elif _v2(d) != d:
            d = _v2(d)
            _write(d)
        _data = d
    return _data


def get() -> dict:
    """What anyone may see: id, handle, when it was made. Never the secret."""
    with _lock:
        d = _get()
        return {"id": d["id"], "handle": d.get("handle", ""), "created": d.get("created", 0)}


def profile_id() -> str:
    return get()["id"]


def secret() -> str:
    """For chc/hub.py only: never put it in an API answer, a card or a log."""
    with _lock:
        return _get()["secret"]


def set_handle(handle: str) -> None:
    """Remember the @handle the hub gave us."""
    global _data
    with _lock:
        d = dict(_get(), handle=handle)
        _write(d)
        _data = d


def save_backup(folder: Path) -> Path:
    """Write the whole profile, secret included, to `folder`; returns the file."""
    with _lock:
        d = _get()
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / BACKUP_NAME
    f.write_text(json.dumps({"what": BACKUP_WHAT, "saved": time.time()} | d, indent=2), encoding="utf-8")
    return f


def restore(backup: dict) -> dict:
    """Become the profile in a backup (after reinstalling, or on a new PC). Raises ValueError for
    anything that isn't a RockWizard profile backup."""
    if not _valid(backup) or backup.get("what") != BACKUP_WHAT:
        raise ValueError("That isn't a RockWizard profile backup")
    global _data
    d = _v2({"id": backup["id"], "secret": str(backup["secret"]), "handle": str(backup.get("handle") or ""),
             "created": float(backup.get("created") or time.time()), "v": backup.get("v")})
    with _lock:
        _write(d)
        _data = d
    return get()
