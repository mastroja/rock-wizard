"""Updating RockWizard from its GitHub releases (github.com/mastroja/rock-wizard).

Each release carries, besides the full installer:
  update.json         what's in it: the version, the oldest installer whose tools (Python, PyTorch,
                      packages) it still runs on, a zip of the app's code, and each model file with
                      its sha1 and where to get it
  app-<version>.zip   the code (Python and web files), no models, no tools
  <model>.<sha8>.pt   a model file, only when it changed since an earlier release

The app checks the latest release now and then (once a day at most, only the release's name and
file list are fetched, and it can be switched off in Settings). An update downloads only what
changed: new model files, and the code zip. Everything is checked (sha1/sha256, that the code
compiles) and put in .update/ first. Nothing in the running app is touched until the server
starts again: finish_pending(), run by rockwizard_server.pyw before it loads any RockWizard
code, swaps the new files in, keeps the old ones in .update/backup/, and puts the old ones back
if anything goes wrong. A development copy (a git checkout) never updates itself.

Only the standard library, so the launcher can use it before anything else loads.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = "mastroja/rock-wizard"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = Path.home() / ".rockwizard_update.json"
WORK = ROOT / ".update"
# what an update never touches: the tools the installer made, models (handled one by one), and the user's own data
PROTECT = {".venv", "python", ".python314", ".install", "logs", "data", "models", ".update", ".git", "__pycache__"}
MODEL_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.pt$")
CODE_MAX = 400 * 1024 * 1024  # what a code zip may unpack to
_lock = threading.RLock()
_progress = {"phase": "", "done": 0, "total": 0, "error": ""}
_sha_cache: dict = {}


# ---------- what's installed ----------
def _read(name: str) -> str:
    try:
        return (ROOT / name).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def version() -> str:
    return _read("VERSION") or "0.0.0"


def installer_version() -> str:
    """The installer this copy was set up by ("" for a development copy): it made the tools in .venv."""
    return _read(".installer_version")


def tools_sha() -> str:
    """Fingerprint of the package list this copy's tools were installed from ("" if unknown). A release made
    with a different list needs the full installer, because an update can't install packages."""
    try:
        return hashlib.sha256((ROOT / "installer" / "requirements.lock.txt").read_bytes()).hexdigest()
    except OSError:
        return ""


def is_dev() -> bool:
    return (ROOT / ".git").exists()


def parse(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", str(v).split("-")[0])[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


# ---------- the saved result of the last look ----------
def _load() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    with _lock:
        try:
            tmp = STATE_FILE.with_suffix(".part")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            tmp.replace(STATE_FILE)
        except OSError:
            pass


def _update_saved(**kw) -> None:
    with _lock:
        d = _load()
        d.update(kw)
        _save(d)


def state() -> dict:
    """What the app shows: the version, whether there's a newer one, what it would download, how an
    update in progress is going."""
    d = _load()
    cur, latest = version(), d.get("latest", "")
    available = bool(latest) and parse(latest) > parse(cur)
    inst = installer_version()
    lock = tools_sha()
    needs = available and (not d.get("has_manifest") or (bool(inst) and parse(inst) < parse(d.get("min_installer", "0")))
                           or bool(lock and d.get("lock_sha") and lock != d["lock_sha"]))
    with _lock:
        prog = dict(_progress)
    return {"current": cur, "dev": is_dev(), "latest": latest, "available": available, "needs_installer": bool(needs),
            "notes": d.get("notes", ""), "page": d.get("page", ""), "setup_url": d.get("setup_url", ""),
            "download": d.get("download", 0) if available else 0, "checked": d.get("checked", 0),
            "check_error": d.get("check_error", ""), "applied": d.get("applied", ""), "last_error": d.get("last_error", ""),
            "progress": prog}


# ---------- looking ----------
def _get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "RockWizard", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _sha1_of(path: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return ""
    key = (str(path), st.st_size, st.st_mtime)
    if key not in _sha_cache:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _sha_cache[key] = h.hexdigest()
    return _sha_cache[key]


def _allowed(url: str, cfg: dict) -> bool:
    base = (cfg or {}).get("update_downloads") or DOWNLOADS  # the second is for testing against a stand-in
    return str(url).startswith(base)


def _manifest(cfg: dict) -> tuple[dict, dict]:
    """(release, update.json) of the latest release; update.json is {} for a release without one."""
    rel = json.loads(_get((cfg or {}).get("update_api") or API))
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    man = {}
    if "update.json" in assets and _allowed(assets["update.json"], cfg):
        man = json.loads(_get(assets["update.json"]))
    rel["_assets"] = assets
    return rel, man


def _plan(man: dict) -> list:
    """The model files this PC doesn't have yet (or has a different version of): [(name, info)]."""
    out = []
    for name, m in (man.get("models") or {}).items():
        if not MODEL_NAME.match(name) or not isinstance(m, dict) or not re.fullmatch(r"[0-9a-f]{40}", str(m.get("sha1", ""))):
            continue
        if _sha1_of(ROOT / "models" / name) != m["sha1"]:
            out.append((name, m))
    return out


def check(cfg: dict | None = None) -> dict:
    """Look at the latest release and remember what it offers. Never raises: a problem is in check_error."""
    cfg = cfg or {}
    try:
        rel, man = _manifest(cfg)
        setup = next((u for n, u in rel["_assets"].items() if n.startswith("RockWizard-Setup-") and n.endswith(".exe")), "")
        code = man.get("code") or {}
        plan = _plan(man)
        size = sum(int(m.get("size", 0)) for _, m in plan) + int(code.get("size", 0))
        _update_saved(latest=str(rel.get("tag_name", "")).lstrip("v"), page=rel.get("html_url", ""), setup_url=setup,
                      notes=str(rel.get("body") or "")[:3000], has_manifest=bool(man), min_installer=str(man.get("min_installer", "0")), lock_sha=str(man.get("lock_sha", "")),
                      download=size, checked=time.time(), check_error="")
    except Exception as e:
        _update_saved(checked=time.time(), check_error=f"Couldn't look for updates ({type(e).__name__}). Check the internet connection.")
    return state()


# ---------- downloading and staging ----------
def _set(**kw) -> None:
    with _lock:
        _progress.update(kw)


def _download(url: str, dest: Path, algo: str, want: str, cfg: dict) -> None:
    if not _allowed(url, cfg):
        raise RuntimeError("That download isn't from the RockWizard releases")
    h = hashlib.new(algo)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "RockWizard"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            with _lock:
                _progress["done"] += len(chunk)
    if h.hexdigest() != want:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name} didn't download correctly (the check didn't match)")


