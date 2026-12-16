"""The profile card: what other people's RockWizards see of this one's owner.

One small JSON file (a few KB, plus the photo): who they are, which games they play, and the parts
the owner chose to share. Later the hub keeps a copy, so guests see it while this PC sleeps.
Nothing private goes in: no folders, settings, devices, the profile's secret, or audio.

Each part has an on/off switch (cfg["card_share"]); who they are always goes in.
"""
import base64
import re
import time

WHAT = "RockWizard profile card"
VERSION = 1
# part -> (what Settings calls it, shared unless the owner turns it off)
PARTS = {
    "songs": ("Songs you've added", True),
    "scores": ("Your scores", False),
    "favourites": ("Your favourites", False),
    "bands": ("Your bands", False),
}


def share_of(saved) -> dict:
    """The switches, with the default for any part not set yet."""
    saved = saved if isinstance(saved, dict) else {}
    return {k: bool(saved.get(k, on)) for k, (_, on) in PARTS.items()}


def _song(r: dict) -> dict:
    return {"artist": r["artist"], "title": r["title"], "length": r.get("length", 0),
            "parts": {k: v for k, v in (r.get("tiers") or {}).items() if v not in ("", "-1", None)},
            "made_here": bool(r.get("ours")), "live": r.get("where") == "quickplay",
            "added": round(r.get("modified", 0))}


def _score(s: dict) -> dict:
    return {"artist": s["artist"], "title": s["title"], "inst": s["inst"], "diff": s["diff"], "pct": s["pct"],
            "t": round(s.get("t", 0))}


def _band(b: dict) -> dict:
    return {k: b[k] for k in ("name", "genre", "bio", "members", "logo") if b.get(k)}


def build(*, ident: dict, name: str, games: list, color: str, avatar, photo: bytes | None,
          songs: list, scores: list, hearts: list, bands: list, share: dict) -> dict:
    """The card. `songs` are song_index rows this person added, `scores` their bests, `hearts`
    their favourites as {artist, title}, `bands` the bands they're in."""
    card = {"what": WHAT, "v": VERSION, "id": ident["id"], "handle": ident.get("handle", ""), "name": name,
            "games": list(games), "made": round(time.time()),
            "look": {"color": color, "avatar": avatar,
                     "photo": "data:image/jpeg;base64," + base64.b64encode(photo).decode() if photo else ""},
            "shares": [k for k in PARTS if share.get(k)]}
    if share.get("songs"):
        card["songs"] = [_song(r) for r in sorted(songs, key=lambda r: -r.get("modified", 0))]
    if share.get("scores"):
        card["scores"] = [_score(s) for s in sorted(scores, key=lambda s: -s.get("t", 0))]
    if share.get("favourites"):
        card["favourites"] = [{"artist": h["artist"], "title": h["title"]} for h in hearts]
    if share.get("bands"):
        card["bands"] = [_band(b) for b in bands]
    return card


def counts(songs: list, scores: list, hearts: list, bands: list) -> dict:
    return {"songs": len(songs), "scores": len(scores), "favourites": len(hearts), "bands": len(bands)}


def file_name(name: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .") or "profile"
    return f"RockWizard card - {safe}.json"
