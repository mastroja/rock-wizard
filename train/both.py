"""Blaze 4 as the app charts with it: its two networks together against the first one alone.

  python -m train.both pack [--out models/v3/blaze4.pt]    Blaze 17 + the big one -> one model file
  python -m train.both score [--model FILE] [--split val|test] [--skip N] [--limit N]

They score about the same alone but get different notes wrong; chc.writer says how they chart
together and how its settings were picked. The test songs were scored once, on Dec 22, 2026."""
import argparse
import time

import numpy as np
import torch

from chc import nn as cnn
from chc import writer
from . import big_one, data, metrics
from .fret_writer import SHAPES, events

FILE = "models/v3/blaze4.pt"


def pack(out):
    ck = torch.load(big_one.BASE, map_location="cpu", weights_only=False)
    ck["writer"] = writer.pack(big_one.load_model("models/v3/big_one.pt", "cpu"))
    torch.save(ck, out)
    print(f"{big_one.BASE} + models/v3/big_one.pt -> {out}")


def score(path, split, skip, limit, device):
    ck = torch.load(path, map_location=device, weights_only=False)
    blaze, size_bias = cnn.from_checkpoint(ck, device), (ck.get("decode") or {}).get("size_bias", (1.0, 1.0))
    model = writer.unpack(ck["writer"], device)
    layout, t0 = data.Layout("v3", "sw"), time.time()
    recs = big_one.cache_recs(split)[skip:][:limit]
    rows = {"alone": [], "together": []}
    moves = {k: {"pairs": 0, "direction": 0, "interval": 0} for k in rows}
    for i, s, r in recs:
        feats = np.load(layout.dm(i, s, big_one.KIND))
        got = writer.chart(model, cnn.predict(blaze, feats, device), feats, device, size_bias)
        truth = [(t, SHAPES[int(c)]) for t, c in zip(r["h_t"], r["h_y"])]
        for k, notes in (("alone", [(t, SHAPES[int(c)]) for t, c in zip(r["b_t"], r["b_y"])]),
                         ("together", [(f / writer.features.FPS, lanes) for f, lanes in got])):
            rows[k].append(metrics.score([(t, l) for t, ls in notes for l in ls], events(r["h_t"], r["h_y"])))
            c = metrics.contour(notes, truth)
            moves[k] = {q: moves[k][q] + c[q] for q in c}
    print(f"{split} songs: {len(recs)} ({(time.time() - t0) / max(1, len(recs)):.1f}s/song)")
    for k, v in rows.items():
        sm, n = metrics.summarize(v), max(1, moves[k]["pairs"])
        print(f"{k:10s} exact frets {sm['exact_F1']:.3f} | right time {sm['onset_F1']:.3f} | melody shape "
              f"{moves[k]['direction'] / n:.3f} | same jump size {moves[k]['interval'] / n:.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["pack", "score"])
    ap.add_argument("--out", default=FILE)
    ap.add_argument("--model", default=FILE)
    ap.add_argument("--split", default="val", choices=["val", "test"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--skip", type=int, default=0)
    args = ap.parse_args()
    if args.what == "pack":
        return pack(args.out)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":  # leave the desktop its share, so nothing spills
        torch.cuda.set_per_process_memory_fraction(0.8)
    score(args.model, args.split, args.skip, args.limit, device)


if __name__ == "__main__":
    main()
