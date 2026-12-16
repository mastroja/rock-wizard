"""python -m train.tap_head [--steps 6000] [--base models/guitar.pt] [--out models/v3/guitar_taphead.pt]

Teaches the app's guitar model which notes are taps without changing a single note. Every weight
the model already has stays frozen (and in eval mode); only a small side network reading the same
features learns, from the real charts' tapped notes. Run 11 (guitar_tap) trained a tap output
together with everything else: it found some taps, but the notes got worse.

Only moments with a note count: the app asks "is this note a tap", never "is there a note here".
Half the windows come from songs that have taps, since most songs have none. The threshold is
picked on validation songs through the app's own decoding and saved with the model, along with
the decoding settings the base model charts with, so the notes come out exactly as before.
--smoke runs a few steps on a few songs, to check the code (never a model to use)."""
import argparse
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn as tnn

from chc import features, ml
from chc import nn as cnn
from . import data, metrics
from .train import Bank
from . import train

HEAD = 96          # channels of the side network
TAPPED_SHARE = 0.5  # share of training windows from songs with taps
THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def settings_of(path: Path, ck: dict) -> dict:
    """The decoding the base model charts with: its calibrated settings plus, for the app's own
    model, the hold rule and threshold chosen for that file (chc.ml)."""
    out = dict(ck.get("decode") or {})
    if path.resolve() == (ml.MODEL_DIR / "guitar.pt").resolve():
        tag = ml.model_tag("guitar")
        out |= ml.PLAY_HOLDS.get(tag, {})
        if tag in ml.PLAY_THR:
            out["thr"] = ml.PLAY_THR[tag]
    return out


def decoded(model, rows, layout, kind, settings, device, ext=None):
    """Once per song, what doesn't change while the head learns: its features, which of the
    model's notes match a real note, and whether that real note is a tap."""
    out = []
    for i, s in rows:
        feats = data.load_feats(layout, i, s, kind, ext)
        prob = cnn.predict(model, feats, device)
        notes = ml.decode_fretted(data.base(kind), prob, **settings)
        times = np.array([n[0] for n in notes])
        tapped = data.taps(s, kind)
        pairs = []  # (frame of our note, the real note there is a tap)
        for n in s["notes"][data.base(kind)]:
            if not len(times):
                break
            j = int(np.argmin(abs(times - n[0])))
            if abs(times[j] - n[0]) <= metrics.TOL:
                pairs.append((int(round(times[j] * features.FPS)), data.is_tap(tapped, n[0])))
        out.append((feats, pairs))
    return out


