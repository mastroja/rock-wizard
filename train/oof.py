"""Held-out copies of Blaze, so a model that learns from what Blaze hears sees it as on a new song.

  python -m train.oof index   one song list per fold (data/v3/blaze_fold<k>.json)
  python -m train.oof check   how often Blaze's top fret is in the real chord, on training songs
                              and on new songs, from a writer cache (--dir)

Blaze has partly learned its own training songs by heart: there its top fret is in the real chord
64% of the time, on new songs 48%. The note-by-note writer (train.fret_writer) learned from what
Blaze heard on those songs, so it learned to trust Blaze and mostly copied it (run 14). Here the
training songs are cut into FOLDS parts and one Blaze is trained per part, without that part
(Blaze 3.1's recipe, run_v3q.sh). Each training song is then heard by the copy that never saw it.
Validation and test songs keep their split, so every copy picks its best snapshot the same way."""
import argparse
import json
import zlib
from pathlib import Path

import numpy as np

from . import ceiling, data

FOLDS = 4


def fold_of(song: dict) -> int:
    """Which copy of Blaze leaves this training song out (independent of the train/val/test cut).
    Tags like "(Harmonix)" or "(Live)" don't count, so two charts of one song go together."""
    name = song.get("split_key", song["name"])
    return zlib.crc32(("oof:" + (ceiling.key(name) or name)).encode("utf-8")) % FOLDS


def fold_path(k: int) -> Path:
    return data.V3 / f"blaze_fold{k}.json"


def model_path(k: int, pattern: str = "models/v3/blaze_fold{k}.pt") -> Path:
    return Path(pattern.format(k=k))


def index() -> None:
    songs = data.Layout("v3").index()
    for k in range(FOLDS):
        rows = []
        for s in songs:
            split = data.split_of(s)
            if split == "train" and fold_of(s) == k:
                split = "held out"  # neither learned from nor used to pick the best snapshot
            rows.append(dict(s, id=data.song_id(s), split=split))
        fold_path(k).write_text(json.dumps(rows), encoding="utf-8")
        n = {sp: sum(r["split"] == sp for r in rows) for sp in ("train", "held out", "val", "test")}
        print(f"fold {k}: {n['train']} train, {n['held out']} held out, {n['val']} val, {n['test']} test -> {fold_path(k)}")


def check(folder: Path) -> None:
    from .fret_writer import SHAPES, LANES
    out = {}
    for p in sorted(folder.glob("*.npz")):
        if p.name.endswith(".part.npz"):
            continue
        r = np.load(p)
        top = r["h_x"][:, LANES].astype(np.float32).argmax(1)
        inside = sum(t in SHAPES[c] for t, c in zip(top, r["h_y"].astype(int)))
        o = out.setdefault(str(r["split"]), [0, 0])
        o[0] += len(top)
        o[1] += inside
    for sp, (n, a) in sorted(out.items()):
        print(f"{sp:5s} {n:7d} notes: Blaze's top fret is in the real chord {a / max(1, n):.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["index", "check"])
    ap.add_argument("--dir", default=str(data.V3 / "fretw_oof"))
    args = ap.parse_args()
    index() if args.what == "index" else check(Path(args.dir))


if __name__ == "__main__":
    main()
