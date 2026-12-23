"""The note-by-note writer: frets chosen one note at a time, the way a charter writes them.

  python -m train.fret_writer cache   what Blaze hears at every note, per song (data/v3/fretw)
  python -m train.fret_writer train   learn to write frets (models/v3/fret_writer.pt)
  python -m train.fret_writer score   test songs: Blaze's own frets vs the writer's, same notes

Blaze already places notes at the right time about as often as one human agrees with another;
where it falls short is which frets each note gets (exact frets 0.281 against a ceiling of 0.516).
Blaze picks every note's frets mostly on its own, then a melody-shape pass nudges them. Charters
work the other way round: each note's frets follow from the notes before it.

So the writer keeps Blaze's note times and only rewrites frets. For each note it reads what Blaze
heard there (its frozen network's features, pooled over the note, plus its outputs), the gaps to
the notes around it and, through attention, the audio of the whole passage, earlier and later.
Then it writes the notes in order, each one seeing the frets it wrote before (an encoder-decoder
transformer over notes). It learns from human charts: their notes, with what Blaze heard at each.
Some notes are dropped and some earlier frets scrambled while it learns, since in use its notes
come from Blaze's timing and its earlier frets from itself.

--oof (run 15): training songs are heard by the held-out copy of Blaze that never learned them
(train.oof), not by Blaze itself, which knows them by heart and would teach the writer to copy it.

--smoke runs every step on a handful of songs on whatever device is there, into its own folder
(never a model to use). Only human charts are learned from (train.charts.index_library)."""
import argparse
import itertools
import json
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn as tnn

from chc import features
from chc import nn as cnn
from . import data, metrics, tap_head

BASE = Path("models/guitar.pt")
# Run 15b: read only Blaze's 13 outputs, not its trunk features. Copies trained apart from each
# other (and from Blaze) mean the same things by their outputs but not by their trunk features.
OUTPUTS_ONLY = False
SHAPES = [c for k in (1, 2, 3) for c in itertools.combinations(range(5), k)]  # 25 fret shapes
CLS = {s: i for i, s in enumerate(SHAPES)}
START = len(SHAPES)       # the token before a song's first note
WIN = 192                 # notes per training window
KEEP = 64                 # notes carried over as context when writing a long song in windows
DROP, SCRAMBLE = 0.1, 0.15
LANES = slice(-13, -8)    # Blaze's five lane outputs in a note vector (trunk features, then its 13 outputs)


