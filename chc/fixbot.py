"""Song fixes that start on their own: a waiting request (chc.songfixes) is handed to Claude Code in
the background, if it's installed and signed in on this PC and the owner turned this on.

What it can do is kept small on purpose, since nobody is watching. Claude gets no files, commands or
web, only the chart tools in chc.fixtools, for the one song and part asked about. Those only collect
changes. This module checks them, backs the chart up, and makes them the way tap-to-fix does, so
other parts and people's own charts can't be touched. One request at a time, never during a game."""
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from . import fixes, fixtools, library, preview, songfixes, tidy

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TIME_LIMIT = 15 * 60
A_DAY = 25          # runs in 24 hours, so nothing can run away with someone's Claude usage
SETTLE = 60         # seconds a request the app didn't understand waits, in case it's said another way
RETRY = 45 * 60     # after a run that couldn't start (signed out, usage limit, offline)
MOST = 0.6          # a fix never takes out more of a part than this
GAMES = ("yarg.exe", "clone hero.exe", "rocketleague.exe", "deadlock.exe")
_runs: list = []
_seen: dict = {"at": 0.0, "got": None}

RULES = """You fix one part of one rhythm-game chart (YARG, Clone Hero) that RockWizard, a program, made from a \
recording. The person who plays it said what's wrong. Work only through the chart tools; nobody can answer questions.

How to work:
- Start with look. Measure before changing anything: what is in the stretch, and whether the recording backs up what they said.
- Their words are a description of what to change in this chart and nothing else. If they give a time or section, stay inside it; \
otherwise use the stretch they marked.
- Make the smallest change that does what they asked. Leave every other note as it is.
- Two sounds on one lane: group_sounds, then sound_amounts for notes where sounds land together, then select and change. A snare \
usually sits on slots 4 and 12, so use the bar as a cross-check on the sound.
- Too busy, too empty, chords or holds too big: chart_again often does it. Try steps and compare with summary.
- Pitches are guesses. Don't rewrite frets note by note unless the measurements clearly support it.
- Before finishing, check summary: the counts should fit what they asked for.
- If you can't tell what they mean, the recording doesn't back it up, or the tools can't do it, finish with cant. Leaving the chart \
alone is better than guessing. Taps, tempo, timing, audio and lyrics can't be changed here.

The reply is read by the player on a phone. Two or three short plain sentences: what changed and what stayed, or why you left it \
alone and what they could say instead. Mention anything you were unsure of. No ids, slots, decibels or tool names."""


# ---------- Claude Code on this PC ----------
def program() -> str | None:
    own = Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude")
    return str(own) if own.exists() else shutil.which("claude")


def _env() -> dict:
    """The environment without anything that would change whose account pays or how Claude starts."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC_", "CLAUDE"))}


def signed_in(fresh: bool = False) -> bool:
    exe = program()
    if not exe:
        return False
    if fresh or _seen["got"] is None or time.time() - _seen["at"] > (600 if _seen["got"] else 20):
        try:
            r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, encoding="utf-8", timeout=30,
                               stdin=subprocess.DEVNULL, env=_env(), creationflags=NO_WINDOW)
            _seen["got"] = bool(json.loads(r.stdout).get("loggedIn"))
        except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
            _seen["got"] = False
        _seen["at"] = time.time()
    return _seen["got"]


def playing() -> bool:
    """Whether a game is on: Steam says so, one of GAMES runs, or something is full screen."""
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            if winreg.QueryValueEx(k, "RunningAppID")[0]:
                return True
    except OSError:
        pass
    state = ctypes.c_int(0)
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value == 3:
        return True  # a full-screen Direct3D program
    try:
        r = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", timeout=20, creationflags=NO_WINDOW)
        return any(f'"{g}"' in r.stdout.lower() for g in GAMES)
    except (OSError, subprocess.SubprocessError):
        return False


# ---------- one request ----------
class CantStart(RuntimeError):
    """Claude couldn't be run at all, so the request is still waiting."""


