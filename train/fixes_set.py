"""python -m train.fixes_set : what the fixes made in the app will teach the next models.

data/fixes.jsonl (chc.fixes) holds every note someone fixed or confirmed in the app, and every note
changed by a song fix they asked for (chc.fixbot). train.train learns from those moments in every
run, with nothing to prepare first: it prints what it uses and what it can't. Only the moments
count. The rest of a chart the app made is never training data, so everything around them is masked
out of the loss.

Left out: song fixes that were undone, called off, or are still not right; open notes (the
models have no lane for them); songs whose audio is gone or was replaced; and songs whose human
chart is a val or test song. A note fixed twice counts as it was left. Fixes a person made, or said sound right, count in
full; a song fix nobody has confirmed yet counts half."""
import json
import sys
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

from chc import features, fixes, library, preview, shelf, songfixes
from chc import nn as cnn
from . import charts, data

FEATS = data.V3 / "fixes"
KINDS = ("guitar", "guitar_hr", "bass", "bass_hr", "drums", "drums_hq")
SAME = 0.025  # seconds: fixes this close are about the same note
REACH = 3     # frames either side of a fixed moment that count (a target is 2 wide)
UNSURE = 0.5  # weight of a song fix nobody has said sounds right
BOOST = 10    # a fixed note is seen this many times as often as a human chart's note
USUAL = -46   # ms: where the sound rises most, against the notes of a human guitar chart (30 songs, Dec 2026)
MOST = 0.05   # and fixes never take more than this share of training


