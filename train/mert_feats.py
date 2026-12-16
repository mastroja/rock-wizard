"""What MERT hears (chc.mert), saved per song next to Blaze's spectrograms, for training with --ext mert.

  python -m train.mert_feats fit       PCA of two layer groups on 60 training songs (data/v3/mert/pca.npz)
  python -m train.mert_feats extract   every guitar song: its own guitar stem ('clean') and the
                                       BS-RoFormer stem ('sw'), as data/v3/mert/<id>_<src>.npy
  ... --inst bass                      the same for bass: data/v3/mert_bass/ (--ext mert_bass), with
                                       its own PCA (data/v3/mert/pca_bass.npz)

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

GROUPS = mert.GROUPS
PCS = 256
DIMS = PCS * len(GROUPS)
DIR = data.V3 / "mert"
# instrument -> (spectrogram kind the files line up with, ext name for --ext, PCA file)
INST = {"guitar": ("guitar_hr", "mert", "pca.npz"), "bass": ("bass_hr", "mert_bass", "pca_bass.npz")}
KIND = "guitar_hr"


def jobs(layout, split=None, inst="guitar"):
    """[(song, src, audio paths, spectrogram path, output path)] for songs with a chart for inst."""
    kind, ext, _ = INST[inst]
    out = []
    for i, s in enumerate(layout.index()):
        if inst not in s["notes"] or (split and data.split_of(s) != split):
            continue
        sid = data.song_id(s)
        clean = layout.clean(i, s, kind)
        if inst in s["stems"] and clean.exists():
            out.append((s, "clean", list(s["stems"][inst]), clean, data.ext_path(s, "clean", ext)))
        sw = data.root(s) / "stems" / sid / f"sw_{inst}.flac"
        spec = data.root(s) / "feats" / f"{sid}_sw_{kind}.npy"
        if sw.exists() and spec.exists():
            out.append((s, "sw", [str(sw)], spec, data.ext_path(s, "sw", ext)))
    return out


def fit(model, layout, n_songs=60, inst="guitar"):
    todo = [j for j in jobs(layout, "train", inst) if j[1] == "sw"]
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
    np.savez(DIR / INST[inst][2], **out, groups=np.array([str(x) for x in GROUPS]))


reduce = mert.reduce


def extract(model, layout, inst="guitar"):
    pca = dict(np.load(DIR / INST[inst][2]))
    todo = [j for j in jobs(layout, inst=inst) if not j[4].exists()]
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
    print(f"heard {len(todo)} stems -> {INST[inst][1]}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["fit", "extract"])
    ap.add_argument("--inst", choices=list(INST), default="guitar")
    args = ap.parse_args()
    model = mert.load()
    layout = data.Layout("v3", "sw")
    DIR.mkdir(parents=True, exist_ok=True)
    fit(model, layout, inst=args.inst) if args.what == "fit" else extract(model, layout, args.inst)


if __name__ == "__main__":
    main()