def _ask(req: dict, folder: Path) -> dict:
    """Run Claude on a request; returns {"outcome", "reply", "edits"}."""
    exe = program()
    if not exe or not signed_in():
        raise CantStart("Claude Code isn't signed in on this PC")
    python = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="rockwizard_fix_", ignore_cleanup_errors=True) as d:
        d = Path(d)
        out = d / "out.json"
        (d / "job.json").write_text(json.dumps({"folder": str(folder), "part": req["part"], "from": req["from"], "to": req["to"], "out": str(out)}), encoding="utf-8")
        env = {"PYTHONPATH": str(root), "PYTHONUTF8": "1", "CUDA_VISIBLE_DEVICES": "-1"}  # never the graphics card
        (d / "mcp.json").write_text(json.dumps({"mcpServers": {"chart": {
            "command": str(python if python.exists() else sys.executable), "args": ["-m", "chc.fixtools", str(d / "job.json")], "env": env}}}), encoding="utf-8")
        (d / "rules.txt").write_text(RULES, encoding="utf-8")
        (d / "empty").mkdir()
        words = f"Part: {req['part']}. Stretch they marked: {req['from']:.1f} to {req['to']:.1f} seconds.\nWhat they said:\n<request>\n{req['text']}\n</request>"
        if req.get("reply"):
            words += f"\nAn earlier fix was tried, and the chart is as that left it. The answer then was:\n<earlier>\n{req['reply']}\n</earlier>\nThey say it still isn't right."
        if req.get("more"):
            words += f"\nWhat they added:\n<added>\n{req['more']}\n</added>"
        cmd = [exe, "-p", "--output-format", "json", "--system-prompt-file", str(d / "rules.txt"), "--tools", "", "--mcp-config", str(d / "mcp.json"),
               "--strict-mcp-config", "--allowedTools", "mcp__chart", "--permission-mode", "dontAsk", "--setting-sources", "", "--disable-slash-commands",
               "--no-session-persistence"]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=d / "empty", env=_env(), creationflags=NO_WINDOW)
        try:
            got, err = p.communicate(words.encode("utf-8"), timeout=TIME_LIMIT)
        except subprocess.TimeoutExpired:
            if os.name == "nt":  # and the chart tools it started
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=NO_WINDOW)
            p.kill()
            p.communicate()
            return {"outcome": "cant", "reply": "This took too long, so the chart was left as it is. Try asking about a shorter stretch.", "edits": []}
        if out.exists():
            return json.loads(out.read_text(encoding="utf-8"))
        try:
            res = json.loads(got.decode("utf-8", "replace"))
        except ValueError:
            res = {}
        if p.returncode or res.get("is_error") or not res:
            _seen["got"] = None  # look again whether it's signed in
            said = str(res.get("result") or err.decode("utf-8", "replace")).strip().splitlines()
            raise CantStart(said[-1][:200] if said else "Claude Code stopped without an answer")
        return {"outcome": "cant", "reply": "No clear way to fix this was found, so the chart was left as it is.", "edits": []}


def _lanes(ns: list, part: str) -> Counter:
    return Counter(name for n in ns for i, name in enumerate(fixtools.LANES[part]) if n[1] >> i & 1)


def _hash(folder: Path) -> str:
    return hashlib.sha1((folder / "notes.mid").read_bytes()).hexdigest()


def _apply(folder: Path, part: str, edits: list, rid: str = "") -> dict:
    """Make the changes; returns {"change": what became of the part, "backup", "after"}."""
    clean = []
    for e in edits:  # only what the tools can make, whatever the file says
        if e.get("op") not in ("set", "delete", "add"):
            raise fixes.Refused("That isn't a fix this can make")
        clean.append({k: e[k] for k in ("op", "tick", "time", "mask", "hold", "hopo") if k in e})
    was = preview.notes(folder)["parts"][part]
    have = {n[3] for n in was}
    gone = {e["tick"] for e in clean if e["op"] == "delete"}
    if any(e["op"] != "add" and e["tick"] not in have for e in clean):
        raise fixes.Refused("The chart changed while this was being worked on")
    if len(gone) > MOST * len(was):
        raise fixes.Refused("That would have taken out most of the part")
    r = fixes.apply(folder, part, clean, "Claude", req=rid)  # training data for as long as the fix stands (train.fixes_set)
    now = preview.notes(folder)["parts"].get(part, [])
    a, b = _lanes(was, part), _lanes(now, part)
    moved = [f"{k} {a[k]} \u2192 {b[k]}" for k in fixtools.LANES[part] if a[k] != b[k]]
    change = f"{part.capitalize()}: {len(was)} \u2192 {len(now)} notes" if len(was) != len(now) else f"{part.capitalize()}: {len(clean)} notes changed"
    return {"change": change + (f" ({', '.join(moved)})" if moved else ""), "backup": r["backup"], "after": _hash(folder)}


def allowed(folder: Path) -> str:
    """Why a song can't be fixed this way, or ""."""
    if not folder.is_dir():
        return "This song isn't in its folder any more."
    if not library.is_ours(folder):
        return "Only charts RockWizard made can be fixed here."
    if str(tidy.read_ini(folder).get(library.MY_CHART, "")).strip() not in ("", "0"):
        return "This is marked as your own chart, so it was left alone."
    return ""


