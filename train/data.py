"""Training data access: cached features + onset targets, split by song."""
import json
import zlib
from pathlib import Path

import numpy as np

from chc import features, nn, shelf

TOL = 0.05  # seconds a detection may be off and still count


def load_index(path="data/index.json"):
    songs = json.loads(Path(path).read_text(encoding="utf-8"))
    for s in songs:
        follow_to_shelf(s)
    return songs


def follow_to_shelf(song: dict) -> None:
    """A song moved to the shelf after the index was built: point at it there. Its cached files are
    named after the id the old folder gave, so that is kept."""
    old = song["folder"]
    if Path(old).is_dir():
        return
    new = shelf.moved_path(old)
    if not new or not new.is_dir():
        return
    song["id"] = song_id(song)
    song["folder"] = str(new)
    song["stems"] = {k: [str(new / Path(p).name) for p in v] for k, v in song.get("stems", {}).items()}


def split_of(song: dict) -> str:
    """train / val / test, from the song's name (split_key keeps a renamed song where it was).
    An index made for one experiment (train.rhythm) can say "split" itself."""
    if "split" in song:
        return song["split"]
    h = zlib.crc32(song.get("split_key", song["name"]).encode("utf-8")) % 100
    return "val" if h < 5 else "test" if h < 10 else "train"


def base(kind: str) -> str:
    return nn.instrument(kind)


def song_id(song: dict) -> str:
    """Stable name for a song's cached files (positions in the index change as songs are added).
    A song whose folder was renamed keeps its old id (build_index --keep-ids)."""
    return song.get("id") or f"{zlib.crc32(song['folder'].encode('utf-8')):08x}"


V3 = Path("data/v3")


def root(song: dict) -> Path:
    """Where a song's stems/ and feats/ live: data/v3, or the song's own "v3" folder (Encore songs
    keep theirs on another drive: train.encore)."""
    return Path(song["v3"]) if song.get("v3") else V3


def index_path_default() -> Path:
    """The v3 song list. RW_V3_INDEX points the data-preparation steps at another list (such as the
    library plus Encore songs) without changing data/v3/index.json."""
    import os
    return Path(os.environ.get("RW_V3_INDEX") or V3 / "index.json")
PAUSE = V3 / "PAUSE"  # while this file exists, long runs stop at the next safe point


def paused() -> bool:
    return PAUSE.exists()


