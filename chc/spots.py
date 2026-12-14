"""Check spots: the moments of a RockWizard chart its model was least sure about.

The owner steps through them in the note highway and either fixes the chart there (chc.fixes) or
says it looks right. Both are logged to data/fixes.jsonl, so the models can later learn from the
exact moments a person checked (and only those: the rest of the app's chart is never training data).

A spot is one of:
  note     the model only just decided there is a note here (maybe it shouldn't be)
  frets    a note the model was torn between lanes on (maybe the wrong frets, or a hit on the wrong pad)
  missing  the model nearly put a note here and didn't (maybe one is missing)

Spots are worked out from the model's frame-by-frame output: when a chart is made (pipeline), or for
an older chart by running the models on its stems again (pipeline.find_spots). They're kept next to
the chart in rockwizard_spots.json, which goes when the chart is made again."""
import json
import time
from pathlib import Path

import numpy as np

from . import features, nn, preview

FILE = "rockwizard_spots.json"
PER_PART = 25        # spots offered per part
GAP = 1.5            # seconds between spots, so each one is its own moment
NEAR = 0.25          # how far from the threshold (in model probability) still counts as unsure
WIN = 3              # frames either side of a note the model's output is read over
LOOK_LOW = 0.6       # "missing" candidates: model peaks above this share of the threshold
DRUM_COLS = {0: [0], 1: [1], 2: [2, 3], 3: [4, 5], 4: [6, 7]}  # chart lane -> drum model columns


def _close(p: float, thr: float) -> float:
    """1 when p sits right on the threshold, falling to 0 at NEAR away from it."""
    return max(0.0, 1.0 - abs(p - thr) / NEAR)


def _torn(margin: float) -> float:
    """1 when the model's two answers were equally likely, 0 once one led by NEAR."""
    return max(0.0, 1.0 - margin / NEAR)


def _bits(mask: int, n: int = 5) -> list:
    return [b for b in range(n) if mask & (1 << b)]


def _frames(prob: np.ndarray, f: int) -> np.ndarray:
    return prob[max(0, f - WIN): f + WIN + 1]


def fretted(prob: np.ndarray, thr: float, chart: list, offset: float = 0.0) -> list:
    """Guitar or bass. chart: [[time, mask, hold, tick], ...] from chc.preview (bit 5 = open)."""
    lanes_p = prob[:, :5]
    onset = prob[:, 13] if prob.shape[1] >= 14 else lanes_p.max(axis=1)
    out, times = [], []
    for t, mask, *_ in chart:
        f = int(round((t - offset) * features.FPS))
        if f < 0 or f >= len(prob):
            continue
        times.append(t)
        w = _frames(prob, f)
        note_u = _close(float(_frames(onset[:, None], f).max()), thr)
        if note_u > 0:
            out.append({"t": round(t, 3), "kind": "note", "u": round(note_u, 3)})
        # how close the model was to another answer: the last lane taken against the next one, and
        # one note against two or three. (Not the chart's lanes against the likeliest ones: the
        # decoder moves frets to follow the melody, so those differ on purpose.)
        size = len(_bits(mask))
        if size and not mask & 32:
            seg = np.sort(w[:, :5].max(axis=0))[::-1]
            fret_u = _torn(float(seg[min(size, 4) - 1] - seg[min(size, 4)]))
            if prob.shape[1] >= 13:
                sizes = np.sort(w[:, 10:13].max(axis=0))[::-1]
                fret_u = max(fret_u, _torn(float(sizes[0] - sizes[1])))
            if fret_u > 0:
                out.append({"t": round(t, 3), "kind": "frets", "u": round(fret_u, 3)})
    times = np.array(sorted(times))
    for fr, _, p in nn.pick(onset[:, None], thr * LOOK_LOW):
        if p >= thr:
            continue
        t = fr / features.FPS + offset
        if len(times) and np.abs(times - t).min() < 0.08:
            continue
        out.append({"t": round(t, 3), "kind": "missing", "u": round(_close(p, thr), 3)})
    return out


def drums(prob: np.ndarray, thr: float, chart: list, offset: float = 0.0) -> list:
    """Drums: masks have bit 0 the kick and bits 1-4 red, yellow, blue, green."""
    def lane_p(w, lane):
        return float(w[:, DRUM_COLS[lane]].max())
    out, times = [], []
    for t, mask, *_ in chart:
        f = int(round((t - offset) * features.FPS))
        if f < 0 or f >= len(prob):
            continue
        times.append(t)
        w = _frames(prob, f)
        hit = _bits(mask)
        note_u = max((_close(lane_p(w, l), thr) for l in hit), default=0.0)
        miss = [l for l in range(5) if l not in hit and thr * LOOK_LOW <= lane_p(w, l) < thr]
        miss_u = max((_close(lane_p(w, l), thr) for l in miss), default=0.0)
        if note_u > 0:
            out.append({"t": round(t, 3), "kind": "note", "u": round(note_u, 3)})
        if miss_u > 0:
            out.append({"t": round(t, 3), "kind": "frets", "u": round(miss_u, 3)})
    times = np.array(sorted(times))
    for fr, _, p in nn.pick(prob, thr * LOOK_LOW):
        if p >= thr:
            continue
        t = fr / features.FPS + offset
        if len(times) and np.abs(times - t).min() < 0.06:
            continue
        out.append({"t": round(t, 3), "kind": "missing", "u": round(_close(p, thr), 3)})
    return out


def pick(cands: list, n: int = PER_PART) -> list:
    """Up to n of the least-sure candidates, at least GAP apart, in song order. The kinds take turns,
    so a part with many close fret calls still gets asked about doubtful and missing notes."""
    queues = [sorted((c for c in cands if c["kind"] == k and c["u"] >= 0.2), key=lambda c: -c["u"])
              for k in ("missing", "note", "frets")]
    chosen = []
    while len(chosen) < n and any(queues):
        for q in queues:
            while q and len(chosen) < n:
                c = q.pop(0)
                if all(abs(c["t"] - o["t"]) >= GAP for o in chosen):
                    chosen.append(c)
                    break
    return sorted(chosen, key=lambda c: c["t"])


def save(folder: Path, probs: dict, offset: float = 0.0, models: dict | None = None) -> dict:
    """probs: {part: (frame probabilities, threshold)} from chc.ml (ml.last). offset: seconds the
    chart's times sit after the audio the model heard (the intro bars added when charting)."""
    folder = Path(folder)
    chart = preview.notes(folder)["parts"]
    out = {}
    for part, (prob, thr) in probs.items():
        if part not in chart or prob is None:
            continue
        find = drums if part == "drums" else fretted
        out[part] = pick(find(prob, float(thr), chart[part], offset))
    data = {"made": round(time.time()), "models": models or {}, "spots": out}
    (folder / FILE).write_text(json.dumps(data), encoding="utf-8")
    return data


def load(folder: Path) -> dict | None:
    """The song's spots file, or None when it has none yet."""
    try:
        return json.loads((Path(folder) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
