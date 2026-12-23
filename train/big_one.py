"""Run 18, "the big one": one model from the guitar audio to the whole guitar chart.

  python -m train.big_one check            notes -> the model's note list -> notes, on every song
  python -m train.big_one train            learn (models/v3/big_one.pt; --stop-at for the pilot)
  python -m train.big_one score            test songs: Blaze 17's chart vs the big one's

Blaze hears every frame and guesses, frame by frame, whether a note starts there, which lanes,
hammer-on, sustain, tap; a decoder then stitches those guesses into notes. Charters work the other
way round: each note follows from the notes before it and from the music. Runs 14 and 15 tried a
writer on top of Blaze's guesses; it lost, because a writer that only sees Blaze's guesses can't
know more than Blaze.

The big one hears the audio itself (Blaze 17's ears, its trunk, as the starting point, trained on
along with the rest) and writes the chart one note at a time with a transformer decoder. For each
note it picks *when* (a pointer into the audio frames after the previous note, or "end of
window"), then, at that moment, *which frets* (25 shapes), *how long* (a sustain-length bucket),
and whether it's a hammer-on and a tap. Every choice sees the notes it already wrote.

Songs are written in windows of 3072 frames (about 36 s), as Blaze hears them. In use, overlapping
windows are written side by side and stitched in the middle of each overlap, so every kept note
had at least 6 s of music and notes before it.

Scoring uses exactly the same truth and the same Blaze 17 notes as runs 15/15b (data/v3/fretw_oof),
so the numbers compare directly: Blaze 17's exact frets on the 52 test songs is 0.277.
Only human charts are learned from (the v3 song list; train.charts.index_library)."""
import argparse
import contextlib
import math
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn as tnn
from torch.utils.checkpoint import checkpoint

from chc import features
from chc import nn as cnn
from chc.writer import MAX_NOTES, N_SUS, SHAPES, START, SUS_EDGES, WIN, Writer as BigOne, sus_length, write_song
from . import data, metrics
from .fret_writer import events, shape_of

BASE = Path("models/v3/blaze17_tap.pt")
KIND = "guitar_hr"
SCRAMBLE = 0.1            # share of earlier notes' frets shown wrong while learning
CACHE = data.V3 / "fretw_oof"  # truth and Blaze 17's own notes per val/test song (run 15)


def sus_class(length: float) -> int:
    return 0 if length <= 0 else 1 + int(np.searchsorted(SUS_EDGES, length))


def note_table(song: dict) -> dict:
    """A song's guitar chart as arrays: frame (exact, not rounded), shape, sustain bucket, hopo, tap."""
    taps = data.taps(song, KIND)
    ns = song["notes"]["guitar"]
    return {"frame": np.array([n[0] * features.FPS for n in ns], float),
            "shape": np.array([shape_of(n[1]) for n in ns], np.int64),
            "sus": np.array([sus_class(n[2] if len(n) > 2 else 0.0) for n in ns], np.int64),
            "hopo": np.array([int(len(n) > 3 and bool(n[3])) for n in ns], np.int64),
            "tap": np.array([int(data.is_tap(taps, n[0])) for n in ns], np.int64)}


def window_notes(tbl: dict, a: int, n_frames: int):
    """The notes in frames [a, a + n_frames) as (frames relative to a, shape, sus, hopo, tap) arrays,
    one note per frame (a later note on the same frame is dropped; chords are one note)."""
    f = np.round(tbl["frame"] - a).astype(np.int64)
    sel = np.where((f >= 0) & (f < n_frames))[0]
    if len(sel):
        keep = np.r_[True, np.diff(f[sel]) > 0]
        sel = sel[keep]
    return f[sel], tbl["shape"][sel], tbl["sus"][sel], tbl["hopo"][sel], tbl["tap"][sel]