def save_npy(path: Path, arr) -> None:
    """np.save under a temporary name, then rename, so an interrupted save never leaves a
    truncated file that would later be taken as finished."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".part.npy")
    np.save(tmp, arr)
    tmp.replace(path)


class Layout:
    """Where a song's cached features live.

    v2: original-stem features in data/feats and htdemucs_ft features in data/feats_dm, named
        by position in data/index.json (tonight's run and earlier).
    v3: everything under data/v3, named by song id: stems/<id>/<stem>.flac from Demucs, and
        feats/<id>_<source>_<kind>.npy with source 'clean' (the song's own stem), 'ft'
        (htdemucs_ft), 's6' (htdemucs_6s, which has a real guitar stem) or 'sw' (BS-RoFormer SW,
        a better guitar stem: train.separate_sw).
    """

    def __init__(self, version="v2", dm_src="ft", index_path=None):
        self.version, self.dm_src, self.index_path = version, dm_src, index_path

    def index(self):
        return load_index(self.index_path or (index_path_default() if self.version == "v3" else "data/index.json"))

    def clean(self, i, song, kind) -> Path:
        if self.version == "v2":
            return feat_path(i, kind)
        return root(song) / "feats" / f"{song_id(song)}_clean_{kind}.npy"

    def dm(self, i, song, kind) -> Path:
        if self.version == "v2":
            return dm_path(i, kind)
        return root(song) / "feats" / f"{song_id(song)}_{self.dm_src}_{kind}.npy"


def ext_path(song: dict, src: str, ext: str) -> Path:
    """Extra per-frame inputs for a song's stem (ext 'mert': train.mert_feats), src 'clean' or a
    separated-stem source ('sw')."""
    return root(song) / ext / f"{song_id(song)}_{src}.npy"


def load_feats(layout, i, song, kind, ext=None, src=None) -> np.ndarray:
    """A song's model input: the spectrogram of its separated stem (or src 'clean': its own stem),
    with the ext inputs appended when the model reads them."""
    f = np.load(layout.clean(i, song, kind) if src == "clean" else layout.dm(i, song, kind))
    if not ext:
        return f
    e = np.load(ext_path(song, src or layout.dm_src, ext)).astype(np.float32)
    return np.concatenate([f.astype(np.float32), e[:len(f)]], 1)


def events(song: dict, kind: str):
    """[(time_s, channel_index)] ground truth for this instrument."""
    kind = base(kind)
    if kind == "mix":
        return [(t, 0) for t in song["beats"]] + [(t, 1) for t in song["downbeats"]]
    out = []
    for n in song["notes"][kind]:
        if kind == "drums":
            t, lane, tom = n
            ch = 0 if lane == 0 else 1 if lane == 1 else 2 + (lane - 2) * 2 + int(tom)
            out.append((t, ch))
        else:
            t, lanes = n[0], n[1]
            out += [(t, lane) for lane in lanes]
    return out


def taps(song: dict, kind: str) -> np.ndarray:
    """Times of the real chart's tapped notes (index_library's "taps"), sorted."""
    return np.array(sorted((song.get("taps") or {}).get(base(kind), [])), float)


def is_tap(tapped: np.ndarray, t: float) -> bool:
    j = np.searchsorted(tapped, t - 0.002)
    return bool(j < len(tapped) and tapped[j] <= t + 0.002)


def attributes(song: dict, kind: str):
    """Guitar/bass -> ([hammer-on note times], [(start, end) of sustains])."""
    hopo, sus = [], []
    for n in song["notes"][base(kind)]:
        if len(n) < 4:
            continue
        t, _, length, h = n
        if h:
            hopo.append(t)
        if length > 0:
            sus.append((t, t + length))
    return hopo, sus


def targets(evs, n_frames: int, n_ch: int, sigma=0.8) -> np.ndarray:
    y = np.zeros((n_frames, n_ch), np.float32)
    offs = np.arange(-2, 3)
    for t, c in evs:
        f = t * features.FPS
        f0 = int(round(f))
        for o in offs:
            i = f0 + o
            if 0 <= i < n_frames:
                y[i, c] = max(y[i, c], float(np.exp(-0.5 * ((i - f) / sigma) ** 2)))
    return y


def directions(song: dict, kind: str):
    """Guitar/bass -> [(time, 0 up / 1 same / 2 down)]: each note's lowest fret against the
    previous note's lowest fret."""
    notes = song["notes"][base(kind)]
    out = []
    for prev, n in zip(notes, notes[1:]):
        a, b = min(prev[1]), min(n[1])
        out.append((n[0], 0 if b > a else 1 if b == a else 2))
    return out


def chord_sizes(song: dict, kind: str):
    """Guitar/bass -> [(time, 0 single note / 1 two frets / 2 three or more)]."""
    return [(n[0], min(len(n[1]), 3) - 1) for n in song["notes"][base(kind)]]


PART_SHARE = 0.6  # a bar plays a part when at least this share of its notes belong to it


def bar_parts(song: dict, kind: str):
    """Guitar/bass -> [(bar start, bar end, chords, riff)] per bar of the real chart: chords is 1
    when the bar's notes are mostly chords or held notes (the rhythm part), riff when they are
    mostly single unheld notes (a riff or lead line). Where a song layers the two, human charters
    pick one part per section; this is the choice the model learns to make (train --part).
    A mixed or empty bar is 0 for both."""
    db = list(song.get("downbeats") or [])
    notes = [n for n in song["notes"][base(kind)] if len(n) >= 4]
    if len(db) < 2:
        return []
    db.append(db[-1] + (db[-1] - db[-2]))
    times = np.array([n[0] for n in notes], float)
    chordy = np.array([len(n[1]) >= 2 or n[2] > 0 for n in notes], bool)
    bar = np.searchsorted(db, times, side="right") - 1
    out = []
    for k in range(len(db) - 1):
        here = chordy[bar == k]
        if not len(here):
            out.append((db[k], db[k + 1], 0, 0))
            continue
        c = here.mean()
        out.append((db[k], db[k + 1], int(c >= PART_SHARE), int(1 - c >= PART_SHARE and len(here) >= 2)))
    return out


def feat_path(i: int, kind: str) -> Path:
    return Path("data/feats") / f"{i:04d}_{kind}.npy"


def dm_path(i: int, kind: str) -> Path:
    """Features of the Demucs-separated stem (what the app hears) for the same song."""
    return Path("data/feats_dm") / f"{i:04d}_{base(kind)}.npy"


def songs_for(kind: str, split: str, index):
    return [(i, s) for i, s in enumerate(index)
            if (base(kind) in s["notes"] or (kind == "mix" and s["beats"]))
            and split_of(s) == split and feat_path(i, kind).exists()]


def f1(pred, truth, n_ch, tol=TOL):
    """pred: [(time, ch)], truth same. Returns (tp, fp, fn) with greedy one-to-one matching per channel."""
    tp = fp = fn = 0
    for c in range(n_ch):
        p = sorted(t for t, k in pred if k == c)
        g = sorted(t for t, k in truth if k == c)
        used = [False] * len(p)
        j = 0
        for t in g:
            while j < len(p) and p[j] < t - tol:
                j += 1
            m = j
            while m < len(p) and p[m] <= t + tol:
                if not used[m]:
                    used[m] = True
                    tp += 1
                    break
                m += 1
            else:
                fn += 1
        fp += used.count(False)
    return tp, fp, fn


def prf(tp, fp, fn):
    p = tp / max(1, tp + fp)
    r = tp / max(1, tp + fn)
    return p, r, 2 * p * r / max(1e-9, p + r)
