"""Rhythm guitar: can the guitar model learn the second part from the few real charts of it?

  python -m train.rhythm index   one song list per fold (data/v3/rhythm_fold<k>.json)
  python -m train.rhythm score   on each fold's held-out songs: that fold's fine-tuned model,
                                 the app's guitar model as it is, and the lead chart copied over

There are too few songs with a PART RHYTHM for the usual train/test split, so they are cut into
FOLDS parts; each fine-tune learns from the others and is scored on its own part (run_v3o.sh).
The input is the separated guitar stem, which holds both guitars, as in the app. The songs' own
original stems are left out (--dm-frac 1.0): guitar.ogg holds the lead alone.
Read the result with care: most of these songs are Metallica, so a fold learns from songs like the
ones it is scored on, and the base model has already heard most of them with their lead charts."""
import json
import sys
from pathlib import Path

import numpy as np
import torch

from chc import ml
from . import compare, data, metrics

FOLDS = 5
KEYS = ("notes at the right time F1", "exact frets F1", "fret accuracy", "melody shape (same moves)",
        "same jump size", "sustain F1")


def fold_path(k: int) -> Path:
    return data.V3 / f"rhythm_fold{k}.json"


def rhythm_songs():
    """(songs with a rhythm chart, in a fixed order). Each keeps its id, so cached features match."""
    return sorted((s for s in data.Layout("v3").index() if "rhythm" in s["notes"]), key=data.song_id)


def as_rhythm(song: dict, split: str) -> dict:
    """The song as the trainer sees it: the rhythm chart where the guitar chart would be."""
    out = dict(song, id=data.song_id(song), split=split,
               notes={"guitar": song["notes"]["rhythm"]})
    out["taps"] = {"guitar": (song.get("taps") or {}).get("rhythm", [])}
    return out


def index() -> None:
    songs = rhythm_songs()
    for k in range(FOLDS):
        rows = [as_rhythm(s, "val" if i % FOLDS == k else "train") for i, s in enumerate(songs)]
        fold_path(k).write_text(json.dumps(rows), encoding="utf-8")
        print(f"fold {k}: {sum(r['split'] == 'train' for r in rows)} train, "
              f"{sum(r['split'] == 'val' for r in rows)} held out -> {fold_path(k)}")


def pooled(parts) -> dict:
    """[(scores, real notes)] per fold -> one average, weighted by notes."""
    total = sum(n for _, n in parts)
    return {k: sum(s[k] * n for s, n in parts) / total for k in KEYS}


def copied_lead(songs) -> dict:
    """Charting the lead a second time as the rhythm part: what needs no model at all."""
    res = [metrics.score([(n[0], lane) for n in s["notes"]["guitar"] for lane in n[1]],
                         [(n[0], lane) for n in s["notes"]["rhythm"] for lane in n[1]])
           for s in songs if s["notes"].get("guitar")]
    return metrics.summarize(res)


def score(only_base: bool = False) -> None:
    base = ml.MODEL_DIR / "guitar.pt"
    ck, kind, model, layout = compare.load(str(base))
    fine, plain = [], []
    for k in range(FOLDS):
        path = ml.MODEL_DIR / "v3" / f"rhythm_fold{k}.pt"
        layout.index_path = fold_path(k)
        held = [(i, s) for i, s in enumerate(layout.index())
                if data.split_of(s) == "val" and layout.dm(i, s, kind).exists()]
        n = sum(len(s["notes"]["guitar"]) for _, s in held)
        plain.append((compare.score("guitar", ck, kind, model, layout, held), n))
        if not only_base:
            tuned = torch.load(path, map_location=compare.DEVICE, weights_only=False)
            tuned["decode"] = ck["decode"]  # same decoding for both: too few songs to tune it
            m = compare.cnn.from_checkpoint(tuned, compare.DEVICE)
            fine.append((compare.score("guitar", tuned, kind, m, layout, held), n))
        print(f"fold {k} scored ({len(held)} songs)", flush=True)
    songs = rhythm_songs()
    lead = copied_lead(songs)
    print(f"\nrhythm part, {len(songs)} songs")
    print(f"copying the real lead chart: notes on time F1 {lead['onset_F1']:.3f}, exact frets F1 {lead['exact_F1']:.3f}")
    a, b = pooled(plain), pooled(fine) if fine else None
    print(f"{'':28s} {'guitar as is':>13s}" + (f" {'fine-tuned':>11s}" if b else ""))
    for key in KEYS:
        print(f"{key:28s} {a[key]:13.3f}" + (f" {b[key]:11.3f}" if b else ""))


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "score"
    if what == "index":
        index()
    else:
        score(only_base="--base" in sys.argv)