class Songs:
    """Memory-mapped features of a set of songs, and their charts as note tables."""

    def __init__(self, items, path, pitch_aug=2):
        self.items, self.pitch_aug = items, pitch_aug
        self.feats, self.stats, self.tables = {}, {}, {}
        for i, s in items:
            f = np.load(path(i, s, KIND), mmap_mode="r")
            self.feats[i] = f
            sample = np.asarray(f[:: max(1, len(f) // 400)], dtype=np.float32)
            self.stats[i] = (float(sample.mean()), float(sample.std() + 1e-6))
            self.tables[i] = note_table(s)
        self.w = np.array([len(self.feats[i]) for i, _ in items], float)
        self.w /= self.w.sum()

    def window(self, rng):
        i, s = self.items[rng.choice(len(self.items), p=self.w)]
        f = self.feats[i]
        a = int(rng.integers(0, max(1, len(f) - WIN)))
        x = np.asarray(f[a:a + WIN], dtype=np.float32)
        m, sd = self.stats[i]
        x = (x - m) / sd
        if self.pitch_aug:
            x = features.transpose(x, KIND, int(rng.integers(-self.pitch_aug, self.pitch_aug + 1)))
        n = len(x)
        if n < WIN:
            x = np.pad(x, ((0, WIN - n), (0, 0)), constant_values=float(x.min()))
        return x, n, window_notes(self.tables[i], a, n)


def load_ears(device, path=BASE):
    ck = torch.load(path, map_location=device, weights_only=False)
    return cnn.from_checkpoint(ck, device).train()


def build(device, d=384, heads=8, layers=6, ears_path=BASE):
    return BigOne(load_ears(device, ears_path), d, heads, layers).to(device)


def load_model(path, device):
    ck = torch.load(path, map_location=device, weights_only=False)
    e = ck["cfg"]["ears"]
    ears = cnn.NoteNet(e["kind"], e["hidden"], e["n_out"], False, e["down"],
                       e["layers"], e["wide"], e["tap_head"]).to(device)
    m = BigOne(ears, ck["cfg"]["d"], ck["cfg"]["heads"], ck["cfg"]["layers"]).to(device)
    m.load_state_dict(ck["state"])
    return m.eval()


def make_batch(wins, rng, device, scramble=SCRAMBLE):
    """Windows -> tensors for one teacher-forced step. Step j's input is note j-1 (START for j = 0)
    and its target note j; the step after the last note targets "end of window"."""
    B = len(wins)
    L = min(MAX_NOTES, max(len(w[2][0]) for w in wins) + 1)
    pf = np.full((B, L), -1, np.int64)
    ps = np.full((B, L), START, np.int64)
    pu = np.zeros((B, L), np.int64)
    pg = np.zeros((B, L, 2), np.int64)
    tf = np.full((B, L), -100, np.int64)  # target frame, or WIN for "end", -100 = no target
    ts = np.full((B, L), -100, np.int64)
    tu = np.full((B, L), -100, np.int64)
    tg = np.zeros((B, L, 2), np.float32)
    tm = np.zeros((B, L), np.float32)     # steps with a note target
    for b, (_, n_frames, (fr, sh, su, ho, ta)) in enumerate(wins):
        k = min(len(fr), L - 1)
        trunc = len(fr) > L - 1
        tf[b, :k], ts[b, :k], tu[b, :k] = fr[:k], sh[:k], su[:k]
        tg[b, :k, 0], tg[b, :k, 1], tm[b, :k] = ho[:k], ta[:k], 1.0
        if not trunc:
            tf[b, k] = WIN  # end of window
        shown = sh[:k].copy()
        flip = rng.random(k) < scramble
        shown[flip] = rng.integers(0, len(SHAPES), flip.sum())
        pf[b, 1:k + 1], ps[b, 1:k + 1], pu[b, 1:k + 1] = fr[:k], shown, su[:k]
        pg[b, 1:k + 1, 0], pg[b, 1:k + 1, 1] = ho[:k], ta[:k]
    x = torch.from_numpy(np.stack([w[0] for w in wins])).to(device)
    nf = torch.tensor([w[1] for w in wins], device=device)
    t = lambda a: torch.from_numpy(a).to(device)
    return x, nf, t(pf), t(ps), t(pu), t(pg), t(tf), t(ts), t(tu), t(tg), t(tm)


def soft_when_loss(logits, target, min_frame):
    """Cross-entropy on the next note's frame, with a little credit to the frames either side
    (a frame is 11.6 ms; the scoring tolerance is 50 ms)."""
    T1 = logits.shape[-1]
    valid = target != -100
    lp = torch.log_softmax(logits, -1)
    tgt = target.clamp(min=0)
    loss = -0.6 * lp.gather(-1, tgt[..., None])[..., 0]
    for off in (-1, 1):
        nb = tgt + off
        ok = (target < T1 - 1) & (nb >= min_frame) & (nb >= 0) & (nb < T1 - 1)
        side = lp.gather(-1, nb.clamp(0, T1 - 2)[..., None])[..., 0]
        loss = loss - 0.2 * torch.where(ok, side, lp.gather(-1, tgt[..., None])[..., 0])
    return (loss * valid).sum() / valid.sum().clamp(min=1)


def forward_loss(model, batch):
    x, nf, pf, ps, pu, pg, tf, ts, tu, tg, tm = batch
    mem = model.memory(x)
    T = mem.shape[1]
    pad = torch.arange(T, device=x.device)[None, :] >= nf[:, None]
    h = model.decode(mem, model.inputs(mem, pf, ps, pu, pg), pad)
    min_frame = (pf + 1).clamp(min=0)
    lw = soft_when_loss(model.when(h, mem, min_frame, nf), tf, min_frame)
    s_log, u_log, g_log = model.what(h, mem, tf.clamp(0, T - 1))
    ce = tnn.functional.cross_entropy
    ls = ce(s_log.float().reshape(-1, len(SHAPES)), ts.reshape(-1), ignore_index=-100, label_smoothing=0.05)
    lu = ce(u_log.float().reshape(-1, N_SUS), tu.reshape(-1), ignore_index=-100)
    pw = torch.tensor([2.0, 6.0], device=x.device)
    lg = tnn.functional.binary_cross_entropy_with_logits(g_log.float(), tg, pos_weight=pw, reduction="none")
    lg = (lg.sum(-1) * tm).sum() / tm.sum().clamp(min=1)
    return lw + ls + 0.5 * lu + 0.5 * lg, {"when": lw.item(), "frets": ls.item(), "sus": lu.item(), "flags": lg.item()}


def cache_recs(split, limit=None):
    """Run 15's records for val/test songs: truth (h_t, h_y) and Blaze 17's notes (b_t, b_y)."""
    layout = data.Layout("v3", "sw")
    out = []
    for i, s in enumerate(layout.index()):
        if "guitar" not in s["notes"] or data.split_of(s) != split:
            continue
        p = CACHE / f"{data.song_id(s)}.npz"
        if p.exists() and layout.dm(i, s, KIND).exists():
            out.append((i, s, dict(np.load(p))))
    out.sort(key=lambda r: data.song_id(r[1]))
    return out[:limit]


def score(model, recs, device, log=print):
    """Blaze 17's notes vs the big one's, against the human chart, the way run 15 scored."""
    layout = data.Layout("v3", "sw")
    res = {"blaze": [], "big one": []}
    shape = {k: {"pairs": 0, "direction": 0, "interval": 0} for k in res}
    extra = {"hopo": [0, 0, 0], "tap": [0, 0, 0], "sus": [0, 0, 0]}
    t0 = time.time()
    for n, (i, s, r) in enumerate(recs, 1):
        truth = events(r["h_t"], r["h_y"])
        gt = [(t, SHAPES[int(c)]) for t, c in zip(r["h_t"], r["h_y"])]
        mine = write_song(model, np.load(layout.dm(i, s, KIND)), device)
        m_t = np.array([m[0] for m in mine], float)
        m_y = np.array([m[1] for m in mine], np.int64)
        for k, (tt, ys) in (("blaze", (r["b_t"], r["b_y"])), ("big one", (m_t, m_y))):
            res[k].append(metrics.score(events(tt, ys), truth))
            c = metrics.contour([(t, SHAPES[int(y)]) for t, y in zip(tt, ys)], gt)
            shape[k] = {q: shape[k][q] + c[q] for q in c}
        # hammer-ons, taps and sustains on the notes found at the right time (the big one only)
        tbl = note_table(s)
        ht = tbl["frame"] / features.FPS
        for pk, tk in metrics.match(m_t, ht).items():
            for name, mine_v, real_v in (("hopo", mine[pk][3], tbl["hopo"][tk]), ("tap", mine[pk][4], tbl["tap"][tk]),
                                         ("sus", int(mine[pk][2] > 0), int(tbl["sus"][tk] > 0))):
                extra[name][0] += int(mine_v and real_v)
                extra[name][1] += int(mine_v and not real_v)
                extra[name][2] += int(real_v and not mine_v)
        if n % 10 == 0:
            log(f"  scored {n}/{len(recs)} ({(time.time() - t0) / n:.1f}s/song)")
    out = {}
    for k in res:
        sm = metrics.summarize(res[k])
        out[k] = {"exact frets F1": sm["exact_F1"], "notes at the right time F1": sm["onset_F1"],
                  "melody shape": shape[k]["direction"] / max(1, shape[k]["pairs"]),
                  "same jump size": shape[k]["interval"] / max(1, shape[k]["pairs"])}
    f1 = lambda tp, fp, fn: 2 * tp / max(1, 2 * tp + fp + fn)
    out["big one"] |= {f"{k} F1 (on found notes)": f1(*v) for k, v in extra.items()}
    return out


def print_scores(sc, n, log=print):
    log(f"test songs: {n}, each model's own notes")
    log(f"{'':34s} {'Blaze':>10s} {'big one':>10s}")
    for k in sc["big one"]:
        b = sc["blaze"].get(k)
        log(f"{k:34s} {'' if b is None else f'{b:10.3f}':>10s} {sc['big one'][k]:10.3f}")


@contextlib.contextmanager
def _frozen_stats(norms):
    """Batch-norm running averages stand still inside (they were already updated once)."""
    kept = [m.momentum for m in norms]
    for m in norms:
        m.momentum = 0.0
    try:
        yield
    finally:
        for m, k in zip(norms, kept):
            m.momentum = k


def save_memory(ears):
    """Work the ears' convolutions out again on the way back instead of keeping every layer's
    output: the same gradients for much less GPU memory. Filled to the brim, the card spills
    into system memory and a step takes several times as long."""
    conv, plain = ears.conv, ears.conv.forward
    norms = [m for m in conv if isinstance(m, tnn.BatchNorm2d)]

    def forward(x):
        if not (conv.training and torch.is_grad_enabled()):
            return plain(x)
        return checkpoint(plain, x, use_reentrant=False,
                          context_fn=lambda: (contextlib.nullcontext(), _frozen_stats(norms)))
    conv.forward = forward


def train(out: Path, steps: int, device, stop_at=0, smoke=False, bs=6, lr=3e-4, ears_lr=1e-4,
          val_every=2500, n_val=16):
    from .train import split_items
    layout = data.Layout("v3", "sw")
    index = layout.index()
    clean_tr, dm_tr, _, _ = split_items(layout, KIND, index)
    if smoke:
        clean_tr, dm_tr = clean_tr[:4], dm_tr[:4]
    banks = [Songs(clean_tr, layout.clean), Songs(dm_tr, layout.dm)]
    bw = np.array([0.4, 0.6])  # as Blaze 17: 60% of windows from separated stems
    val = cache_recs("val", 2 if smoke else n_val)
    print(f"big one: {len(clean_tr)} original-stem + {len(dm_tr)} separated-stem train songs, "
          f"{len(val)} val songs", flush=True)
    model = build(device) if not smoke else BigOne(load_ears(device), 64, 4, 2).to(device)
    save_memory(model.ears)
    if device.startswith("cuda"):  # leave the desktop its share, so nothing spills
        torch.cuda.set_per_process_memory_fraction(0.8)
    ears = list(model.ears.parameters())
    ears_ids = {id(p) for p in ears}
    rest = [p for p in model.parameters() if id(p) not in ears_ids]
    print("params", sum(p.numel() for p in model.parameters()), "(ears", sum(p.numel() for p in ears), ")", flush=True)
    opt = torch.optim.AdamW([{"params": ears, "lr": ears_lr}, {"params": rest, "lr": lr}], weight_decay=0.02)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=[ears_lr, lr], total_steps=steps, pct_start=0.04)
    rng = np.random.default_rng(0)
    snap = out.with_name(out.stem + ".resume.pt")
    best, run, start, t0 = -1.0, 0.0, 1, time.time()
    if snap.exists():
        st = torch.load(snap, map_location="cpu", weights_only=False)
        if st["steps"] == steps:
            model.load_state_dict(st["model"])
            opt.load_state_dict(st["opt"])
            sched.load_state_dict(st["sched"])
            rng.bit_generator.state = st["rng"]
            best, run, start = st["best"], st["run"], st["step"] + 1
            print(f"resuming at step {start}", flush=True)
        del st

    def snapshot(step):
        tmp = snap.with_name(snap.stem + ".part.pt")
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                    "step": step, "rng": rng.bit_generator.state, "run": run, "best": best, "steps": steps}, tmp)
        tmp.replace(snap)

    ac = device.split(":")[0]
    for step in range(start, steps + 1):
        model.train()
        wins = [banks[rng.choice(2, p=bw)].window(rng) for _ in range(bs)]
        batch = make_batch(wins, rng, device)
        with torch.autocast(ac, dtype=torch.bfloat16, enabled=ac == "cuda"):
            loss, parts = forward_loss(model, batch)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        tnn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
        if step % 100 == 0 or smoke:
            print(f"step {step} loss {run:.4f} {time.time() - t0:.0f}s (when {parts['when']:.3f} frets "
                  f"{parts['frets']:.3f} sus {parts['sus']:.3f} flags {parts['flags']:.3f})", flush=True)
        if step % val_every == 0 or step == steps or (smoke and step == steps):
            sc = score(model, val, device, log=lambda m: print(m, flush=True))
            b, o = sc["blaze"], sc["big one"]
            print(f"  VAL exact frets F1 {o['exact frets F1']:.3f} (Blaze {b['exact frets F1']:.3f}) | right time "
                  f"{o['notes at the right time F1']:.3f} ({b['notes at the right time F1']:.3f}) | melody shape "
                  f"{o['melody shape']:.3f} ({b['melody shape']:.3f}) | hopo {o['hopo F1 (on found notes)']:.3f} "
                  f"tap {o['tap F1 (on found notes)']:.3f} sus {o['sus F1 (on found notes)']:.3f}", flush=True)
            if o["exact frets F1"] > best:
                best = o["exact frets F1"]
                torch.save({"state": model.state_dict(), "cfg": model.cfg, "base": str(BASE), "step": step,
                            "val": o}, out)
        stop = stop_at and step == stop_at
        if step < steps and (step % 1000 == 0 or stop or (step % 100 == 0 and data.paused())):
            snapshot(step)
            if data.paused():
                print(f"paused at step {step}", flush=True)
                raise SystemExit(3)
            if stop:
                print(f"PILOT done at step {step}: best val exact frets F1 {best:.3f}", flush=True)
                return
    snap.unlink(missing_ok=True)
    print(f"FINAL best val exact frets F1 {best:.3f} -> {out}", flush=True)


