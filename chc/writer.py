"""The guitar writer: the half of Blaze 4 that writes a chart note by note (trained by train.big_one).

Blaze 4 is two networks in one model file. The first (chc.nn.NoteNet, as in every Blaze) hears
every frame and says how likely a note, each fret, a hold ... is there. The writer hears the same
audio but works the way a charter does: each note follows from the notes before it. They score
about the same alone but get different notes wrong, so they chart together (chart):

  1. times: a note stays if the first is very sure of it (over SURE), or fairly sure (over MAYBE)
     and the writer wrote a note there too;
  2. frets: the writer writes them at those times, with the first one's opinion of each note's
     frets and of up/same/down added to its own (WEIGHTS), several times over (SAMPLES);
  3. phrases: of all fret sequences, the one with the most expected right notes, directions and
     jumps by those samples (AGREE_DIR, AGREE_JUMP). Voting note by note breaks up melodies.

Holds, hammer-ons and taps still come from the first network (chc.ml.decode_fretted). Settings
were picked on 32 val songs. The 52 test songs, scored once (2026-12-22), against the first
network alone: exact frets 0.277 -> 0.311, right time 0.850 -> 0.859, melody shape 0.817 -> 0.812.
train.both scores it again."""
import itertools
import math

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from . import features
from . import nn as cnn

SHAPES = [c for k in (1, 2, 3) for c in itertools.combinations(range(5), k)]  # 25 fret shapes
WIN = 3072                # frames per window (about 36 s)
EDGE = 512                # frames at each window edge that are written but not kept
MAX_NOTES = 512           # notes per window (the densest windows of the library have about 440)
SUS_EDGES = np.geomspace(0.2, 10.0, 14)  # sustain bucket edges, seconds
N_SUS = len(SUS_EDGES) + 2               # 0 = no sustain, 1..15 = length buckets
START = len(SHAPES)       # the shape token before a window's first note

MAYBE, SURE = 0.25, 0.8
SHIFT = 2.5               # how far those move when the app moves its note threshold (cleaner charts,
                          # people's votes): takes off as many notes as it did with one network
WEIGHTS = (1.0, 1.5, 0.5)  # the writer, the first network's frets, its up/same/down
SAMPLES = 24
AGREE_DIR, AGREE_JUMP = 0.6, 0.3
NEAR = 0.05               # seconds: two notes this close are the same note

LOW = np.array([s[0] for s in SHAPES])
SIZE = np.array([len(s) for s in SHAPES])
HAS = np.array([[l in s for l in range(5)] for s in SHAPES], float)
MOVE = LOW[None, :] - LOW[:, None]                            # [previous shape, this shape]
BLAZE_DIR = np.where(MOVE > 0, 0, np.where(MOVE == 0, 1, 2))  # NoteNet's outputs: up, same, down


def sus_length(c: int) -> float:
    if c <= 0:
        return 0.0
    lo = SUS_EDGES[c - 2] if c >= 2 else 0.1
    hi = SUS_EDGES[c - 1] if c - 1 < len(SUS_EDGES) else 14.0
    return float(math.sqrt(lo * hi))


def gather(mem, idx):
    """mem (B, T, d), idx (B, N) frame indices -> (B, N, d)."""
    return torch.gather(mem, 1, idx.clamp(0, mem.shape[1] - 1)[..., None].expand(-1, -1, mem.shape[2]))