def shape_of(lanes) -> int:
    lanes = tuple(sorted(set(int(l) for l in lanes)))
    return CLS[lanes if len(lanes) <= 3 else (lanes[0], lanes[len(lanes) // 2], lanes[-1])]


def gaps(times: np.ndarray) -> np.ndarray:
    """(n, 2): log seconds to the previous and to the next note."""
    t = np.asarray(times, float)
    d = np.diff(t)
    prev = np.r_[2.0, d]
    nxt = np.r_[d, 2.0]
    return np.log(np.clip(np.stack([prev, nxt], 1), 0.01, 4.0)).astype(np.float32)


@torch.no_grad()
def heard(model, feats: np.ndarray, device, chunk=4096, pad=1024):
    """Blaze's trunk features and outputs for a whole song: (frames, D) float16, (frames, outputs)."""
    x = torch.from_numpy(features.normalize(feats)).to(device)
    T = len(x)
    zs, ps = [], []
    for start in range(0, T, chunk):
        a, b = max(0, start - pad), min(T, start + chunk + pad)
        z = model.trunk(x[a:b][None])
        p = torch.sigmoid(model.out(z))
        keep = slice(start - a, start - a + min(chunk, T - start))
        zs.append(z[0, keep].half().cpu().numpy())
        ps.append(p[0, keep].float().cpu().numpy())
    return np.concatenate(zs), np.concatenate(ps)


def at_notes(z, p, times) -> np.ndarray:
    """One vector per note: trunk features and outputs, each the max over the note's 5 frames."""
    fr = np.clip(np.round(np.asarray(times) * features.FPS).astype(int), 0, len(z) - 1)
    out = []
    for arr in (z, p):
        arr = arr.astype(np.float32)
        win = np.stack([arr[np.clip(fr + o, 0, len(arr) - 1)] for o in range(-2, 3)])
        out.append(win.max(axis=0))
    return np.concatenate(out, 1).astype(np.float16)


def load_base(device):
    ck = torch.load(BASE, map_location=device, weights_only=False)
    return ck, cnn.from_checkpoint(ck, device)


def songs(split=None, smoke=False):
    layout = data.Layout("v3", "sw")
    kind = "guitar_hr"
    rows = [(i, s) for i, s in enumerate(layout.index()) if "guitar" in s["notes"]
            and layout.dm(i, s, kind).exists() and (split is None or data.split_of(s) == split)]
    if smoke:
        rows = rows[:6] if split == "train" else rows[:2]
    return layout, kind, rows


def cache(out_dir: Path, device, smoke=False, folds: str | None = None):
    """Per song: what Blaze hears at each human note (h_*), and on val/test songs also Blaze's own
    notes as the app decodes them (b_*), so the writer can be scored on exactly those notes.
    folds: a model path pattern with {k} (train.oof): training songs are heard by the copy of
    Blaze that left them out."""
    from chc import ml
    from . import oof
    out_dir.mkdir(parents=True, exist_ok=True)
    ck, model = load_base(device)
    held = {}
    if folds:
        for k in range(oof.FOLDS):
            path = oof.model_path(k, folds)
            held[k] = cnn.from_checkpoint(torch.load(path, map_location=device, weights_only=False), device)
            print(f"fold {k}: {path}", flush=True)
    settings = tap_head.settings_of(BASE, ck)
    todo = [(sp, r) for sp in ("train", "val", "test") for r in songs(sp, smoke)[2]]
    layout, kind, _ = songs()
    t0 = time.time()
    for k, (split, (i, s)) in enumerate(todo, 1):
        path = out_dir / f"{data.song_id(s)}.npz"
        if path.exists():
            continue
        hearer = held[oof.fold_of(s)] if held and split == "train" else model
        z, p = heard(hearer, np.load(layout.dm(i, s, kind)), device)
        notes = s["notes"]["guitar"]
        h_t = np.array([n[0] for n in notes], float)
        rec = {"h_t": h_t, "h_y": np.array([shape_of(n[1]) for n in notes], np.int16),
               "h_x": at_notes(z, p, h_t), "split": np.array(split)}
        if split != "train":
            got = ml.decode_fretted("guitar", p[:, :13], **settings)
            b_t = np.array([n[0] for n in got], float)
            rec |= {"b_t": b_t, "b_y": np.array([shape_of(n[1]) for n in got], np.int16),
                    "b_x": at_notes(z, p, b_t)}
        tmp = path.with_name(path.stem + ".part.npz")
        np.savez(tmp, **rec)
        tmp.replace(path)
        if k % 25 == 0 or smoke:
            print(f"{k} {len(todo)} {s['name'][:50]} ({(time.time() - t0) / k:.1f}s/song)", flush=True)
        if data.paused():
            print("paused", flush=True)
            raise SystemExit(3)
    print(f"cached {len(todo)} songs -> {out_dir}", flush=True)


class Writer(tnn.Module):
    def __init__(self, d_in, d=256, heads=8, enc=3, dec=3, win=WIN):
        super().__init__()
        self.cfg = {"d_in": d_in, "d": d, "heads": heads, "enc": enc, "dec": dec, "win": win}
        self.inp = tnn.Sequential(tnn.LayerNorm(d_in), tnn.Linear(d_in, d), tnn.GELU(), tnn.Dropout(0.1), tnn.Linear(d, d))
        self.gap = tnn.Linear(2, d)
        self.pos = tnn.Embedding(win, d)
        layer = lambda: tnn.TransformerEncoderLayer(d, heads, 4 * d, 0.1, "gelu", batch_first=True, norm_first=True)
        self.enc = tnn.TransformerEncoder(layer(), enc, enable_nested_tensor=False)
        self.tok = tnn.Embedding(START + 1, d)
        self.dec = tnn.TransformerDecoder(
            tnn.TransformerDecoderLayer(d, heads, 4 * d, 0.1, "gelu", batch_first=True, norm_first=True), dec)
        self.norm = tnn.LayerNorm(d)
        self.head = tnn.Linear(d, len(SHAPES))

    def memory(self, x, g, pad=None):
        """The notes' audio, each note seeing the whole window (earlier and later)."""
        pos = self.pos(torch.arange(x.shape[1], device=x.device))
        return self.enc(self.inp(x) + self.gap(g) + pos, src_key_padding_mask=pad)

    def forward(self, mem, prev, pad=None):
        """Fret-shape logits per note: note i sees the audio of all notes and frets 0..i-1."""
        n = prev.shape[1]
        pos = self.pos(torch.arange(n, device=prev.device))
        mask = tnn.Transformer.generate_square_subsequent_mask(n, device=prev.device)
        h = self.dec(self.tok(prev) + pos + mem[:, :n], mem, tgt_mask=mask, tgt_is_causal=True,
                     tgt_key_padding_mask=None if pad is None else pad[:, :n], memory_key_padding_mask=pad)
        return self.head(self.norm(h))


@torch.no_grad()
def write(model, x: np.ndarray, times: np.ndarray, device) -> np.ndarray:
    """Fret shapes for a song's notes, written in order (greedy), in overlapping windows."""
    model.eval()
    n, win = len(x), model.cfg["win"]
    keep = min(KEEP, win // 3)
    out = np.zeros(n, int)
    g = gaps(times)
    start = 0
    while start < n:
        a = max(0, start - keep)
        b = min(n, a + win)
        mem = model.memory(torch.from_numpy(x[a:b].astype(np.float32))[None].to(device),
                           torch.from_numpy(g[a:b])[None].to(device))
        prev = torch.full((1, b - a), START, dtype=torch.long, device=device)
        for j in range(1, b - a):
            if a + j - 1 < start:
                prev[0, j] = int(out[a + j - 1])
        for j in range(start - a, b - a):
            logits = model(mem, prev[:, :j + 1])[0, j]
            out[a + j] = int(logits.argmax())
            if j + 1 < b - a:
                prev[0, j + 1] = out[a + j]
        start = b
    return out


def events(times, shapes):
    return [(float(t), lane) for t, c in zip(times, shapes) for lane in SHAPES[int(c)]]


def score_songs(model, recs, device, limit=None):
    """Exact frets F1 and melody shape, Blaze's frets vs the writer's, on Blaze's notes."""
    res = {"blaze": [], "writer": []}
    shape = {k: {"pairs": 0, "direction": 0, "interval": 0} for k in res}
    for r in recs[:limit]:
        truth_t, truth_y = r["h_t"], r["h_y"]
        truth = events(truth_t, truth_y)
        gt = [(t, SHAPES[int(c)]) for t, c in zip(truth_t, truth_y)]
        mine = write(model, r["b_x"], r["b_t"], device)
        for k, ys in (("blaze", r["b_y"]), ("writer", mine)):
            res[k].append(metrics.score(events(r["b_t"], ys), truth))
            c = metrics.contour([(t, SHAPES[int(y)]) for t, y in zip(r["b_t"], ys)], gt)
            shape[k] = {q: shape[k][q] + c[q] for q in c}
    out = {}
    for k in res:
        sm = metrics.summarize(res[k])
        out[k] = {"exact frets F1": sm["exact_F1"], "notes at the right time F1": sm["onset_F1"],
                  "melody shape": shape[k]["direction"] / max(1, shape[k]["pairs"]),
                  "same jump size": shape[k]["interval"] / max(1, shape[k]["pairs"])}
    return out


def load_recs(folder: Path, split):
    out = []
    for p in sorted(folder.glob("*.npz")):
        if p.name.endswith(".part.npz"):
            continue
        r = dict(np.load(p))
        if str(r["split"]) == split:
            if OUTPUTS_ONLY:
                for key in ("h_x", "b_x"):
                    if key in r:
                        r[key] = r[key][:, -13:]
            out.append(r)
    return out


def batch(recs, w, rng, size, win):
    xs, gs, ys, prevs, pads = [], [], [], [], []
    for _ in range(size):
        r = recs[rng.choice(len(recs), p=w)]
        n = len(r["h_y"])
        a = int(rng.integers(0, max(1, n - win)))
        idx = np.arange(a, min(n, a + int(win / (1 - DROP))))
        idx = idx[rng.random(len(idx)) >= DROP][:win]  # missed notes, as Blaze misses some
        y = r["h_y"][idx].astype(int)
        prev = np.r_[START if a == 0 else int(r["h_y"][a - 1]), y[:-1]]
        flip = rng.random(len(prev)) < SCRAMBLE  # earlier frets that were written wrong
        prev[flip] = rng.integers(0, len(SHAPES), flip.sum())
        k = len(idx)
        pad = win - k
        xs.append(np.pad(r["h_x"][idx].astype(np.float32), ((0, pad), (0, 0))))
        gs.append(np.pad(gaps(r["h_t"][idx]), ((0, pad), (0, 0))))
        ys.append(np.pad(y, (0, pad), constant_values=-100))
        prevs.append(np.pad(prev, (0, pad), constant_values=START))
        pads.append(np.r_[np.zeros(k, bool), np.ones(pad, bool)])
    t = lambda a, dt=None: torch.from_numpy(np.stack(a)) if dt is None else torch.from_numpy(np.stack(a).astype(dt))
    return t(xs), t(gs), t(ys, np.int64), t(prevs, np.int64), t(pads)


def train(folder: Path, out: Path, steps: int, device, smoke=False, bs=32, lr=3e-4):
    tr, va = load_recs(folder, "train"), load_recs(folder, "val")
    win = 32 if smoke else WIN
    print(f"{len(tr)} train songs ({sum(len(r['h_y']) for r in tr)} notes), {len(va)} val songs", flush=True)
    w = np.array([len(r["h_y"]) for r in tr], float)
    w /= w.sum()
    model = Writer(tr[0]["h_x"].shape[1], win=win).to(device)
    print("params", sum(p.numel() for p in model.parameters()), flush=True)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.05)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.05)
    ce = tnn.CrossEntropyLoss(ignore_index=-100, label_smoothing=0.05)
    rng = np.random.default_rng(0)
    snap = out.with_name(out.stem + ".resume.pt")
    best, run, start, t0 = -1.0, 0.0, 1, time.time()
    if snap.exists() and not smoke:
        st = torch.load(snap, map_location=device, weights_only=False)
        if st["steps"] == steps:
            model.load_state_dict(st["model"]); opt.load_state_dict(st["opt"]); sched.load_state_dict(st["sched"])
            rng.bit_generator.state = st["rng"]
            best, run, start = st["best"], st["run"], st["step"] + 1
            print(f"resuming at step {start}", flush=True)
    every = 1 if smoke else 2500
    for step in range(start, steps + 1):
        model.train()
        x, g, y, prev, pad = (v.to(device) for v in batch(tr, w, rng, 2 if smoke else bs, win))
        with torch.autocast(device, dtype=torch.bfloat16, enabled=device == "cuda"):
            logits = model(model.memory(x, g, pad), prev, pad)
        loss = ce(logits.float().reshape(-1, len(SHAPES)), y.reshape(-1))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        tnn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
        if step % 100 == 0 or smoke:
            print(f"step {step} loss {run:.4f} {time.time() - t0:.0f}s", flush=True)
        if step % every == 0 or step == steps:
            sc = score_songs(model, va, device, 1 if smoke else None)
            f, base = sc["writer"]["exact frets F1"], sc["blaze"]["exact frets F1"]
            print(f"  VAL exact frets F1 {f:.3f} (Blaze's own frets {base:.3f}) | melody shape "
                  f"{sc['writer']['melody shape']:.3f} ({sc['blaze']['melody shape']:.3f})", flush=True)
            if f > best:
                best = f
                torch.save({"state": model.state_dict(), "cfg": model.cfg, "base": str(BASE)}, out)
        if not smoke and step < steps and (step % 1000 == 0 or (step % 100 == 0 and data.paused())):
            torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                        "rng": rng.bit_generator.state, "best": best, "run": run, "step": step, "steps": steps}, snap)
            if data.paused():
                print(f"paused at step {step}", flush=True)
                raise SystemExit(3)
    snap.unlink(missing_ok=True)
    print(f"FINAL best val exact frets F1 {best:.3f} -> {out}", flush=True)