def _unzip(zpath: Path, into: Path) -> list:
    """Unpack the code zip into `into`, refusing anything that would land outside it or in a protected place."""
    files, total = [], 0
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = Path(info.filename)
            if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                raise RuntimeError("The update has a file in a place it shouldn't")
            if rel.parts[0] in PROTECT or rel.parts[:2] == ("tools", "sepenv"):
                continue
            total += info.file_size
            if total > CODE_MAX:
                raise RuntimeError("The update is bigger than expected")
            dst = into / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
            if rel.as_posix() not in files:  # a name twice in a zip: the later one wins, but it's one file
                files.append(rel.as_posix())
    return files


def _compiles(root: Path) -> None:
    for f in root.rglob("*.py"):
        try:
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except (SyntaxError, ValueError) as e:
            raise RuntimeError(f"The update has a broken file ({f.name}): not installing it")
    for f in root.rglob("*.pyw"):
        compile(f.read_text(encoding="utf-8"), str(f), "exec")


def start_apply(cfg: dict, on_ready) -> str:
    """Begin an update in the background. Returns "" when it started, or why it didn't. on_ready() is
    called once everything is downloaded and checked: it should restart the server."""
    if is_dev():
        return "This is a development copy: update it with git"
    st = state()
    if not st["available"]:
        return "You're up to date"
    if st["needs_installer"]:
        return "This update needs the full installer"
    with _lock:
        if _progress["phase"] in ("downloading", "checking", "restarting"):
            return "An update is already running"
        _progress.update(phase="downloading", done=0, total=0, error="")
    threading.Thread(target=_apply, args=(cfg, on_ready), daemon=True, name="update").start()
    return ""


def _apply(cfg: dict, on_ready) -> None:
    try:
        rel, man = _manifest(cfg)
        code = man.get("code") or {}
        plan = _plan(man)
        need = sum(int(m.get("size", 0)) for _, m in plan) + int(code.get("size", 0))
        if shutil.disk_usage(ROOT).free < need * 2 + 300 * 1024 * 1024:
            raise RuntimeError("There isn't enough free disk space for the update")
        _set(total=need)
        if WORK.exists():
            shutil.rmtree(WORK, ignore_errors=True)
        (WORK / "models").mkdir(parents=True)
        for name, m in plan:
            _download(m["url"], WORK / "models" / name, "sha1", m["sha1"], cfg)
        files = []
        if code:
            asset = rel["_assets"].get(code.get("asset", ""))
            if not asset or not re.fullmatch(r"[0-9a-f]{64}", str(code.get("sha256", ""))):
                raise RuntimeError("The release has no code file")
            _download(asset, WORK / "app.zip", "sha256", code["sha256"], cfg)
            _set(phase="checking")
            files = _unzip(WORK / "app.zip", WORK / "code")
            _compiles(WORK / "code")
            (WORK / "app.zip").unlink(missing_ok=True)
        ready = {"from": version(), "to": str(rel.get("tag_name", "")).lstrip("v"), "models": [n for n, _ in plan],
                 "code": files, "time": time.time()}
        tmp = WORK / "READY.part"
        tmp.write_text(json.dumps(ready), encoding="utf-8")
        tmp.replace(WORK / "READY.json")  # last: its existence says everything above is complete
        _set(phase="restarting")
        on_ready()
    except Exception as e:
        shutil.rmtree(WORK, ignore_errors=True)
        _set(phase="failed", error=str(e) or type(e).__name__)
        _update_saved(last_error=str(e) or type(e).__name__)


