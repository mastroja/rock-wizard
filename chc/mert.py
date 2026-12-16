"""MERT-v1-330M, a music model pre-trained on many thousands of hours of music (m-a-p, CC BY-NC 4.0),
as better ears for the note models: what it hears, frame by frame, next to the spectrograms.

It is HuBERT-large with the "stable" layer norm, so it is written out here in plain PyTorch rather
than through its own remote code (which needs an older transformers). The weights are read from
the original pytorch_model.bin with torch.load(weights_only=True); nothing is executed from it.

  hear(wave, sr) -> (frames at 75 per second, 1024) per chosen layer group, averaged over the group

Audio is heard in CHUNK-second pieces with CONTEXT seconds either side (it was trained on short
clips, and attention over a whole song would not fit), keeping each piece's middle."""
import math
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

DIR = Path(__file__).resolve().parent.parent / "models" / "mert" / "MERT-v1-330M"
SR = 24000
RATE = 75.0          # output frames per second (320-sample hop)
CHUNK, CONTEXT = 10.0, 2.5
D, HEADS, LAYERS = 1024, 16, 24
CONV = [(512, 10, 5)] + [(512, 3, 2)] * 4 + [(512, 2, 2)] * 2


class _Conv(nn.Module):
    def __init__(self, cin, cout, k, s, norm):
        super().__init__()
        self.conv = nn.Conv1d(cin, cout, k, s, bias=False)
        self.layer_norm = nn.GroupNorm(cout, cout) if norm else None

    def forward(self, x):
        x = self.conv(x)
        if self.layer_norm is not None:
            x = self.layer_norm(x)
        return F.gelu(x)


