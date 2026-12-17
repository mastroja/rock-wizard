"""Make the files of a RockWizard release, for the app's updater (chc/updater.py).

    .venv/Scripts/python installer/release.py --version 0.3.0 [--notes notes.md] [--min-installer 0.3.0]
                                              [--installer] [--publish]

Writes installer/out/release-<version>/ with
  app-<version>.zip             the code: every tracked file the installer ships, no models or tools
  <model>.<sha8>.pt             only the models that changed since the latest published release
  update.json                   what the app reads: version, the code zip's sha256, every model's sha1, size and URL
                                (an unchanged model points at the earlier release's file), and a fingerprint of the
                                package list: an update can't install packages, so a release that changes the list
                                reaches people as the full installer instead
  RockWizard-Setup-<version>.exe  with --installer (a fresh install: new people, or when the tools changed)
It writes VERSION (commit it with the code) and refuses to run with uncommitted changes to tracked files, so
the zip is exactly what the tag says. With --publish it also runs `gh release create`; without it, it prints that
command, so nothing goes out until you say.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "installer"))
import build  # noqa: E402
from chc import updater  # noqa: E402


def sha(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dirty() -> list:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout
    return [ln for ln in out.splitlines() if ln[3:].strip() != "VERSION"]


def previous() -> dict:
    """update.json of the latest published release ({} if there is none yet, or no network)."""
    try:
        return updater._manifest({})[1]
    except Exception as e:
        print(f"(couldn't read the latest release: {type(e).__name__}; every model is treated as new)")
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--notes", help="a markdown file for the release page")
    ap.add_argument("--min-installer", default="0", help="oldest installer version this code still runs on")
    ap.add_argument("--installer", action="store_true", help="also build the full installer")
    ap.add_argument("--publish", action="store_true", help="create the GitHub release (needs gh signed in)")
    ap.add_argument("--allow-dirty", action="store_true")
    a = ap.parse_args()
    v = a.version.lstrip("v")
    if a.installer is False and a.publish:
        print("note: publishing without --installer: the release page won't have a Setup.exe for new people")
    if dirty() and not a.allow_dirty:
        print("These tracked files have uncommitted changes (commit them first, so the zip matches the tag):")
        print("\n".join("  " + ln for ln in dirty()))
        return 1
    (ROOT / "VERSION").write_text(v + "\n", encoding="utf-8")

    out = ROOT / "installer" / "out" / f"release-{v}"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*"):
        f.unlink()

    lock = build.lock_file()
    zpath = out / f"app-{v}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        n = 0
        for f in build.tracked():
            if f.parts[0] in updater.PROTECT or f.as_posix() == "VERSION":  # VERSION is written below, once
                continue
            z.write(ROOT / f, f.as_posix())
            n += 1
        z.writestr("VERSION", v + "\n")
        n += 1
    print(f"{zpath.name}: {n} files, {zpath.stat().st_size / 1e6:.1f} MB")

    prev = (previous().get("models") or {})
    models, upload = {}, []
    for p in sorted((ROOT / "models").glob("*.pt")):
        h1 = sha(p, "sha1")
        old = prev.get(p.name)
        if old and old.get("sha1") == h1 and old.get("url"):
            models[p.name] = old  # unchanged: the earlier release's file
            continue
        asset = f"{p.stem}.{h1[:8]}.pt"
        (out / asset).write_bytes(p.read_bytes())
        models[p.name] = {"sha1": h1, "size": p.stat().st_size, "url": f"{updater.DOWNLOADS}v{v}/{asset}"}
        upload.append(asset)
    print(f"models: {len(upload)} new ({', '.join(upload) or 'none'}), {len(models) - len(upload)} unchanged")

    man = {"version": v, "min_installer": a.min_installer, "lock_sha": sha(lock, "sha256"),
           "code": {"asset": zpath.name, "sha256": sha(zpath, "sha256"), "size": zpath.stat().st_size},
           "models": models}
    (out / "update.json").write_text(json.dumps(man, indent=1), encoding="utf-8")

    files = [zpath, out / "update.json"] + [out / u for u in upload]
    if a.installer:
        subprocess.run([sys.executable, str(ROOT / "installer" / "build.py"), "--version", v], check=True)
        exe = ROOT / "installer" / "out" / f"RockWizard-Setup-{v}.exe"
        files.append(exe)
    cmd = ["gh", "release", "create", f"v{v}", *map(str, files), "--repo", updater.REPO, "--title", f"RockWizard {v}"]
    cmd += ["--notes-file", a.notes] if a.notes else ["--generate-notes"]
    if a.publish:
        subprocess.run(cmd, check=True)
    else:
        print("\nNot published. To publish: commit VERSION, tag, and run\n  " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    return 0


if __name__ == "__main__":
    sys.exit(main())
