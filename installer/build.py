"""Build RockWizard-Setup.exe.

    .venv/Scripts/python installer/build.py [--version 0.1.0] [--no-compile]

1. Writes installer/requirements.lock.txt: the exact packages this PC's app runs on, minus PyTorch
   (install.ps1 picks the CUDA or CPU build) and basic-pitch (installed without its dependencies).
2. Stages the app into installer/stage/app: the tracked source files, the models the app itself
   ships (models/*.pt, about 70 MB), the helper scripts and install.ps1.
3. Compiles installer/RockWizard.iss with Inno Setup (https://jrsoftware.org/isdl.php) into
   installer/out/RockWizard-Setup-<version>.exe. Without Inno Setup it stops after staging.

The exe is about 70 MB; the multi-GB parts are downloaded by install.ps1 while it installs."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "installer"
STAGE = OUT / "stage" / "app"
SKIP_TOP = {"docs", "hub", "screenshots", "steam-art", "advanced", ".vscode", ".claude", "installer", "app.py"}
ISCC = [Path(p) for p in (r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe",
                          str(Path.home() / "AppData/Local/Programs/Inno Setup 6/ISCC.exe"))]


def lock_file() -> Path:
    out = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=True).stdout
    keep = []
    for line in out.splitlines():
        low = line.lower()
        if not line.strip() or low.startswith(("torch==", "torchaudio==", "basic-pitch", "-e ", "#")) or " @ " in line:
            continue
        keep.append(line.strip())
    p = OUT / "requirements.lock.txt"
    p.write_text("# Made by installer/build.py from the working app's environment. PyTorch and basic-pitch are installed by install.ps1.\n"
                 + "\n".join(keep) + "\n", encoding="utf-8")
    return p


def tracked() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    files = [Path(f) for f in out.split("\0") if f]
    return [f for f in files if f.parts[0] not in SKIP_TOP]


def stage(version: str = "") -> int:
    if STAGE.parent.exists():
        shutil.rmtree(STAGE.parent)
    n = 0
    for f in tracked():
        dst = STAGE / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, dst)
        n += 1
    for f in sorted((ROOT / "models").glob("*.pt")):  # the app's own models (gitignored, so not in the list above)
        (STAGE / "models").mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, STAGE / "models" / f.name)
        n += 1
    if version:  # which release this is, and which installer made the tools (chc/updater.py reads both)
        (STAGE / "VERSION").write_text(version + "\n", encoding="utf-8")
        (STAGE / ".installer_version").write_text(version + "\n", encoding="utf-8")
    (STAGE / "installer").mkdir(exist_ok=True)
    for name in ("install.ps1", "requirements.lock.txt"):
        shutil.copy2(OUT / name, STAGE / "installer" / name)
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="0.1.0")
    ap.add_argument("--no-compile", action="store_true")
    a = ap.parse_args()
    lock = lock_file()
    print(f"{lock.relative_to(ROOT)}: {len(lock.read_text().splitlines()) - 1} packages")
    n = stage(a.version)
    size = sum(p.stat().st_size for p in STAGE.rglob("*") if p.is_file()) / 1e6
    print(f"staged {n} files, {size:.0f} MB in {STAGE.relative_to(ROOT)}")
    iscc = next((p for p in ISCC if p.exists()), None)
    if a.no_compile or not iscc:
        print("Inno Setup isn't installed: staged only. Install it (winget install JRSoftware.InnoSetup), then run this again." if not iscc else "staged only")
        return 0
    (OUT / "out").mkdir(exist_ok=True)
    subprocess.run([str(iscc), f"/DAppVersion={a.version}", str(OUT / "RockWizard.iss")], check=True)
    print("built", *sorted((OUT / "out").glob("*.exe")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