def tap_scores(model, songs, device) -> dict:
    """threshold -> (precision, recall, F1) of the tap calls on matched notes."""
    counts = {t: [0, 0, 0] for t in THRESHOLDS}
    for feats, pairs in songs:
        p = cnn.predict(model, feats, device, tail=True)[:, -1]
        for fr, true in pairs:
            here = p[max(0, fr - 2): fr + 3].max()
            for t, acc in counts.items():
                pred = here > t
                if pred or true:
                    acc[0 if pred and true else 1 if pred else 2] += 1
    return {t: data.prf(*c) for t, c in counts.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--batch", type=int, default=6)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--base", default="models/guitar.pt")
    ap.add_argument("--out", default="models/v3/guitar_taphead.pt")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    base_path, out = Path(args.base), Path(args.out)
    base = torch.load(base_path, map_location="cpu", weights_only=False)
    if base.get("tap"):
        raise SystemExit(f"{base_path} already has a tap output")
    kind = base["kind"]
    if args.smoke:
        args.steps, args.batch, train.WIN = 3, 2, 512
        if out.resolve().parent == (ml.MODEL_DIR / "v3").resolve():
            raise SystemExit("--smoke needs its own --out, away from the real models")
    else:
        train.WIN = base.get("win", 1024)

    model = cnn.NoteNet(kind, base["hidden"], base["state"]["out.weight"].shape[0], base.get("context", False),
                        base.get("down", cnn.DOWN), base.get("layers", 0), base.get("wide", 1), HEAD,
                        base.get("ext_dim", 0))
    missing, unexpected = model.load_state_dict(base["state"], strict=False)
    if unexpected or any(not k.startswith("tap_head.") for k in missing):
        raise SystemExit(f"{base_path} doesn't fit: {missing} {unexpected}")
    model.tail = cnn.TAP
    model.to(device).eval()  # frozen part stays in eval mode: no dropout, batch norm untouched
    model.requires_grad_(False)
    model.tap_head.requires_grad_(True)

    layout = data.Layout(base.get("data", "v3"), base.get("dm_src", "sw"))
    index = layout.index()
    clean, dm, val_dm, _ = train.split_items(layout, kind, index)
    test = [(i, s) for i, s in enumerate(index) if data.base(kind) in s["notes"] and data.split_of(s) == "test"
            and layout.dm(i, s, kind).exists()]
    has = lambda rows: [x for x in rows if len(data.taps(x[1], kind))]
    ext = base.get("ext")  # a better-ears base model also needs what MERT heard, for every song used
    if ext:
        heard = lambda rows, src: [(i, s) for i, s in rows if data.ext_path(s, src, ext).exists()]
        clean, dm = heard(clean, "clean"), heard(dm, layout.dm_src)
        val_dm, test = heard(val_dm, layout.dm_src), heard(test, layout.dm_src)
    if args.smoke:
        clean, dm, val_dm, test = has(clean)[:2], has(dm)[:2], has(val_dm)[:1], has(test)[:1]
    print(f"{len(clean)} original-stem + {len(dm)} {layout.dm_src}-stem train songs "
          f"({len(has(dm))} with taps), {len(val_dm)} val, {len(test)} test", flush=True)
    n_ch = base["state"]["out.weight"].shape[0] + 1
    def bank(items, path, src):
        heard = (lambda i, s: data.ext_path(s, src, ext)) if ext else None
        return Bank(kind, items, path, n_ch, pitch_aug=base.get("pitch_aug", 0), tap=True, ext=heard)
    banks, weights = [], []
    for items, path, src, share in ((clean, layout.clean, "clean", 0.4), (dm, layout.dm, layout.dm_src, 0.6)):
        for rows, part in ((items, 1 - TAPPED_SHARE), (has(items), TAPPED_SHARE)):
            if rows:
                banks.append(bank(rows, path, src))
                weights.append(share * part)
    weights = np.array(weights) / sum(weights)

    settings = settings_of(base_path, base)
    val = decoded(model, val_dm, layout, kind, settings, device, ext)
    print(f"val: {sum(len(p) for _, p in val)} matched notes, {sum(t for _, p in val for _, t in p)} of them taps", flush=True)

    rng = np.random.default_rng(0)
    head = model.tap_head
    opt = torch.optim.AdamW(head.parameters(), lr=args.lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=args.steps, pct_start=0.1)
    bce = tnn.BCEWithLogitsLoss(pos_weight=torch.tensor(3.0, device=device), reduction="none")
    amp = lambda: torch.autocast(device, dtype=torch.bfloat16, enabled=device == "cuda")
    best_f, run, t0, start = -1.0, 0.0, time.time(), 1

    def save(thr):
        state = {k: v.cpu() for k, v in model.state_dict().items()}
        changed = [k for k, v in base["state"].items() if not torch.equal(state[k], v.cpu())]
        if changed:
            raise SystemExit(f"the frozen model changed: {changed[:5]}")
        out.parent.mkdir(parents=True, exist_ok=True)
        torch.save(base | {"state": state, "tap": True, "tap_head": HEAD, "decode": settings | {"tap": thr},
                           "init": str(base_path)}, out)

    snap = out.with_name(out.stem + ".resume.pt")
    if snap.exists() and not args.smoke:
        st = torch.load(snap, map_location=device, weights_only=False)
        if st["steps"] == args.steps:
            head.load_state_dict(st["head"])
            opt.load_state_dict(st["opt"])
            sched.load_state_dict(st["sched"])
            rng.bit_generator.state = st["rng"]
            best_f, run, start = st["best_f"], st["run"], st["step"] + 1
            print(f"resuming at step {start}", flush=True)

    for step in range(start, args.steps + 1):
        head.train()
        xs, ys, _, _ = zip(*(banks[rng.choice(len(banks), p=weights)].window(rng) for _ in range(args.batch)))
        x = torch.from_numpy(np.stack(xs)).to(device)
        y = torch.from_numpy(np.stack(ys)).to(device)
        x = x + 0.05 * torch.randn_like(x)
        with torch.no_grad(), amp():
            z = model.trunk(x)
        with amp():
            logits = model.taps(z.float())[..., 0]
        notes = (y[..., :cnn.n_lanes(kind)].amax(dim=-1) > 0.4).float()
        loss = (bce(logits.float(), (y[..., -1] > 0.4).float()) * notes).sum() / notes.sum().clamp(min=1.0)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        tnn.utils.clip_grad_norm_(head.parameters(), 1.0)
        opt.step()
        sched.step()
        run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
        if step % 100 == 0 or args.smoke:
            print(f"step {step} loss {run:.4f} {time.time() - t0:.0f}s", flush=True)
        if step % 1000 == 0 or step == args.steps:
            head.eval()
            scores = tap_scores(model, val, device)
            thr = max(scores, key=lambda t: scores[t][2])
            p, r, f = scores[thr]
            print(f"  VAL tap threshold {thr}: P {p:.3f} R {r:.3f} F1 {f:.3f}", flush=True)
            if f > best_f:
                best_f = f
                save(thr)
        if step < args.steps and not args.smoke and (step % 500 == 0 or (step % 100 == 0 and data.paused())):
            torch.save({"head": head.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                        "rng": rng.bit_generator.state, "best_f": best_f, "run": run, "step": step,
                        "steps": args.steps}, snap)
            if data.paused():
                print(f"paused at step {step}", flush=True)
                raise SystemExit(3)
    snap.unlink(missing_ok=True)

    ck = torch.load(out, map_location=device, weights_only=False)
    model = cnn.from_checkpoint(ck, device)
    thr = ck["decode"]["tap"]
    p, r, f = tap_scores(model, decoded(model, test, layout, kind, settings, device, ext), device)[thr]
    print(f"TEST ({len(test)} songs) tap threshold {thr}: P {p:.3f} R {r:.3f} F1 {f:.3f}")
    print(f"FINAL best val tap F1 {best_f:.3f} -> {out}", flush=True)


if __name__ == "__main__":
    main()
