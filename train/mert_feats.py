"""What MERT hears (chc.mert), saved per song next to Blaze's spectrograms, for training with --ext mert.

  python -m train.mert_feats fit       PCA of two layer groups on 60 training songs (data/v3/mert/pca.npz)
  python -m train.mert_feats extract   every guitar song: its own guitar stem ('clean') and the
                                       BS-RoFormer stem ('sw'), as data/v3/mert/<id>_<src>.npy

Each file is (frames, DIMS) float16 on the spectrogram's own frames (features.FPS), exactly as many
frames as that song's guitar_hr spectrogram file, so the two line up window for window. Two groups of
layers are averaged (lower-middle layers hear pitch best, upper ones more of the music), each brought
down from 1024 to PCS numbers by PCA fitted on training songs only and scaled to unit variance."""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import torch

from chc import features, mert
from . import data
from .make_features import load_stem

GROUPS = [list(range(5, 13)), list(range(13, 21))]
PCS = 256
DIMS = PCS * len(GROUPS)
DIR = data.V3 / "mert"
KIND = "guitar_hr"


def jobs(layout, split=None):
    """[(song, src, audio paths, spectrogram path, output path)] for songs with a guitar chart."""
    out = []
    for i, s in enumerate(layout.index()):
        if "guitar" not in s["notes"] or (split and data.split_of(s) != split):
            continue
        sid = data.song_id(s)
        clean = layout.clean(i, s, KIND)
        if "guitar" in s["stems"] and clean.exists():
            out.append((s, "clean", list(s["stems"]["guitar"]), clean, data.ext_path(s, "clean", "mert")))
        sw = data.root(s) / "stems" / sid / "sw_guitar.flac"
        spec = data.root(s) / "feats" / f"{sid}_sw_{KIND}.npy"
        if sw.exists() and spec.exists():
            out.append((s, "sw", [str(sw)], spec, data.ext_path(s, "sw", "mert")))
    return out


def fit(model, layout, n_songs=60):
    todo = [j for j in jobs(layout, "train") if j[1] == "sw"]
    rng = np.random.default_rng(0)
    todo = [todo[k] for k in rng.choice(len(todo), min(n_songs, len(todo)), replace=False)]
    sums = [np.zeros(mert.D) for _ in GROUPS]
    outer = [np.zeros((mert.D, mert.D)) for _ in GROUPS]
    n = 0
    for k, (s, _, paths, _, _) in enumerate(todo, 1):
        wave = load_stem(paths, mert.SR)
        hs = mert.hear(model, wave, mert.SR, GROUPS)
        for g, h in enumerate(hs):
            h = h[::4].astype(np.float64)
            sums[g] += h.sum(0)
            outer[g] += h.T @ h
        n += len(hs[0][::4])
        print(f"fit {k}/{len(todo)}", flush=True)
    out = {}
    for g in range(len(GROUPS)):
        mean = sums[g] / n
        cov = outer[g] / n - np.outer(mean, mean)
        vals, vecs = np.linalg.eigh(cov)
        order = np.argsort(vals)[::-1][:PCS]
        out[f"mean{g}"] = mean.astype(np.float32)
        out[f"comps{g}"] = vecs[:, order].astype(np.float32)
        out[f"scale{g}"] = (1 / np.sqrt(np.maximum(vals[order], 1e-8))).astype(np.float32)
        print(f"group {g}: top {PCS} components keep {vals[order].sum() / vals.sum():.1%} of the variance", flush=True)
    DIR.mkdir(parents=True, exist_ok=True)
    np.savez(DIR / "pca.npz", **out, groups=np.array([str(x) for x in GROUPS]))


def reduce(hs, pca) -> np.ndarray:
    return np.concatenate([((h - pca[f"mean{g}"]) @ pca[f"comps{g}"]) * pca[f"scale{g}"]
                           for g, h in enumerate(hs)], 1)


def extract(model, layout):
    pca = dict(np.load(DIR / "pca.npz"))
    todo = [j for j in jobs(layout) if not j[4].exists()]
    print(f"{len(todo)} stems to hear", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for k in range(0, len(todo), 8):
            batch = todo[k:k + 8]
            for (s, src, paths, spec, dest), wave in zip(batch, ex.map(lambda j: load_stem(j[2], mert.SR), batch)):
                n = len(np.load(spec, mmap_mode="r"))
                if len(wave) < mert.SR:
                    continue
                h = reduce(mert.hear(model, wave, mert.SR, GROUPS), pca)
                data.save_npy(dest, mert.to_frames(h, n, features.FPS).astype(np.float16))
            done = min(k + 8, len(todo))
            if done % 80 == 0 or done == len(todo):
                print(f"{done}/{len(todo)} ({(time.time() - t0) / done:.1f}s each)", flush=True)
            if data.paused():
                print("paused", flush=True)
                sys.exit(3)
    print(f"heard {len(todo)} stems -> {DIR}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["fit", "extract"])
    args = ap.parse_args()
    model = mert.load()
    layout = data.Layout("v3", "sw")
    DIR.mkdir(parents=True, exist_ok=True)
    fit(model, layout) if args.what == "fit" else extract(model, layout)


if __name__ == "__main__":
    main()
