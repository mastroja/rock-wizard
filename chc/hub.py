"""Talking to the RockWizard hub (hub/ in this repo: a Cloudflare Worker at hub.rockwizard.org).

The hub keeps this profile's card and @handle, makes invite codes, and hands this app the cards
of the people who accepted its invites (its guests). Nothing goes to the hub until the owner
switches it on in Me > Account (cfg["hub_on"]).

The app proves who it is with its profile secret (chc.identity), sent over https only. The hub
works out the profile id from it, so it never has to store a secret.

What the app remembers about the hub is in ~/.rockwizard_hub.json:
- invites: code -> {"for": name here or "", "made"}: an invite made for someone already here
  (AJ) links their card to them when they accept, with no question.
- pending: profile id -> card, for guests who accepted a general invite and still need a
  "Who is this?" answer.
- since: the hub's clock at the last sync, so unchanged cards aren't sent again.
- card_hash / published: what was last sent, and when.
- hosts: the RockWizards this profile is a guest on.
- error: the last thing that went wrong, shown in Settings.
"""
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import identity

DEFAULT_URL = "https://hub.rockwizard.org"
STATE = Path.home() / ".rockwizard_hub.json"
TIMEOUT = 20

_lock = threading.RLock()


class HubError(Exception):
    """Something the hub said no to, or couldn't be reached: the message is fit to show."""
    def __init__(self, msg: str, status: int = 0):
        super().__init__(msg)
        self.status = status


def url_of(cfg: dict) -> str:
    return (cfg.get("hub_url") or DEFAULT_URL).rstrip("/")


def call(cfg: dict, method: str, path: str, body=None, auth: bool = True):
    req = urllib.request.Request(url_of(cfg) + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "RockWizard",
                                          **({"Authorization": "Bearer " + identity.secret()} if auth else {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:
            detail = None
        raise HubError(detail or f"The hub answered {e.code}", e.code)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise HubError("Couldn't reach the RockWizard hub. Check the internet connection.") from e


# ---------- what this app remembers ----------
def state() -> dict:
    with _lock:
        try:
            d = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        for k, v in (("invites", {}), ("pending", {}), ("hosts", []), ("since", 0), ("card_hash", ""),
                     ("published", 0), ("error", ""), ("synced", 0)):
            d.setdefault(k, v)
        return d


def save_state(d: dict) -> None:
    with _lock:
        tmp = STATE.with_suffix(".part")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        tmp.replace(STATE)


def update(**kw) -> dict:
    with _lock:
        d = state()
        d.update(kw)
        save_state(d)
        return d


def card_hash(c: dict) -> str:
    return hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()


# ---------- the calls ----------
def publish(cfg: dict, c: dict) -> dict:
    """Send this profile's card; returns the hub's view of us ({id, handle, guests, hosts, invites})."""
    me = call(cfg, "PUT", "/v1/me", {"card": c})
    update(card_hash=card_hash(c), published=time.time(), hosts=me.get("hosts", []))
    return me


def me(cfg: dict) -> dict:
    return call(cfg, "GET", "/v1/me")


def visit(cfg: dict, host_id: str) -> dict:
    """A one-time link into a RockWizard this profile is a guest on ({url, name, handle})."""
    return call(cfg, "POST", f"/v1/visit/{host_id}")


def relay_domain(cfg: dict) -> str:
    """The web domain people's RockWizards live under: <handle>.rockwizard.org."""
    return (cfg.get("relay_domain") or "rockwizard.org").strip().lower()


def claim(cfg: dict, handle: str) -> dict:
    return call(cfg, "PUT", "/v1/me/handle", {"handle": handle})


def leave_hub(cfg: dict) -> None:
    call(cfg, "DELETE", "/v1/me")
    update(card_hash="", published=0, hosts=[], since=0, pending={}, invites={})


def invite(cfg: dict, for_name: str = "") -> dict:
    inv = call(cfg, "POST", "/v1/invites")
    with _lock:
        d = state()
        d["invites"][inv["code"]] = {"for": for_name, "made": time.time(), "expires": inv["expires"] / 1000}
        save_state(d)
    return inv | {"link": f"{url_of(cfg)}/i/{inv['code']}"}


def cancel_invite(cfg: dict, code: str) -> None:
    call(cfg, "DELETE", f"/v1/invites/{code}")
    with _lock:
        d = state()
        d["invites"].pop(code, None)
        save_state(d)


def preview(cfg: dict, code: str) -> dict:
    return call(cfg, "GET", f"/v1/invites/{_code(code)}")


def accept(cfg: dict, code: str) -> dict:
    r = call(cfg, "POST", f"/v1/invites/{_code(code)}/accept")
    try:
        update(hosts=me(cfg).get("hosts", []))
    except HubError:
        pass
    return r


def leave_host(cfg: dict, host_id: str) -> None:
    call(cfg, "DELETE", f"/v1/hosts/{host_id}")
    update(hosts=[h for h in state()["hosts"] if h.get("id") != host_id])


def remove_guest(cfg: dict, guest_id: str) -> None:
    call(cfg, "DELETE", f"/v1/guests/{guest_id}")


def guests(cfg: dict, since: int) -> dict:
    """{now, guests: [{id, handle, code, linked, updated, card (only if new or changed)}]}"""
    return call(cfg, "GET", f"/v1/guests?since={int(since)}")


def _code(code: str) -> str:
    c = "".join(ch for ch in str(code).upper() if ch.isalnum())
    if not 4 <= len(c) <= 20:
        raise HubError("An invite code is 8 letters and numbers")
    return c