def check(limit=None):
    """Every song's chart -> the model's note list -> chart: frets kept, one note per frame,
    sustain lengths to their bucket."""
    layout = data.Layout("v3", "sw")
    songs = [s for s in layout.index() if "guitar" in s["notes"]][:limit]
    n_notes = lost = 0
    worst_bucket, worst = 0.0, (1.0, "")
    for s in songs:
        tbl = note_table(s)
        fr, sh, su, ho, ta = window_notes(tbl, 0, 10 ** 9)
        n_notes += len(tbl["frame"])
        lost += len(tbl["frame"]) - len(fr)
        for n in s["notes"]["guitar"]:
            ln = n[2] if len(n) > 2 else 0.0
            if ln > 0:
                worst_bucket = max(worst_bucket, abs(math.log(sus_length(sus_class(ln)) / ln)))
        back = events(fr / features.FPS, sh)
        real = events(tbl["frame"] / features.FPS, tbl["shape"])
        f = metrics.summarize([metrics.score(back, real)])["exact_F1"]
        worst = min(worst, (f, s["name"]))
    print(f"{len(songs)} songs, {n_notes} notes; {lost} share a frame with the note before "
          f"({lost / max(1, n_notes):.4%}); worst sustain bucket off by x{math.exp(worst_bucket):.2f}; "
          f"chart -> note list -> chart exact frets F1: worst song {worst[0]:.4f} ({worst[1][:40]})")
    return worst[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["check", "train", "score"])
    ap.add_argument("--steps", type=int, default=60000)
    ap.add_argument("--stop-at", type=int, default=0, help="train: stop (resumably) after this step (the pilot)")
    ap.add_argument("--out", default="models/v3/big_one.pt")
    ap.add_argument("--batch", type=int, default=6)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    out = Path(args.out)
    if args.smoke and out.resolve().parent.name == "v3":
        raise SystemExit("--smoke needs its own --out")
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.what == "check":
        check(args.limit)
    elif args.what == "train":
        train(out, 3 if args.smoke else args.steps, device, args.stop_at, args.smoke, args.batch,
              val_every=3 if args.smoke else 2500)
    else:
        recs = cache_recs("test", args.limit)
        sc = score(load_model(out, device), recs, device)
        print_scores(sc, len(recs))


if __name__ == "__main__":
    main()