class Writer(nn.Module):
    def __init__(self, ears, d=384, heads=8, layers=6):
        super().__init__()
        self.ears = ears
        self.cfg = {"d": d, "heads": heads, "layers": layers, "win": WIN, "max_notes": MAX_NOTES,
                    "ears": {"kind": ears.kind, "hidden": ears.rnn.hidden_size, "n_out": ears.out.out_features,
                             "down": ears.down, "layers": ears.layers, "wide": ears.conv[0].out_channels // 16,
                             "tap_head": 0 if ears.tap_head is None else ears.tap_head[0].out_channels}}
        zdim = ears.out.in_features + ears.out.out_features
        self.mem_in = nn.Sequential(nn.LayerNorm(zdim), nn.Linear(zdim, d), nn.GELU(), nn.Linear(d, d))
        self.fpos = nn.Embedding(WIN, d)
        self.npos = nn.Embedding(MAX_NOTES + 1, d)
        self.shape_emb = nn.Embedding(len(SHAPES) + 1, d)
        self.sus_emb = nn.Embedding(N_SUS, d)
        self.flag_emb = nn.Linear(2, d)
        self.gap_emb = nn.Linear(1, d)
        layer = nn.TransformerDecoderLayer(d, heads, 4 * d, 0.1, "gelu", batch_first=True, norm_first=True)
        self.dec = nn.TransformerDecoder(layer, layers)
        self.norm = nn.LayerNorm(d)
        self.q, self.k, self.end = nn.Linear(d, d), nn.Linear(d, d), nn.Linear(d, 1)
        self.cond = nn.Linear(d, d)
        self.what_norm = nn.LayerNorm(d)
        self.head_shape = nn.Linear(d, len(SHAPES))
        self.head_sus = nn.Linear(d, N_SUS)
        self.head_flags = nn.Linear(d, 2)

    def memory(self, x):
        """Audio (B, T, F) -> what the decoder reads at every frame (B, T, d)."""
        z = self.ears.trunk(x)
        p = torch.sigmoid(self.ears.out(z))
        T = x.shape[1]
        return self.mem_in(torch.cat([z, p], -1)) + self.fpos(torch.arange(T, device=x.device))

    def inputs(self, mem, prev_frame, prev_shape, prev_sus, prev_flags):
        """The decoder's input for each step: the previous note (where, what, how long) or START."""
        N = prev_frame.shape[1]
        here = gather(mem, prev_frame) * (prev_frame >= 0)[..., None]
        last = torch.cat([torch.full_like(prev_frame[:, :1], -1), prev_frame[:, :-1]], 1)
        gap = torch.where((prev_frame >= 0) & (last >= 0), prev_frame - last, torch.zeros_like(prev_frame))
        gap = torch.log1p(gap.float().clamp(min=0))[..., None] / 4.0
        return (here + self.shape_emb(prev_shape) + self.sus_emb(prev_sus) + self.flag_emb(prev_flags.float())
                + self.gap_emb(gap) + self.npos(torch.arange(N, device=mem.device)))

    def decode(self, mem, inp, mem_pad=None):
        N = inp.shape[1]
        mask = nn.Transformer.generate_square_subsequent_mask(N, device=inp.device)
        return self.norm(self.dec(inp, mem, tgt_mask=mask, tgt_is_causal=True, memory_key_padding_mask=mem_pad))

    def when(self, h, mem, min_frame, n_frames):
        """Logits (B, N, T + 1): the next note's frame, or (last column) the end of the window.
        Frames before min_frame (B, N) and after the audio's end (n_frames, B) are ruled out."""
        T = mem.shape[1]
        logits = torch.einsum("bnd,btd->bnt", self.q(h), self.k(mem)) / math.sqrt(h.shape[-1])
        t = torch.arange(T, device=h.device)
        bad = (t[None, None, :] < min_frame[..., None]) | (t[None, None, :] >= n_frames[:, None, None])
        logits = logits.float().masked_fill(bad, -1e4)
        return torch.cat([logits, self.end(h).float()], -1)

    def what(self, h, mem, frame):
        """Shape, sustain-bucket and (hopo, tap) logits for notes placed at frame (B, N)."""
        c = self.what_norm(h + self.cond(gather(mem, frame)))
        return self.head_shape(c), self.head_sus(c), self.head_flags(c)


def pack(model: Writer) -> dict:
    """The writer as it is kept in a model file (half precision: half the size, same charts)."""
    return {"cfg": model.cfg, "state": {k: v.half().cpu() if v.is_floating_point() else v.cpu()
                                        for k, v in model.state_dict().items()}}


def unpack(ck: dict, device) -> Writer:
    e, c = ck["cfg"]["ears"], ck["cfg"]
    ears = cnn.NoteNet(e["kind"], e["hidden"], e["n_out"], False, e["down"], e["layers"], e["wide"], e["tap_head"])
    m = Writer(ears, c["d"], c["heads"], c["layers"])
    m.load_state_dict({k: v.float() if v.is_floating_point() else v for k, v in ck["state"].items()})
    return m.to(device).eval()


