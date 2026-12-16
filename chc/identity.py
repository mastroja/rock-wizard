"""This copy of RockWizard's own profile: who runs it, as other people's RockWizards (and later the
hub at rockwizard.org) will know it.

Made the first time the app starts and kept in ~/.rockwizard_profile.json, apart from the settings,
so a backup is that one file. It holds:
- id: never changes, and is how other apps will tell this profile apart from anyone else's.
- secret: proves to the hub that this profile is ours. It never goes to phones, cards or guests;
  only the backup file carries it.
- handle: the @name to claim on the hub. Empty until the hub exists.

The person running this PC (server.owner_name()) is this profile; the other people here are
local people on this app (see social.person_id).
"""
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


def _valid(d) -> bool:
    return isinstance(d, dict) and bool(_ID.match(str(d.get("id", "")))) and len(str(d.get("secret", ""))) >= 32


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
            d = {"v": 1, "id": secrets.token_hex(16), "secret": secrets.token_urlsafe(32), "handle": "",
                 "created": time.time()}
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
    d = {"v": 1, "id": backup["id"], "secret": str(backup["secret"]), "handle": str(backup.get("handle") or ""),
         "created": float(backup.get("created") or time.time())}
    with _lock:
        _write(d)
        _data = d
    return get()