class _Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.q_proj, self.k_proj, self.v_proj, self.out_proj = (nn.Linear(D, D) for _ in range(4))

    def forward(self, x):
        B, T, _ = x.shape
        q, k, v = (p(x).view(B, T, HEADS, D // HEADS).transpose(1, 2) for p in (self.q_proj, self.k_proj, self.v_proj))
        y = F.scaled_dot_product_attention(q, k, v)  # scale 1/sqrt(head dim), as HuBERT's
        return self.out_proj(y.transpose(1, 2).reshape(B, T, D))


class _FeedForward(nn.Module):
    def __init__(self):
        super().__init__()
        self.intermediate_dense = nn.Linear(D, 4 * D)
        self.output_dense = nn.Linear(4 * D, D)

    def forward(self, x):
        return self.output_dense(F.gelu(self.intermediate_dense(x)))


class _Layer(nn.Module):  # pre-norm ("stable layer norm") transformer layer
    def __init__(self):
        super().__init__()
        self.attention = _Attention()
        self.layer_norm = nn.LayerNorm(D, eps=1e-5)
        self.feed_forward = _FeedForward()
        self.final_layer_norm = nn.LayerNorm(D, eps=1e-5)

    def forward(self, x):
        x = x + self.attention(self.layer_norm(x))
        return x + self.feed_forward(self.final_layer_norm(x))


class _PosConv(nn.Module):
    def __init__(self):
        super().__init__()
        self.weight_g = nn.Parameter(torch.ones(1, 1, 128))
        self.weight_v = nn.Parameter(torch.zeros(D, D // 16, 128))
        self.bias = nn.Parameter(torch.zeros(D))

    def forward(self, x):  # (B, T, D)
        w = self.weight_g * self.weight_v / self.weight_v.norm(dim=(0, 1), keepdim=True)  # weight norm over dim 2
        y = F.conv1d(x.transpose(1, 2), w, self.bias, padding=64, groups=16)[:, :, :-1]  # even kernel: drop one
        return F.gelu(y).transpose(1, 2)


class Mert(nn.Module):
    def __init__(self):
        super().__init__()
        self.feature_extractor = nn.Module()
        self.feature_extractor.conv_layers = nn.ModuleList(
            _Conv(1 if i == 0 else CONV[i - 1][0], c, k, s, i == 0) for i, (c, k, s) in enumerate(CONV))
        self.feature_projection = nn.Module()
        self.feature_projection.layer_norm = nn.LayerNorm(512, eps=1e-5)
        self.feature_projection.projection = nn.Linear(512, D)
        self.encoder = nn.Module()
        self.encoder.pos_conv_embed = nn.Module()
        self.encoder.pos_conv_embed.conv = _PosConv()
        self.encoder.layers = nn.ModuleList(_Layer() for _ in range(LAYERS))
        self.encoder.layer_norm = nn.LayerNorm(D, eps=1e-5)

    def forward(self, wave):
        """wave (B, samples) at SR -> hidden states: [after the position embedding, layer 1, ..., layer 24]
        (the last one after the final layer norm), each (B, frames, D)."""
        x = wave[:, None]
        for conv in self.feature_extractor.conv_layers:
            x = conv(x)
        x = self.feature_projection.projection(self.feature_projection.layer_norm(x.transpose(1, 2)))
        x = x + self.encoder.pos_conv_embed.conv(x)
        out = [x]
        for k, layer in enumerate(self.encoder.layers):
            x = layer(x)
            out.append(self.encoder.layer_norm(x) if k == LAYERS - 1 else x)
        return out


def load(device="cuda", dtype=torch.float16) -> Mert:
    sd = torch.load(DIR / "pytorch_model.bin", map_location="cpu", weights_only=True)
    sd = {k: v for k, v in sd.items() if k != "masked_spec_embed"}
    sd = {k.replace("encoder.pos_conv_embed.conv.", "encoder.pos_conv_embed.conv."): v for k, v in sd.items()}
    m = Mert()
    missing, extra = m.load_state_dict(sd, strict=False)
    if missing or extra:
        raise RuntimeError(f"MERT weights don't fit: missing {missing[:5]}, unexpected {extra[:5]}")
    return m.to(device, dtype).eval()


@torch.no_grad()
def hear(model: Mert, wave: np.ndarray, sr: int, groups, device="cuda") -> list:
    """Mono audio -> for each group of layer numbers (1-24), their average, (frames at RATE, D) float32."""
    x = torch.from_numpy(np.asarray(wave, np.float32))
    if sr != SR:
        import torchaudio
        x = torchaudio.functional.resample(x, sr, SR)
    n = len(x)
    frames = max(1, int(n // 320))
    outs = [np.zeros((frames, D), np.float32) for _ in groups]
    step, ctx = int(CHUNK * SR), int(CONTEXT * SR)
    dtype = next(model.parameters()).dtype
    for a in range(0, n, step):
        lo, hi = max(0, a - ctx), min(n, a + step + ctx)
        piece = x[lo:hi].to(device, dtype)[None]
        if piece.shape[1] < 400:
            break
        hs = model(piece)
        f0 = int(round((a - lo) / 320))  # frames of context before this chunk
        keep_from, keep_to = a // 320, min(frames, (a + step) // 320)
        for g, layers in enumerate(groups):
            h = torch.stack([hs[l] for l in layers]).mean(0)[0].float().cpu().numpy()
            seg = h[f0: f0 + keep_to - keep_from]
            outs[g][keep_from: keep_from + len(seg)] = seg
    return outs


def to_frames(h: np.ndarray, n: int, fps: float) -> np.ndarray:
    """(frames at RATE, D) -> (n frames at fps, D), by linear interpolation between frame centres."""
    src = (np.arange(len(h)) * 320 + 200) / SR
    dst = np.arange(n) / fps
    j = np.clip(np.searchsorted(src, dst) - 1, 0, len(h) - 2) if len(h) > 1 else np.zeros(n, int)
    if len(h) < 2:
        return np.repeat(h[:1], n, 0)
    w = np.clip((dst - src[j]) / (src[j + 1] - src[j]), 0, 1)[:, None]
    return (h[j] * (1 - w) + h[j + 1] * w).astype(np.float32)


# What the note models were trained with (train.mert_feats): two layer groups, each brought down
# to 256 numbers by a PCA fitted on training songs and scaled to unit variance.
GROUPS = [list(range(5, 13)), list(range(13, 21))]
PCA = DIR.parent / "pca.npz"
PCA_FOR = {"mert": PCA, "mert_bass": DIR.parent / "pca_bass.npz"}  # the model file's "ext" -> its PCA


def reduce(hs, pca) -> np.ndarray:
    return np.concatenate([((h - pca[f"mean{g}"]) @ pca[f"comps{g}"]) * pca[f"scale{g}"]
                           for g, h in enumerate(hs)], 1)


def song_features(wave: np.ndarray, sr: int, n: int, fps: float, device=None, ext: str = "mert") -> np.ndarray:
    """What a note model trained with --ext mert gets next to its spectrogram: (n frames at fps,
    512) float32, for a whole stem. The music model is loaded for this and let go afterwards, so it
    doesn't keep graphics memory while the app waits (training may need it)."""
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    pca = dict(np.load(PCA_FOR[ext]))
    model = load(device, torch.float16 if device == "cuda" else torch.float32)
    try:
        h = reduce(hear(model, wave, sr, GROUPS, device), pca)
    finally:
        del model
        if device == "cuda":
            torch.cuda.empty_cache()
    return to_frames(h, n, fps).astype(np.float16).astype(np.float32)  # same rounding as the training files