def windows(feats):
    """(audio, n_frames, start, first and last frame kept) for each window of a song."""
    x = features.normalize(feats)
    T, out = len(x), []
    for k, a in enumerate(range(0, max(1, T - 2 * EDGE), WIN - 2 * EDGE)):
        part = x[a:a + WIN]
        n = len(part)
        if n < WIN:
            part = np.pad(part, ((0, WIN - n), (0, 0)), constant_values=float(part.min()))
        out.append((part, n, a, 0 if k == 0 else EDGE, n if a + WIN >= T else WIN - EDGE))
    return out


def blaze_opinion(prob, times, size_bias):
    """Per note: log chance of each of the 25 shapes, and of up/same/down against the last note."""
    fr = np.clip(np.round(times * features.FPS).astype(int), 0, len(prob) - 1)
    p = np.stack([prob[np.clip(fr + o, 0, len(prob) - 1)] for o in range(-2, 3)]).max(0).astype(float)
    lanes = np.clip(p[:, :5], 1e-4, 1 - 1e-4)
    odds = np.log(lanes / (1 - lanes)) @ HAS.T
    size = p[:, 10:13] * np.array([1.0, *size_bias])
    size = np.log(size / size.sum(1, keepdims=True) + 1e-6)
    out = np.zeros((len(fr), len(SHAPES)), np.float32)
    for k in (1, 2, 3):
        x = odds[:, SIZE == k]
        x = x - x.max(1, keepdims=True)
        out[:, SIZE == k] = x - np.log(np.exp(x).sum(1, keepdims=True)) + size[:, [k - 1]]
    rel = p[:, 7:10]
    return out, np.log(rel / np.maximum(rel.sum(1, keepdims=True), 1e-6) + 1e-4).astype(np.float32)


class Stepper:
    """The writer's decoder a note at a time, remembering what it worked out for earlier notes.
    K charts are written side by side over each window's audio."""

    def __init__(self, model, mem, n_frames, K, N):
        self.m, self.heads, self.B, self.K, self.n = model, model.cfg["heads"], len(mem), K, 0
        self.mem = mem
        T, d = self.mem.shape[1], self.mem.shape[2] // self.heads
        self.keep = (torch.arange(T, device=mem.device)[None] < n_frames[:, None])[:, None, None]
        self.audio, self.past = [], []
        for layer in model.dec.layers:
            _, k, v = self._project(layer.multihead_attn, self.mem)
            self.audio.append((k, v))
            self.past.append([torch.zeros(self.B * K, self.heads, N, d, device=mem.device, dtype=k.dtype)
                              for _ in range(2)])

    def _project(self, attn, x):
        out = F.linear(x, attn.in_proj_weight, attn.in_proj_bias).chunk(3, -1)
        return [o.view(*o.shape[:-1], self.heads, -1).transpose(-3, -2) for o in out]

    def __call__(self, inp):
        x, n = inp[:, None], self.n
        for layer, (ak, av), (pk, pv) in zip(self.m.dec.layers, self.audio, self.past):
            q, k, v = self._project(layer.self_attn, layer.norm1(x))
            pk[:, :, n], pv[:, :, n] = k[:, :, 0], v[:, :, 0]
            o = F.scaled_dot_product_attention(q, pk[:, :, :n + 1].to(q.dtype), pv[:, :, :n + 1].to(q.dtype))
            x = x + layer.self_attn.out_proj(o.transpose(1, 2).flatten(-2))
            q = self._project(layer.multihead_attn, layer.norm2(x).view(self.B, self.K, -1))[0]
            o = F.scaled_dot_product_attention(q, ak, av, attn_mask=self.keep).transpose(1, 2).flatten(-2)
            x = x + layer.multihead_attn.out_proj(o).reshape(self.B * self.K, 1, -1)
            x = x + layer._ff_block(layer.norm3(x))
        self.n += 1
        return self.m.norm(x)[:, 0]


def note_input(model, mem, rows, n, last, before, prev, sus, flags):
    """The decoder's input for note n: the note before it (its frame `last`, or -1) and the gap to
    the one before that. The same sum as Writer.inputs, for one note."""
    e = model.shape_emb(prev) + model.sus_emb(sus) + model.flag_emb(flags) + model.npos.weight[n]
    e = e + mem[rows, last.clamp(min=0)] * (last >= 0)[:, None]
    gap = torch.where((last >= 0) & (before >= 0), last - before, torch.zeros_like(last))
    return e + model.gap_emb(torch.log1p(gap.float().clamp(min=0))[:, None] / 4.0)