def load_writer(path, device):
    ck = torch.load(path, map_location=device, weights_only=False)
    m = Writer(**ck["cfg"]).to(device)
    m.load_state_dict(ck["state"])
    return m.eval()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["cache", "train", "score"])
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--dir", default=str(data.V3 / "fretw"))
    ap.add_argument("--out", default="models/v3/fret_writer.pt")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--oof", nargs="?", const="models/v3/blaze_fold{k}.pt", default=None,
                    help="cache: training songs heard by the held-out copies of Blaze (train.oof)")
    ap.add_argument("--base", default=str(BASE), help="the Blaze whose notes the writer rewrites")
    ap.add_argument("--outputs-only", action="store_true",
                    help="train/score: the writer reads only Blaze's 13 outputs per note (run 15b)")
    args = ap.parse_args()
    globals()["BASE"] = Path(args.base)
    globals()["OUTPUTS_ONLY"] = args.outputs_only
    device = "cuda" if torch.cuda.is_available() else "cpu"
    folder, out = Path(args.dir), Path(args.out)
    if args.smoke and (folder.resolve() == (data.V3 / "fretw").resolve() or out.resolve().parent.name == "v3"):
        raise SystemExit("--smoke needs its own --dir and --out")
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.what == "cache":
        cache(folder, device, args.smoke, args.oof)
    elif args.what == "train":
        train(folder, out, 3 if args.smoke else args.steps, device, args.smoke)
    else:
        recs = load_recs(folder, "test")
        sc = score_songs(load_writer(out, device), recs, device)
        print(f"test songs: {len(recs)}, same notes for both (Blaze's timing)")
        print(f"{'':28s} {'Blaze':>10s} {'writer':>10s}")
        for k in sc["blaze"]:
            print(f"{k:28s} {sc['blaze'][k]:10.3f} {sc['writer'][k]:10.3f}")


if __name__ == "__main__":
    main()