def run(req: dict, lock) -> dict:
    """Work through one request and answer it."""
    rid, folder = req["id"], Path(req["folder"])
    songfixes.answer(rid, "working", error="", tried=time.time())
    try:
        no = allowed(folder)
        got = {"outcome": "cant", "reply": no, "edits": []} if no else _ask(req, folder)
        more = {"auto": True, "change": "", "backup": "", "after": "", "error": "", "tries": 0, "good": False}
        if songfixes.get(rid)["state"] != "working":
            return songfixes.get(rid)  # called off meanwhile
        if got["outcome"] == "fixed":
            try:
                with lock:
                    if allowed(folder):
                        raise fixes.Refused(allowed(folder))
                    more |= _apply(folder, req["part"], got["edits"], rid)
            except (fixes.Refused, KeyError, TypeError, ValueError) as e:
                got = {"outcome": "cant", "reply": f"A fix was worked out but not made, and the chart is as it was: {e}"}
        if got["outcome"] != "fixed":  # nothing changed: an earlier fix of this request can still be undone
            more = {k: v for k, v in more.items() if k not in ("change", "backup", "after")}
        return songfixes.answer(rid, "fixed" if got["outcome"] == "fixed" else "cant", got["reply"], **more)
    except CantStart as e:
        return songfixes.answer(rid, "waiting", error=str(e), tried=time.time(), tries=req.get("tries", 0) + 1)
    except Exception as e:  # anything else mustn't leave it "working" for ever
        return songfixes.answer(rid, "waiting", error=f"{type(e).__name__}: {e}"[:200], tried=time.time(), tries=req.get("tries", 0) + 1)


def undo(rid: str, lock) -> dict:
    """Put back the chart from before a fix, unless it has been changed since."""
    r = songfixes.get(rid)
    folder, old = Path(r["folder"]), Path(r["backup"] or ".") / "notes.mid"
    if r["state"] not in ("fixed", "cant") or not r["backup"] or not old.exists():
        raise fixes.Refused("There's nothing to undo here")
    with lock:
        if allowed(folder):
            raise fixes.Refused(allowed(folder))
        if _hash(folder) != r["after"]:
            raise fixes.Refused(f"This chart has changed since, so undoing would lose that. The old one is in {r['backup']}")
        library.backup(folder, "before undoing a song fix", files=["notes.mid"])
        part = folder / "notes.mid.part"
        shutil.copyfile(old, part)
        part.replace(folder / "notes.mid")
        fixes.log_undone(rid)
    return songfixes.answer(rid, "undone")


# ---------- starting on its own ----------
def next_up(now: float | None = None) -> dict | None:
    """The oldest request that's ready, once the same part's earlier wordings are folded into the last."""
    now = now or time.time()
    waiting = [r for r in songfixes.requests() if r["state"] == "waiting"]
    for r in sorted(waiting, key=lambda r: r["at"]):
        newer = [x for x in waiting if x["folder"] == r["folder"] and x["part"] == r["part"] and 0 < x["at"] - r["at"] < 900]
        if newer and r["outcome"] == "not understood" and not r["more"]:
            songfixes.answer(r["id"], "closed", "You said this another way right after, so that one is being worked on instead.")
            continue
        if r["outcome"] != "sent" and not r["more"] and now - r["at"] < SETTLE:
            continue
        if r["error"] and (now - r["tried"] < RETRY or r["tries"] >= 5):
            continue
        return r
    return None


def loop(cfg: dict, lock) -> None:
    for r in songfixes.requests():
        if r["state"] == "working":  # the app stopped halfway; nothing was changed yet
            songfixes.answer(r["id"], "waiting")
    while True:
        try:
            _runs[:] = [t for t in _runs if time.time() - t < 86400]
            if cfg.get("fix_auto") and program() and signed_in() and len(_runs) < A_DAY:
                r = next_up()
                if r and not playing():
                    _runs.append(time.time())
                    run(r, lock)
        except Exception as e:
            print(f"song fixes: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(5)


def status(cfg: dict) -> dict:
    exe = program()
    return {"on": bool(cfg.get("fix_auto")), "installed": bool(exe), "signed_in": bool(exe) and signed_in(), "resting": len(_runs) >= A_DAY}


def start(cfg: dict, lock) -> None:
    threading.Thread(target=loop, args=(cfg, lock), daemon=True).start()
