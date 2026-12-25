"""Stage characters (beta): a person's own 3D character, playing in YARG.

They upload a VRM 1.0 model (VRoid Studio makes them). This PC turns it into a YARG character file
by running the Unity editor unattended on a copy of YARG's source (yarg_unity/RockWizardConvert.cs),
and, when they ask, puts it into YARG Nightly and gives it to their YARG profile: whoever plays
guitar or bass, or sings, is then on stage as themselves. YARG can't swap the drummer or keys yet."""
import hashlib
import io
import json
import os
import queue
import re
import secrets
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

from . import gamescores, social

HOME = Path.home() / ".rockwizard_characters"
INDEX = HOME / "index.json"
MAX_BYTES = 80 * 1024 * 1024
NIGHTLY = gamescores.YARG_HOME / "nightly"  # only Nightly can swap guitarists and bassists so far
SCRIPT = Path(__file__).parent / "yarg_unity" / "RockWizardConvert.cs"
TIMEOUT = 45 * 60  # Unity's first open of YARG's project imports all of it
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_lock = threading.RLock()
UNITY = threading.Lock()  # Unity opens a project once
_queue: "queue.Queue[str]" = queue.Queue()
_worker: threading.Thread | None = None


def ident(name: str) -> str:
    return hashlib.sha1(social.key_of(name).encode()).hexdigest()[:16]


def _index() -> dict:
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _put(cid: str, **change) -> dict | None:
    """Change one record; with no changes given, drop it."""
    with _lock:
        all_ = _index()
        if change:
            all_[cid] = all_.get(cid, {}) | change
        else:
            all_.pop(cid, None)
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = INDEX.with_suffix(".tmp")
        tmp.write_text(json.dumps(all_, indent=2), encoding="utf-8")
        tmp.replace(INDEX)
        return all_.get(cid)


def record(name: str) -> dict | None:
    return _index().get(ident(name))


def thumb(name: str) -> Path:
    return HOME / f"{ident(name)}.jpg"


def read_vrm(data: bytes) -> tuple[str, bytes | None]:
    """(the model's own title, its picture if it carries one) from a VRM 1.0 file; ValueError in
    plain words for anything else, so nobody waits for Unity to find out."""
    try:
        if data[:4] != b"glTF":
            raise ValueError("That isn't a VRM file. In VRoid Studio use Export, then VRM.")
        size, kind = struct.unpack_from("<I4s", data, 12)
        if kind != b"JSON":
            raise ValueError("That VRM file is damaged.")
        doc = json.loads(data[20:20 + size])
        ext = doc.get("extensions") or {}
        if "VRMC_vrm" not in ext:
            if "VRM" in ext:
                raise ValueError("That is an old VRM 0.0 file. Export it again as VRM1.0.")
            raise ValueError("That file is a 3D model, but not a VRM character.")
        meta = ext["VRMC_vrm"].get("meta") or {}
        title, picture = str(meta.get("name") or "")[:60], None
        image = meta.get("thumbnailImage")
        if isinstance(image, int):
            view = doc["bufferViews"][doc["images"][image]["bufferView"]]
            start = 20 + size + 8 + view.get("byteOffset", 0)  # past the binary chunk's header
            picture = data[start:start + view["byteLength"]]
        return title, picture
    except (struct.error, KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("That VRM file is damaged.")


def _save_picture(cid: str, picture: bytes | None) -> bool:
    out = HOME / f"{cid}.jpg"
    out.unlink(missing_ok=True)
    if not picture:
        return False
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(picture))
        if img.width * img.height > 40_000_000:
            return False
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, (34, 30, 48))
        flat.paste(img, mask=img.getchannel("A"))
        flat.thumbnail((320, 320))
        flat.save(out, "JPEG", quality=88)
        return True
    except Exception:
        return False  # the character works without a picture


