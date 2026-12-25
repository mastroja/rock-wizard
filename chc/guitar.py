"""Stage guitar (beta): YARG's default guitar with your own paint, chosen on your profile page.

The app draws the body art and the preview in the browser; this PC builds the guitar with Unity
(yarg_unity/RockWizardGuitar.cs) and gives it to your YARG Nightly profile. Nothing of YARG's is kept
in RockWizard: the preview's outlines are drawn once, on this PC, from YARG's own source."""
import hashlib
import io
import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import stage

SCRIPT = Path(__file__).parent / "yarg_unity" / "RockWizardGuitar.cs"
PARTS = ("body", "guard", "neck", "board", "top")
ART_SIZE = (1024, 720)  # the body's art, the shape of RockWizardGuitar.cs's art rectangle
COLOURS = ("body", "fade", "star", "guard", "neck", "board")
MAX_BYTES = 12 * 1024 * 1024

_layers = {"busy": False, "error": ""}


def _file(cid: str, what: str) -> Path:
    return stage.HOME / f"{cid}.{what}"


def record(name: str) -> dict | None:
    try:
        return json.loads(_file(stage.ident(name), "guitar.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _put(cid: str, rec: dict) -> None:
    stage.HOME.mkdir(parents=True, exist_ok=True)
    tmp = _file(cid, "guitar.tmp")
    tmp.write_text(json.dumps(rec), encoding="utf-8")
    tmp.replace(_file(cid, "guitar.json"))


# ---------- the preview's outlines ----------
def layers_dir() -> Path:
    """Named for the script that draws them, so a changed script draws them again."""
    return stage.HOME / f"guitar-layers-{hashlib.sha1(SCRIPT.read_bytes()).hexdigest()[:8]}"


def layers(cfg: dict) -> dict:
    """{"ready", "error"}; starts drawing them if nobody has."""
    out = layers_dir()
    if all((out / f"{p}.png").is_file() for p in PARTS):
        return {"ready": True, "error": ""}
    if stage.tools(cfg) and not _layers["busy"] and not _layers["error"]:
        _layers["busy"] = True
        threading.Thread(target=_draw_layers, args=(cfg, out), daemon=True).start()
    return {"ready": False, "error": _layers["error"]}


def _draw_layers(cfg: dict, out: Path) -> None:
    try:
        stage.unity(cfg, SCRIPT, "RockWizardGuitar.Layers", "guitar.log", "-out", str(out))
        if not all((out / f"{p}.png").is_file() for p in PARTS):
            raise RuntimeError("Unity drew no preview.")
    except Exception as e:  # shown on the card until the app restarts
        _layers["error"] = str(e)[:300]
    finally:
        _layers["busy"] = False


# ---------- making one ----------
def _picture(data: bytes, size: tuple[int, int] | None = None) -> bytes:
    """Any picture someone sends, as a plain PNG (resized to `size`, or at most 1600 across)."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 40_000_000:
            raise ValueError("That picture is too big.")
        img = img.convert("RGB")
        if size:
            img = img.resize(size)
        else:
            img.thumbnail((1600, 1600))
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()
    except ValueError:
        raise
    except Exception:
        raise ValueError("That isn't a picture RockWizard can read.")


def check(design: dict) -> dict:
    """The choices, cleaned; they end up on Unity's command line, so nothing but what is expected."""
    out = {}
    for key in COLOURS:
        value = str(design.get(key) or "")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("Pick every colour first.")
        out[key] = value.lower()
    out["pattern"] = design.get("pattern") if design.get("pattern") in ("stars", "plain", "art") else "plain"
    out["metal"] = bool(design.get("metal"))
    return out


def save(name: str, design: dict, art: bytes, artwork: bytes | None, cfg: dict) -> None:
    design, art = check(design), _picture(art, ART_SIZE)
    artwork = _picture(artwork) if artwork else None
    cid = stage.ident(name)
    stage.HOME.mkdir(parents=True, exist_ok=True)
    _file(cid, "art.png").write_bytes(art)
    if artwork:
        _file(cid, "artwork.png").write_bytes(artwork)
    rec = {"name": name, "design": design, "added": int(time.time() * 1000), "state": "building", "error": ""}
    _put(cid, rec)
    threading.Thread(target=_build, args=(cfg, cid, rec), daemon=True).start()


def artwork(name: str) -> Path:
    return _file(stage.ident(name), "artwork.png")


def resume(cfg: dict) -> None:
    for f in stage.HOME.glob("*.guitar.json"):
        cid = f.name.split(".")[0]
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec.get("state") == "building":
            threading.Thread(target=_build, args=(cfg, cid, rec), daemon=True).start()


def _build(cfg: dict, cid: str, rec: dict) -> None:
    def mine() -> bool:  # not replaced or removed while Unity worked
        now = record(rec["name"])
        return bool(now) and now.get("added") == rec["added"]

    out, d = _file(cid, f"{rec['added']}.yarginst"), rec["design"]
    try:
        stage.unity(cfg, SCRIPT, "RockWizardGuitar.Run", "guitar.log", "-art", str(_file(cid, "art.png")),
                    "-out", str(out), "-title", f"{rec['name']}'s guitar", "-guard", d["guard"],
                    "-metal", "1" if d["metal"] else "0", "-neck", d["neck"], "-board", d["board"])
        if not out.is_file():
            raise RuntimeError("Unity built no guitar.")
        if mine():
            out.replace(_file(cid, "yarginst"))
            _put(cid, rec | {"state": "ready"})
    except Exception as e:
        if mine():
            _put(cid, rec | {"state": "failed", "error": str(e)[:300]})
    finally:
        out.unlink(missing_ok=True)


# ---------- putting it in the game ----------
def _in_game(cid: str) -> Path:
    return stage.NIGHTLY / "custom" / "instruments" / f"rockwizard-{cid}.yarginst"


def _slug(cid: str) -> str:
    return f"local:{_in_game(cid).name}"  # how a YARG profile names a file in its instruments folder


def installed(name: str, ids: set) -> bool:
    cid = stage.ident(name)
    made, there = _file(cid, "yarginst"), _in_game(cid)
    if not ids or not made.is_file() or not there.is_file() or made.stat().st_size != there.stat().st_size \
            or int(made.stat().st_mtime) != int(there.stat().st_mtime):
        return False
    chosen = []

    def look(p):
        if p.get("Id") in ids:
            chosen.append((p.get("CustomInstruments") or {}).get("Guitar"))

    stage.each_profile(look)
    return bool(chosen) and all(c == _slug(cid) for c in chosen)


def install(name: str, ids: set) -> None:
    rec, cid = record(name), stage.ident(name)
    if not rec or rec.get("state") != "ready":
        raise ValueError("The guitar isn't ready yet.")
    if not ids:
        raise ValueError("No YARG Nightly profile is yours yet. Make one with your name, or link it in Settings.")
    if stage.yarg_running():
        raise ValueError("Close YARG first, then press this again.")
    there = _in_game(cid)
    there.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_file(cid, "yarginst"), there)

    def give(p):
        if p.get("Id") in ids:
            p["CustomInstruments"] = (p.get("CustomInstruments") or {}) | {"Guitar": _slug(cid)}

    stage.each_profile(give, write=True)


def remove(name: str) -> None:
    cid = stage.ident(name)
    there = _in_game(cid)
    if there.is_file():
        if stage.yarg_running():
            raise ValueError("Close YARG first, then remove it.")

        def take(p):
            if (p.get("CustomInstruments") or {}).get("Guitar") == _slug(cid):
                del p["CustomInstruments"]["Guitar"]

        stage.each_profile(take, write=True)
        there.unlink()
    for what in ("guitar.json", "art.png", "artwork.png", "yarginst"):
        _file(cid, what).unlink(missing_ok=True)