# ---------- putting it in, when the server starts ----------
def _restore(listing: list) -> None:
    """Put back files from .update/backup/: listing is [(dest, backup copy or None)], newest change last."""
    for dst, bak in reversed(listing):
        try:
            if bak is not None and Path(bak).exists():
                shutil.copy2(bak, dst)
            elif bak is None:
                Path(dst).unlink(missing_ok=True)
        except OSError:
            pass


def confirm() -> None:
    """The server calls this once it has been up for a few seconds: the update works, so it can't be rolled back."""
    trial = WORK / "TRIAL.json"
    if trial.exists():
        trial.unlink(missing_ok=True)
        _update_saved(last_error="")


def finish_pending() -> str:
    """Called by the launcher before any RockWizard code loads. If the last update never got going (its trial
    wasn't confirmed), put the old files back. Then, if a complete update is staged, swap it in (old files to
    .update/backup/, put back if anything fails). Returns a line for the log ("" if none)."""
    trial = WORK / "TRIAL.json"
    if trial.exists():
        try:
            t = json.loads(trial.read_text(encoding="utf-8"))
            _restore([(ROOT / f["file"], WORK / f["backup"] if f.get("backup") else None) for f in t.get("files", [])])
        except (OSError, ValueError):
            pass
        trial.unlink(missing_ok=True)
        _update_saved(last_error="The last update didn't start properly, so the old version is back.")
        return "last update never started: old version restored"
    ready_file = WORK / "READY.json"
    if not ready_file.exists():
        return ""
    backup = WORK / "backup"
    done: list = []   # (dest, backup copy or None): to undo
    try:
        ready = json.loads(ready_file.read_text(encoding="utf-8"))
        shutil.rmtree(backup, ignore_errors=True)
        moves = [(WORK / "models" / n, ROOT / "models" / n, backup / "models" / n) for n in ready.get("models", [])]
        moves += [(WORK / "code" / r, ROOT / r, backup / "code" / r) for r in ready.get("code", [])]
        for src, dst, bak in moves:
            if not src.is_file():
                raise RuntimeError(f"staged file missing: {src.name}")
            had = dst.exists()
            if had:
                bak.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, bak)
            done.append((dst, bak if had else None))
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".new")
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        for d in ("models", "code"):
            shutil.rmtree(WORK / d, ignore_errors=True)
        # until the new version has run for a few seconds, remember how to undo it
        (WORK / "TRIAL.json").write_text(json.dumps({"files": [{"file": d.relative_to(ROOT).as_posix(),
                                                                "backup": b.relative_to(WORK).as_posix() if b else ""} for d, b in done]}), encoding="utf-8")
        ready_file.unlink(missing_ok=True)
        _update_saved(applied=ready.get("to", ""), applied_at=time.time(), last_error="")
        return f"updated {ready.get('from')} -> {ready.get('to')}: {len(ready.get('models', []))} models, {len(ready.get('code', []))} code files"
    except Exception as e:
        _restore(done)
        shutil.rmtree(WORK / "models", ignore_errors=True)
        shutil.rmtree(WORK / "code", ignore_errors=True)
        ready_file.unlink(missing_ok=True)
        _update_saved(last_error=f"The last update couldn't be put in ({e}); the old version is back.")
        return f"update failed, old version restored: {e}"


# ---------- restarting ----------
def relaunch(port: int) -> None:
    """Start the server again once this one has let go of its port. Detached, so it outlives this process."""
    code = ("import socket,subprocess,sys,time\n"
            "for _ in range(120):\n"
            "    s=socket.socket(); s.settimeout(0.3)\n"
            f"    if s.connect_ex(('127.0.0.1',{int(port)}))!=0: break\n"
            "    time.sleep(0.3)\n"
            f"subprocess.Popen([{sys.executable!r},{str(ROOT / 'rockwizard_server.pyw')!r}],cwd={str(ROOT)!r},"
            "creationflags=0x08000000|0x00000008|0x00000200,close_fds=True)\n")
    subprocess.Popen([sys.executable, "-c", code], cwd=str(ROOT), close_fds=True,
                     creationflags=0x08000000 | 0x00000008 | 0x00000200)