def tools(cfg: dict) -> tuple[Path, Path] | None:
    """(the Unity editor, YARG's source) on this PC, or None until both are set up."""
    unity, project = str(cfg.get("unity_exe") or ""), str(cfg.get("yarg_project") or "")
    if unity and project and Path(unity).is_file() and (Path(project) / "Assets").is_dir():
        return Path(unity), Path(project)
    return None


def model(name: str) -> Path:
    return HOME / f"{ident(name)}.vrm"


# "Create my character" is our own copy of VRM Avatar Maker (github.com/ffunch/vrm-avatar-maker), served
# to a frame that is walled off from the rest of RockWizard. The frame sends no cookies, so its address
# carries a key instead, new each time the app starts.
MAKER_KEY = secrets.token_urlsafe(16)


def maker_root(cfg: dict) -> Path | None:
    """The maker's web folder, when Settings points at one."""
    p = str(cfg.get("maker_dir") or "")
    return Path(p).resolve() if p and (Path(p) / "editor" / "index.html").is_file() else None


def add(name: str, data: bytes, cfg: dict, shot: bytes | None = None) -> dict:
    """Keep someone's new model and line it up to be converted."""
    title, picture = read_vrm(data)
    picture = shot or picture  # the maker's files carry none, so the app sends a snapshot
    cid = ident(name)
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / f"{cid}.vrm").write_bytes(data)
    rec = _put(cid, name=name, title=title, added=int(time.time() * 1000), state="queued", error="",
               picture=_save_picture(cid, picture))
    _start(cfg, cid)
    return rec


def _start(cfg: dict, cid: str) -> None:
    global _worker
    _queue.put(cid)
    with _lock:
        if _worker is None:
            _worker = threading.Thread(target=_work, args=(cfg,), daemon=True)
            _worker.start()


def resume(cfg: dict) -> None:
    """Pick up what was waiting or half done when the app last stopped."""
    for cid, rec in _index().items():
        if rec.get("state") in ("queued", "converting"):
            _start(cfg, cid)


def _work(cfg: dict) -> None:
    while True:
        cid = _queue.get()  # one at a time: Unity opens a project once
        rec = _index().get(cid)
        if not rec or rec.get("state") not in ("queued", "converting"):
            continue
        try:
            _convert(cfg, cid, rec)
        except Exception as e:  # shown on their profile; the worker carries on
            if (_index().get(cid) or {}).get("added") == rec["added"]:
                _put(cid, state="failed", error=str(e)[:300])


def unity(cfg: dict, script: Path, method: str, log_name: str, *args: str) -> None:
    """Run one of yarg_unity's scripts in YARG's project; RuntimeError says why it didn't work."""
    found = tools(cfg)
    if not found:
        raise RuntimeError("This PC isn't set up to convert for YARG yet (Settings).")
    exe, project = found
    with UNITY:
        editor = project / "Assets" / "Editor"
        editor.mkdir(parents=True, exist_ok=True)
        shutil.copy(script, editor / script.name)
        # Unity's scratch files and downloads stay beside the project, off the system drive if it is
        cache = project.parent / "cache"
        for sub in ("tmp", "upm"):
            (cache / sub).mkdir(parents=True, exist_ok=True)
        env = os.environ | {"TEMP": str(cache / "tmp"), "TMP": str(cache / "tmp"), "UPM_CACHE_ROOT": str(cache / "upm")}
        HOME.mkdir(parents=True, exist_ok=True)
        log = HOME / log_name
        log.unlink(missing_ok=True)
        try:
            run = subprocess.run([str(exe), "-batchmode", "-quit", "-projectPath", str(project), "-executeMethod",
                                  method, "-logFile", str(log), *args], env=env, timeout=TIMEOUT, creationflags=QUIET)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Unity took too long and was stopped.")
        if run.returncode:
            try:
                said = re.findall(r"\[RockWizard\] failed: [\w.]+: (.+)", log.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                said = []
            raise RuntimeError(said[-1] if said else "Unity couldn't convert it. Is YARG's project open in Unity already?")


def _convert(cfg: dict, cid: str, rec: dict) -> None:
    _put(cid, state="converting", error="")
    out = HOME / f"{cid}.new.yargchar"
    out.unlink(missing_ok=True)
    unity(cfg, SCRIPT, "RockWizardConvert.Run", "convert.log",
          "-vrm", str(HOME / f"{cid}.vrm"), "-out", str(out), "-charName", rec["name"])
    if not out.is_file():
        raise RuntimeError("Unity couldn't convert it.")
    if (_index().get(cid) or {}).get("added") == rec["added"]:  # not replaced or removed meanwhile
        out.replace(HOME / f"{cid}.yargchar")
        _put(cid, state="ready", error="")
    else:
        out.unlink(missing_ok=True)


# ---------- putting it in the game ----------
def yarg_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq YARG.exe", "/NH"], capture_output=True, text=True,
                             timeout=15, creationflags=QUIET).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "yarg.exe" in out.lower()