@torch.no_grad()
def write_windows(model, x, n_frames, device, max_notes=MAX_NOTES):
    """Greedy writing of a batch of windows side by side. x (B, WIN, F) normalised audio, n_frames
    (B,). Returns per window a list of (frame, shape, sus, hopo, tap)."""
    model.eval()
    B, ac = len(x), str(device).split(":")[0]
    nf = torch.as_tensor(n_frames, device=device)
    with torch.autocast(ac, dtype=torch.bfloat16, enabled=ac == "cuda"):
        mem = model.memory(x)
    step = Stepper(model, mem.float(), nf, 1, max_notes)
    row, T = torch.arange(B, device=device), step.mem.shape[1]
    last = before = torch.full((B,), -1, device=device)
    prev, sus = torch.full((B,), START, device=device), torch.zeros(B, dtype=torch.long, device=device)
    flags, done = torch.zeros(B, 2, device=device), torch.zeros(B, dtype=torch.bool, device=device)
    out = [[] for _ in range(B)]
    for n in range(max_notes):
        h = step(note_input(model, step.mem, row, n, last, before, prev, sus, flags))
        at = model.when(h[:, None], step.mem, (last + 1).clamp(min=0)[:, None], nf)[:, 0].argmax(-1)
        done = done | (at >= T)
        if bool(done.all()):
            break
        at = at.clamp(max=T - 1)
        s_log, u_log, g_log = model.what(h[:, None], step.mem, at[:, None])
        prev, sus, flags = s_log[:, 0].argmax(-1), u_log[:, 0].argmax(-1), (g_log[:, 0] > 0).float()
        before, last = last, torch.where(done, last, at)  # a finished window's row is never read
        for b, f, s, u, (ho, ta), over in zip(range(B), at.tolist(), prev.tolist(), sus.tolist(),
                                              flags.int().tolist(), done.tolist()):
            if not over:
                out[b].append((f, s, u, ho, ta))
    return out


def write_song(model, feats: np.ndarray, device, batch=8):
    """The writer alone on a whole song: overlapping windows written side by side, each keeping the
    middle of its overlap. Returns [(time_s, shape, sustain_s, hopo, tap)] sorted by time."""
    wins, notes = windows(feats), []
    for j in range(0, len(wins), batch):
        part = wins[j:j + batch]
        xb = torch.from_numpy(np.stack([w[0] for w in part])).to(device)
        for (_, _, a, lo, hi), ns in zip(part, write_windows(model, xb, [w[1] for w in part], device)):
            notes += [((a + f) / features.FPS, s, sus_length(u), h, t) for f, s, u, h, t in ns if lo <= f < hi]
    notes.sort()
    return notes


@torch.no_grad()
def write_frets(model, wins, device, samples=SAMPLES, seed=0):
    """wins: (audio, n_frames, note frames, shape opinion, direction opinion) each.
    -> (windows, samples, notes) shapes, drawn from the two models' joint opinion."""
    B, N = len(wins), max(len(w[2]) for w in wins)
    rows = torch.arange(B, device=device).repeat_interleave(samples)
    fr = torch.zeros(B, N, dtype=torch.long, device=device)
    shape_p = torch.zeros(B, N, len(SHAPES), device=device)
    dir_p = torch.zeros(B, N, 3, device=device)
    for j, (_, _, f, u, r) in enumerate(wins):
        fr[j, :len(f)], shape_p[j, :len(f)] = torch.as_tensor(f, device=device), torch.as_tensor(u, device=device)
        dir_p[j, :len(f)] = torch.as_tensor(r, device=device)
    fr, shape_p, dir_p = fr[rows], shape_p[rows], dir_p[rows]
    moves = torch.as_tensor(BLAZE_DIR, device=device)
    gen = torch.Generator(device).manual_seed(seed)
    out = torch.zeros(B * samples, N, dtype=torch.long, device=device)
    w_big, w_shape, w_dir = WEIGHTS
    ac = str(device).split(":")[0]
    with torch.autocast(ac, dtype=torch.bfloat16, enabled=ac == "cuda"):
        x = torch.from_numpy(np.stack([w[0] for w in wins])).to(device)
        step = Stepper(model, model.memory(x), torch.tensor([w[1] for w in wins], device=device), samples, N)
        prev = torch.full((B * samples,), START, device=device)
        sus, flags = torch.zeros_like(prev), torch.zeros(B * samples, 2, device=device)
        none = torch.full_like(prev, -1)
        for n in range(N):
            last, before = (fr[:, n - k] if n >= k else none for k in (1, 2))
            h = step(note_input(model, step.mem, rows, n, last, before, prev, sus, flags))
            c = model.what_norm(h + model.cond(step.mem[rows, fr[:, n]]))
            s = w_big * torch.log_softmax(model.head_shape(c).float(), -1) + w_shape * shape_p[:, n]
            if n:
                s = s + w_dir * torch.gather(dir_p[:, n], 1, moves[prev])
            prev = torch.multinomial(torch.softmax(s, -1), 1, generator=gen)[:, 0]
            out[:, n] = prev
            sus, flags = model.head_sus(c).argmax(-1), (model.head_flags(c) > 0).float()
    return out.view(B, samples, N).cpu().numpy()


