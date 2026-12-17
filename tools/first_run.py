"""First-run setup, run by the installer (installer/install.ps1) and safe to run again.

    python tools/first_run.py --game yarg|clonehero|both|none

Finds YARG and Clone Hero on this PC and writes what it finds into ~/.rockwizard.json, where the app
keeps its settings. It only fills in what is empty: anything already set (by you, in Settings) stays.
For a game you picked, it also makes the song folders: Quickplay is what the game plays, Staging is
where new charts wait for you to check them. For Clone Hero, Quickplay goes inside its own songs
folder, so the game already finds it. Prints one JSON line saying what it did."""
import argparse
import json
import os
import string
import sys
from pathlib import Path

HOME = Path.home()
CONFIG = HOME / ".rockwizard.json"


def _newest(paths):
    paths = [p for p in paths if p.is_file()]
    return max(paths, key=lambda p: p.stat().st_mtime) if paths else None


def find_yarg() -> Path | None:
    """YARG.exe, from where the YARC Launcher says it keeps its installs."""
    roots = []
    for base in (os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")):
        f = Path(base) / "in.yarg.launcher" / "settings.json" if base else None
        try:
            loc = json.loads(f.read_text(encoding="utf-8")).get("downloadLocation") if f else None
        except (OSError, ValueError):
            loc = None
        if loc:
            roots.append(Path(loc))
    for r in roots:
        hit = _newest(list((r / "YARG Installs").glob("*/installation/YARG.exe")) + list(r.glob("**/installation/YARG.exe"))[:20])
        if hit:
            return hit
    return None


def find_clonehero() -> Path | None:
    """Clone Hero.exe in the usual places: next to where people unzip it, or in a Steam library."""
    drives = [Path(f"{d}:/") for d in string.ascii_uppercase if Path(f"{d}:/").exists()]
    spots = [HOME / "Clone Hero", HOME / "Documents" / "Clone Hero", HOME / "Desktop" / "Clone Hero",
             HOME / "Downloads" / "Clone Hero"]
    for d in drives:
        spots += [d / "Clone Hero", d / "Games" / "Clone Hero", d / "Program Files (x86)" / "Steam" / "steamapps" / "common" / "Clone Hero",
                  d / "SteamLibrary" / "steamapps" / "common" / "Clone Hero"]
    for s in spots:
        if (s / "Clone Hero.exe").is_file():
            return s / "Clone Hero.exe"
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", choices=["yarg", "clonehero", "both", "none"], default="none")
    a = ap.parse_args()
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    did = {"yarg": "", "clonehero": "", "folders": []}
    if a.game in ("yarg", "both") and not cfg.get("yarg_exe"):
        y = find_yarg()
        if y:
            cfg["yarg_exe"] = str(y)
            did["yarg"] = str(y)
    ch = None
    if a.game in ("clonehero", "both"):
        if cfg.get("clonehero_exe"):
            ch = Path(cfg["clonehero_exe"])
        else:
            ch = find_clonehero()
            if ch:
                cfg["clonehero_exe"] = str(ch)
                did["clonehero"] = str(ch)
    if a.game != "none":
        base = HOME / "Documents" / "RockWizard Songs"
        if not cfg.get("songs_dir"):
            cfg["songs_dir"] = str(base / "Staging")
            did["folders"].append(cfg["songs_dir"])
        if not cfg.get("live_dir"):
            cfg["live_dir"] = str(ch.parent / "songs" / "Quickplay") if ch else str(base / "Quickplay")
            did["folders"].append(cfg["live_dir"])
        for k in ("songs_dir", "live_dir"):
            try:
                Path(cfg[k]).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
    if did["yarg"] or did["clonehero"] or did["folders"]:
        CONFIG.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    print(json.dumps(did))
    return 0


if __name__ == "__main__":
    sys.exit(main())