def _profiles_file() -> Path:
    return NIGHTLY / "profiles" / "profiles.json"


def profiles() -> list[dict]:
    """YARG Nightly's profiles, bots left out: [{"id", "name", "character"}]."""
    try:
        listed = json.loads(_profiles_file().read_text(encoding="utf-8-sig"))
        return [{"id": p["Id"], "name": p.get("Name") or "", "character": p.get("CustomCharacter") or ""}
                for p in listed if p.get("Id") and not p.get("IsBot")]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def _in_game(cid: str) -> Path:
    return NIGHTLY / "custom" / "characters" / f"rockwizard-{cid}.yargchar"


def each_profile(change, write: bool = False) -> None:
    """Show every YARG Nightly profile to `change`; with `write`, keep what it altered. YARG rewrites
    the file when it quits, so it must be closed before writing."""
    file = _profiles_file()
    try:
        listed = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        if write:
            raise
        return
    for p in listed:
        change(p)
    if write:
        backup = file.with_name(file.name + ".before-rockwizard")
        if not backup.exists():
            shutil.copy(file, backup)
        tmp = file.with_name(file.name + ".rockwizard-tmp")
        tmp.write_text(json.dumps(listed, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(file)


def _assign(ids: set, value: str | None, only_if: str | None = None) -> None:
    """Set CustomCharacter on these profiles."""
    def change(p):
        if p.get("Id") in ids and (only_if is None or p.get("CustomCharacter") == only_if):
            p["CustomCharacter"] = value

    each_profile(change, write=True)


def installed(name: str, ids: set) -> bool:
    """The newest conversion is in the game and every one of their profiles wears it."""
    cid = ident(name)
    made, there = HOME / f"{cid}.yargchar", _in_game(cid)
    if not ids or not made.is_file() or not there.is_file() or made.stat().st_size != there.stat().st_size \
            or int(made.stat().st_mtime) != int(there.stat().st_mtime):
        return False
    return all(p["character"] == f"file:{there}" for p in profiles() if p["id"] in ids)


def install(name: str, ids: set) -> None:
    rec, cid = record(name), ident(name)
    if not rec or rec.get("state") != "ready":
        raise ValueError("The character isn't ready yet.")
    if not ids:
        raise ValueError("No YARG Nightly profile is yours yet. Make one with your name, or link it in Settings.")
    if yarg_running():
        raise ValueError("Close YARG first, then press this again.")
    there = _in_game(cid)
    there.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HOME / f"{cid}.yargchar", there)
    _assign(ids, f"file:{there}")


def remove(name: str) -> None:
    """Forget someone's character, and take it off their YARG profiles."""
    cid = ident(name)
    there = _in_game(cid)
    if there.is_file():
        if yarg_running():
            raise ValueError("Close YARG first, then remove it.")
        _assign({p["id"] for p in profiles()}, None, only_if=f"file:{there}")
        there.unlink()
    for ext in ("vrm", "yargchar", "jpg"):
        (HOME / f"{cid}.{ext}").unlink(missing_ok=True)
    _put(cid)