def phrase(y):
    """y (samples, notes) -> one shape per note: see 3. at the top (a Viterbi pass)."""
    votes = np.eye(len(SHAPES))[y].mean(0)
    if y.shape[1] < 2:
        return votes.argmax(-1)
    d = LOW[y[:, 1:]] - LOW[y[:, :-1]]
    jump = np.stack([(d == k - 4).mean(0) for k in range(9)], 1)
    way = np.stack([(np.sign(d) == k - 1).mean(0) for k in range(3)], 1)
    best, back = votes[0], []
    for t in range(1, len(votes)):
        z = best[:, None] + AGREE_DIR * way[t - 1][np.sign(MOVE) + 1] + AGREE_JUMP * jump[t - 1][MOVE + 4]
        j = z.argmax(0)
        back.append(j)
        best = z[j, np.arange(len(SHAPES))] + votes[t]
    path = [int(best.argmax())]
    for j in reversed(back):
        path.append(int(j[path[-1]]))
    return np.array(path[::-1])


def note_times(prob, written, stricter=0.0, alone=None):
    """The first network's peaks that are kept, in seconds: see 1. at the top. written: the writer's
    note times. stricter: how far the app's note threshold is from its usual place; alone: how sure
    the first network must be when the writer has nothing there, instead of SURE."""
    maybe, very = (min(0.95, max(low, v + SHIFT * stricter)) for v, low in ((MAYBE, 0.05), (SURE, 0.3)))
    peaks = cnn.pick(prob[:, :5].max(1, keepdims=True), maybe if alone is None else min(maybe, alone))
    t = np.array([f for f, _, _ in peaks], float) / features.FPS
    sure = np.array([c for _, _, c in peaks], float)
    also, free = np.zeros(len(t), bool), np.ones(len(t), bool)
    for w in np.asarray(written, float):  # one to one, nearest first
        if len(t):
            k = int(np.argmin(np.where(free, abs(t - w), 1e9)))
            if free[k] and abs(t[k] - w) <= NEAR:
                free[k], also[k] = False, True
    return t[(sure > (very if alone is None else alone)) | also]


def chart(model, prob, feats, device, size_bias=(1.0, 1.0), stricter=0.0, alone=None, samples=SAMPLES, batch=8):
    """A whole song, from the first network's outputs and the audio features both hear:
    [(frame, lanes)]."""
    times = note_times(prob, [n[0] for n in write_song(model, feats, device, batch)], stricter, alone)
    if not len(times):
        return []
    shapes, moves = blaze_opinion(prob, times, size_bias)
    fr = np.round(times * features.FPS).astype(int)
    y, wins = np.zeros((samples, len(times)), int), []
    for x, n, a, lo, hi in windows(feats):
        ix = np.where((fr >= a) & (fr < a + n))[0][:MAX_NOTES]
        if len(ix):
            f = fr[ix] - a
            wins.append(((x, n, f, shapes[ix], moves[ix]), ix, (f >= lo) & (f < hi)))
    for j in range(0, len(wins), batch):
        got = write_frets(model, [w[0] for w in wins[j:j + batch]], device, samples, seed=j)
        for (_, ix, mine), s in zip(wins[j:j + batch], got):
            y[:, ix[mine]] = s[:, :len(ix)][:, mine]
    return [(int(f), SHAPES[int(s)]) for f, s in zip(fr, phrase(y))]