def _roots() -> list[Path]:
    try:
        cfg = json.loads(library.config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    live = [Path(cfg[k]) for k in ("live_dir",) if cfg.get(k)]
    return live + [Path(cfg[k]) for k in ("songs_dir",) if cfg.get(k)] + [shelf.dir_for(p) for p in live]


def rows(log: Path | None = None, requests: list | None = None) -> tuple[list, Counter]:
    """The fixes that stand, a "weight" on each, and why others are left out."""
    out, left = [], Counter()
    try:
        lines = (log or fixes.LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return out, left
    got = [json.loads(x) for x in lines if x.strip()]
    asked = {r["id"]: r for r in (songfixes.requests() if requests is None else requests)}
    undone = {}
    for r in got:
        if r["op"] == "undone":
            undone[r["req"]] = max(undone.get(r["req"], 0), r["t"])
    last = {}
    for r in got:
        if r["op"] == "undone":
            continue
        rid = r.get("req")
        if rid and (r["t"] <= undone.get(rid, 0) or asked.get(rid, {}).get("state") != "fixed"):
            left["undone or still not right"] += 1
            continue
        r["weight"] = 1.0 if not rid or asked[rid].get("good") else UNSURE
        here = last.setdefault((r["folder"], r["part"]), [])
        n = len(here)
        here[:] = [x for x in here if abs(x["time"] - r["time"]) > SAME]
        left["fixed again later"] += n - len(here)
        here.append(r)
    for here in last.values():
        for r in here:
            if r["part"] != "drums" and r["after"] & (1 << fixes.OPEN_BIT):
                left["open notes"] += 1
            else:
                out.append(r)
    return out, left


def _audio(folder: Path, part: str) -> list[Path]:
    """The separated stem the app charted the part from, kept in the song's own folder."""
    if part == "drums":
        return charts.drum_stems(folder)
    p = charts.find_stem(folder, part)
    return [p] if p else []


def _find(name: str, part: str, size: int, since: float, roots) -> tuple[Path | None, str]:
    why = "song not found"
    for root in roots:
        d = root / name
        if d.is_dir() and library.is_ours(d):
            a = _audio(d, part)
            if not a:
                why = "no audio of its own"
            elif sum(p.stat().st_size for p in a) != size if size else max(p.stat().st_mtime for p in a) > since:
                why = "audio replaced since"
            else:
                return d, ""
    return None, why


def load(kind: str, log=None, requests=None, roots=None, index=None) -> tuple[list, Counter]:
    """[{"name", "folder", "part", "audio", "rows"}] to learn this kind of model from."""
    part, roots = cnn.instrument(kind), _roots() if roots is None else roots
    got, left = rows(log, requests)
    songs = {}
    for r in got:
        if r["part"] == part:
            songs.setdefault(r["folder"], []).append(r)
    held = [s["name"].partition(" - ") for s in index or [] if data.split_of(s) != "train" and part in s["notes"]]
    out = []
    for name, rs in sorted(songs.items()):
        a, t = rs[-1].get("artist", ""), rs[-1].get("title", "")
        if t and any(library.same_song(a, t, h[0], h[2]) for h in held):
            left[f"{name}: a val or test song"] += len(rs)
            continue
        # (fixes logged before the audio's size was kept: it must be older than they are)
        size = next((r["audio"] for r in reversed(rs) if r.get("audio")), 0)
        d, why = _find(name, part, size, min(r["t"] for r in rs), roots)
        if d is None:
            left[f"{name}: {why}"] += len(rs)
            continue
        out.append({"name": name, "folder": d, "part": part, "audio": _audio(d, part), "rows": sorted(rs, key=lambda r: r["time"])})
        late = off_time(out[-1]) if part == "guitar" else 0.0
        if late:
            out[-1]["rows"] = [r | {"time": r["time"] - late} for r in out[-1]["rows"]]
            out[-1]["late"] = late
    return out, left


def feats(song: dict, kind: str, device="cpu") -> np.ndarray:
    """The song's model input, kept in data/v3/fixes and made again when its audio changes."""
    from .make_features import load_stem
    key = "|".join(f"{p}{p.stat().st_size}{p.stat().st_mtime_ns}" for p in song["audio"])
    f = FEATS / f"{zlib.crc32(key.encode('utf-8')):08x}_{kind}.npy"
    if not f.exists():
        data.save_npy(f, features.compute(load_stem([str(p) for p in song["audio"]], features.rate(kind)), kind, device))
    return np.load(f, mmap_mode="r")


def off_time(song: dict) -> float:
    """Seconds a guitar chart runs late (or early, below 0) around its fixes, against how human
    charts sit on the sound; 0 unless it is clear. Fixes snap to the chart's own grid, so on a chart that
    runs late they would teach late notes."""
    f = np.asarray(feats(song, "guitar_hr"), np.float32)
    rise = np.maximum(np.diff(f, axis=0), 0).mean(1)
    try:
        notes = [n[0] for n in preview.notes(song["folder"])["parts"].get("guitar", [])]
    except Exception:
        return 0.0
    fixed = np.array([r["time"] for r in song["rows"]])
    at = [int(round(t * features.FPS)) for t in notes if np.abs(fixed - t).min() < 15]
    at = [a for a in at if 20 < a < len(rise) - 20]
    if len(at) < 60:
        return 0.0
    steps = range(-14, 14)
    v = [np.mean([rise[a + k - 1:a + k + 2].max() for a in at]) for k in steps]
    ms = USUAL - steps[int(np.argmax(v))] / features.FPS * 1000
    return ms / 1000 if 30 <= abs(ms) <= 60 and max(v) > 1.25 * np.median(v) else 0.0


def channels(row: dict) -> list[int]:
    """The model's lane outputs a fixed note lights up."""
    lanes = [b for b in range(5) if row["after"] & (1 << b)]
    if row["part"] != "drums":
        return lanes
    return [b if b < 2 else 2 + (b - 2) * 2 + int(bool(row.get("toms", 0) & (1 << b))) for b in lanes]


class FixBank:
    """Training windows around fixed moments, for train.train next to its own banks: the same
    (input, targets, mask, profile), with a mask that is zero away from the fixes."""

    def __init__(self, kind, songs, win, n_out, context=False, size=False, onset=False, pitch_aug=0, device="cpu"):
        self.kind, self.songs, self.win, self.n_out = kind, songs, win, n_out
        self.context, self.size, self.onset, self.pitch_aug = context, size, onset, pitch_aug
        self.n_lanes = cnn.n_lanes(kind)
        self.feats = [feats(s, kind, device) for s in songs]
        self.stats, self.profiles = [], []
        for f in self.feats:
            part = np.asarray(f[:: max(1, len(f) // 400)], dtype=np.float32)
            m, sd = float(part.mean()), float(part.std() + 1e-6)
            self.stats.append((m, sd))
            wide = np.asarray(f[:: max(1, len(f) // 4000)], dtype=np.float32)
            self.profiles.append(features.song_profile((wide - m) / sd) if context else np.zeros(0, np.float32))
        self.moments = [(k, r) for k, s in enumerate(songs) for r in s["rows"] if r["time"] * features.FPS < len(self.feats[k])]

    def share(self, frames: int) -> float:
        """The share of training windows to take from here, so that a fixed note is seen BOOST
        times as often as a note in the human charts (frames: how long those are in all)."""
        if not self.moments:
            return 0.0
        times = [np.array([r["time"] for r in s["rows"]]) * features.FPS for s in self.songs]
        near = np.mean([np.sum(np.abs(times[k] - r["time"] * features.FPS) < self.win / 3) for k, r in self.moments])
        return float(min(MOST, BOOST * len(self.moments) * self.win / max(1, frames) / max(1.0, near)))

    def window(self, rng):
        k, r = self.moments[rng.integers(len(self.moments))]
        f = self.feats[k]
        at = int(r["time"] * features.FPS)
        a = int(np.clip(at - rng.integers(0, self.win), 0, max(0, len(f) - self.win)))
        return self.cut(k, a, int(rng.integers(-self.pitch_aug, self.pitch_aug + 1)) if self.pitch_aug else 0)

    def cut(self, k: int, a: int, shift: int = 0):
        f, nl, n_out = self.feats[k], self.n_lanes, self.n_out
        x = np.asarray(f[a:a + self.win], dtype=np.float32)
        x = (x - self.stats[k][0]) / self.stats[k][1]
        if shift:
            x = features.transpose(x, self.kind, shift)
        n, t0 = len(x), a / features.FPS
        y, m = np.zeros((n, n_out), np.float32), np.zeros((n, n_out), np.float32)
        fretted = n_out > nl
        for r in self.songs[k]["rows"]:
            t = r["time"] - t0
            fr = int(round(t * features.FPS))
            if not -REACH <= fr < n + REACH:
                continue
            lo, hi, w = max(0, fr - REACH), min(n, fr + REACH + 1), r["weight"]
            note = r["after"] > 0

            def teach(col, channels_):  # these columns count here, with a note start in the ones named
                m[lo:hi, col] = np.maximum(m[lo:hi, col], w)
                if channels_:
                    y[:, col] = np.maximum(y[:, col], data.targets([(t, c) for c in channels_], n, y[:, col].shape[1]))
            teach(slice(0, nl), channels(r))
            if not fretted:
                continue
            # what a fix doesn't say (its hammer-on, its sustain, the move from the note before) isn't taught
            if r.get("hopo") in ("hopo", "strum") or not note:
                teach(slice(nl, nl + 1), [0] if r.get("hopo") == "hopo" and note else [])
            if note and r.get("hold") is not None:
                end = min(n, int(round((t + r["hold"]) * features.FPS)))
                a0 = max(0, fr + 2)
                if r["hold"] > 0:
                    y[a0:end, nl + 1] = 1.0
                b0 = end if r["hold"] > 0 else min(n, fr + 9)
                m[a0:b0, nl + 1] = np.maximum(m[a0:b0, nl + 1], w)
            if self.size:
                teach(slice(nl + 5, nl + 8), [min(bin(r["after"] & 31).count("1"), 3) - 1] if note else [])
            if self.onset:
                teach(slice(nl + 8, nl + 9), [0] if note else [])
        if n < self.win:
            x, y, m = (np.pad(z, ((0, self.win - n), (0, 0))) for z in (x, y, m))
        return x, y, m, self.profiles[k]


def say(kind: str, songs: list, left: Counter) -> str:
    n, full = sum(len(s["rows"]) for s in songs), sum(r["weight"] == 1.0 for s in songs for r in s["rows"])
    out = f"fixes from the app ({cnn.instrument(kind)}): {n} notes in {len(songs)} songs ({full} by hand or confirmed)"
    out += "".join(f"\n  {s['name']}: the chart runs {s['late'] * 1000:+.0f} ms off, so its fixes were moved" for s in songs if s.get("late"))
    return out + "".join(f"\n  {v} left out: {k}" for k, v in left.items() if v)


if __name__ == "__main__":
    index = data.Layout("v3").index() if data.index_path_default().exists() else []
    for kind in ("guitar", "bass", "drums"):
        songs, left = load(kind, index=index)
        print(say(kind, songs, left if kind == "guitar" or "-v" in sys.argv else Counter({k: v for k, v in left.items() if ":" in k})))
        for s in songs:
            print(f"  {len(s['rows']):4d}  {s['name']}")
