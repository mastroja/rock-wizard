"""More training songs: official game charts (Harmonix, Neversoft, ...) from Chorus Encore that the
library doesn't have, kept on another drive as training-only songs (never in the game's song folders).

  python -m train.encore list       search Encore (its public API) and pick one chart per new song
  python -m train.encore download   fetch the picked .sng packages, politely, one at a time
  python -m train.encore unpack     unpack each package into songs/<md5>/ (no video or art)
  python -m train.encore index      read the charts -> index_encore.json, and the library's songs plus
                                    these as data/v3/index_plus.json (Encore songs are always "train")

Everything lives under ROOT: downloads/ (the .sng files, sent to the Recycle Bin once unpacked:
"download" would fetch them again), songs/ (unpacked audio and charts: the copy that is kept, since
separating again needs the audio and indexing needs the charts), and v3/ (stems/, feats/, mert/ for
these songs, the same layout as data/v3: each song's "v3" field points there).

A song is left out when the library has it already (same artist and title), and also when only the
title matches one of the library's val or test songs, so no test song is learned from another chart.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import data

ROOT = Path(r"S:\RockWizard training\encore")
API = "https://api.enchor.us/v1"
FILES = "https://files.enchor.us"
UA = {"User-Agent": "RockWizard-training/1.0", "Content-Type": "application/json"}
OFFICIAL = ["Harmonix", "Neversoft", "Beenox", "Vicarious Visions", "FreeStyleGames"]
BAD = {"invalidChord", "brokenNote"}  # problems on the expert guitar track itself that make it a bad lesson


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)|\[.*?\]", "", (t or "").lower()))


def post(path, body, tries=6):
    req = urllib.request.Request(API + path, json.dumps({"source": "api", **body}).encode(), UA)
    for k in range(tries):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=90))
            time.sleep(1.0)  # well under 50 requests / 30 s
            return r
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and k < tries - 1:
                time.sleep(max(5.0, float(e.headers.get("Retry-After") or 5)) * (k + 1))
                continue
            raise


def library_songs():
    """(artist, title) of every library song, and the titles of its val/test songs."""
    from .charts import read_ini
    have, held = set(), set()
    for s in json.loads((data.V3 / "index.json").read_text(encoding="utf-8")):
        ini = read_ini(Path(s["folder"]) / "song.ini")
        a, n = norm(ini.get("artist", "")), norm(ini.get("name", ""))
        have.add((a, n))
        if data.split_of(s) != "train":
            held.add(n)
            held.add(norm(s["name"].split(" - ", 1)[-1]))
    return have, held


def cmd_list():
    charts = {}
    for who in OFFICIAL:
        page = 1
        while True:
            r = post("/search/advanced", {"instrument": "guitar", "difficulty": "expert", "per_page": 250, "page": page,
                                          "charter": {"value": who, "exact": False, "exclude": False}})
            for c in r["data"]:
                charts[c["md5"]] = c
            if len(r["data"]) < 250 or page >= 60:
                break
            page += 1
        print(f"{who}: {r['out_of']} charts", flush=True)
    have, held = library_songs()
    by_song = {}
    for c in charts.values():
        by_song.setdefault((norm(c["artist"]), norm(c["name"])), []).append(c)

    def issues(c):
        return {i.get("noteIssue") for i in c["notesData"].get("chartIssues") or []
                if i.get("instrument") == "guitar" and i.get("difficulty") == "expert"} & BAD

    picked, skip = [], {"in library": 0, "title of a val/test song": 0, "too short or long": 0, "broken guitar": 0}
    for (a, n), cs in sorted(by_song.items()):
        if (a, n) in have:
            skip["in library"] += 1
            continue
        if n in held:
            skip["title of a val/test song"] += 1
            continue
        cs = [c for c in cs if 90_000 <= (c["song_length"] or 0) <= 600_000]
        if not cs:
            skip["too short or long"] += 1
            continue
        good = [c for c in cs if not issues(c)]
        if not good:
            skip["broken guitar"] += 1
            continue
        c = max(good, key=lambda c: (not c["hasVideoBackground"], c["modifiedTime"] or ""))
        picked.append({"md5": c["md5"], "artist": c["artist"], "name": c["name"], "charter": c["charter"],
                       "length_s": round((c["song_length"] or 0) / 1000), "video": bool(c["hasVideoBackground"]),
                       "chartId": c["chartId"]})
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "list.json").write_text(json.dumps(picked, indent=1), encoding="utf-8")
    print(f"{len(charts)} official charts, {len(by_song)} songs; left out: {skip}; picked {len(picked)} -> {ROOT / 'list.json'}")


def sng_path(c) -> Path:
    return ROOT / "downloads" / f"{c['md5']}.sng"


def cmd_download():
    picked = json.loads((ROOT / "list.json").read_text(encoding="utf-8"))
    (ROOT / "downloads").mkdir(parents=True, exist_ok=True)
    todo = [c for c in picked if not sng_path(c).exists()]
    print(f"{len(todo)} of {len(picked)} to download", flush=True)
    t0, got, failed = time.time(), 0, []
    for k, c in enumerate(todo, 1):
        url = f"{FILES}/{c['md5']}{'_novideo' if c['video'] else ''}.sng"
        dest, part = sng_path(c), sng_path(c).with_suffix(".part")
        for attempt in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]}), timeout=60) as r:
                    size = int(r.headers.get("Content-Length") or 0)
                    with open(part, "wb") as f:
                        while True:
                            b = r.read(1 << 20)
                            if not b:
                                break
                            f.write(b)
                if (size and part.stat().st_size != size) or part.read_bytes()[:6] != b"SNGPKG":
                    raise IOError("incomplete or not an SNG package")
                part.replace(dest)
                got += 1
                break
            except Exception as e:  # noqa: BLE001 - network trouble: wait and try again, then move on
                part.unlink(missing_ok=True)
                if attempt == 3:
                    failed.append((c["md5"], str(e)[:80]))
                else:
                    time.sleep(10 * (attempt + 1))
        time.sleep(1.0)
        if k % 50 == 0 or k == len(todo):
            mb = sum(p.stat().st_size for p in (ROOT / "downloads").glob("*.sng")) / 1e6
            print(f"{k}/{len(todo)} done, {len(failed)} failed, {mb / 1000:.1f} GB on disk, "
                  f"{(time.time() - t0) / k:.1f}s each", flush=True)
        if data.paused():
            print("paused", flush=True)
            sys.exit(3)
    for m, e in failed:
        print("failed", m, e)
    print(f"downloaded {got}, failed {len(failed)}")


def cmd_unpack():
    from . import sng
    picked = json.loads((ROOT / "list.json").read_text(encoding="utf-8"))
    done = bad = 0
    for c in picked:
        folder = ROOT / "songs" / c["md5"]
        if (folder / "song.ini").exists() or not sng_path(c).exists():
            continue
        try:
            sng.unpack(sng_path(c), folder)
            done += 1
        except Exception as e:  # noqa: BLE001
            bad += 1
            print("can't unpack", c["md5"], e)
    print(f"unpacked {done}, {bad} failed")


def cmd_index():
    from .charts import index_library, find_stem
    picked = {c["md5"]: c for c in json.loads((ROOT / "list.json").read_text(encoding="utf-8"))}
    songs = index_library(ROOT / "songs", convert_five=True)
    out = []
    for s in songs:
        c = picked.get(Path(s["folder"]).name)
        if not c:
            continue
        s["name"] = f"{c['artist']} - {c['name']}"
        s["split"] = "train"
        s["source"] = "encore"
        s["v3"] = str(ROOT / "v3")
        # Rock Band packages call the bass track "rhythm" when the chart has no rhythm-guitar part
        if "bass" in s["notes"] and "bass" not in s["stems"] and "rhythm" not in s["notes"]:
            r = find_stem(Path(s["folder"]), "rhythm")
            if r:
                s["stems"]["bass"] = [str(r)]
        out.append(s)
    (ROOT / "index_encore.json").write_text(json.dumps(out), encoding="utf-8")
    lib = json.loads((data.V3 / "index.json").read_text(encoding="utf-8"))
    (data.V3 / "index_plus.json").write_text(json.dumps(lib + out), encoding="utf-8")
    from collections import Counter
    parts = Counter(k for s in out for k in s["notes"])
    stems = Counter(k for s in out for k in s["stems"] if k in ("guitar", "bass", "drums"))
    print(f"{len(out)} Encore songs indexed (of {len(picked)} picked); parts {dict(parts)}; own stems {dict(stems)}")
    print(f"library {len(lib)} + Encore {len(out)} = {len(lib) + len(out)} songs -> {data.V3 / 'index_plus.json'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["list", "download", "unpack", "index"])
    a = ap.parse_args()
    {"list": cmd_list, "download": cmd_download, "unpack": cmd_unpack, "index": cmd_index}[a.what]()


if __name__ == "__main__":
    main()
