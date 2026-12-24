"""Beat tracking: network beat/downbeat activations -> beat times (dynamic programming)."""
from functools import lru_cache

import numpy as np

from . import features


def local_period(act: np.ndarray, fps: float, lo=0.30, hi=0.90, win=8.0, step=2.0) -> np.ndarray:
    """Beat period (seconds) per frame from sliding-window autocorrelation of the activation."""
    n = len(act)
    w, h = int(win * fps), int(step * fps)
    lags = np.arange(int(lo * fps), int(hi * fps) + 1)
    prior = np.exp(-0.5 * (np.log2(lags / fps / 0.5) / 0.8) ** 2)  # favour ~120 BPM
    centers, periods = [], []
    for a in range(0, max(1, n - w + h), h):
        seg = act[a:a + w] - act[a:a + w].mean()
        if len(seg) < 2 * lags[-1]:
            break
        ac = np.correlate(seg, seg, mode="full")[len(seg) - 1:]
        score = np.array([ac[l] + 0.5 * ac[min(2 * l, len(ac) - 1)] for l in lags]) * prior
        periods.append(lags[int(np.argmax(score))] / fps)
        centers.append((a + len(seg) / 2) / fps)
    if not periods:
        return np.full(n, 0.5)
    periods = np.array(periods)
    k = 3  # median smoothing over neighbouring windows
    sm = np.array([np.median(periods[max(0, i - k):i + k + 1]) for i in range(len(periods))])
    return np.interp(np.arange(n) / fps, centers, sm)


def track(beat: np.ndarray, down: np.ndarray, fps: float = features.FPS, tightness=6.0,
          beats_per_bar=4):
    """Return (beat_times, downbeat_times) in seconds from per-frame probabilities."""
    act = np.convolve(beat, np.hanning(5) / np.hanning(5).sum(), mode="same")
    n = len(act)
    period = local_period(act, fps) * fps  # in frames
    score = np.full(n, -1e9)
    prev = np.full(n, -1, dtype=int)
    for i in range(n):
        p = period[i]
        j0, j1 = int(i - 1.5 * p), int(i - 0.6 * p)
        best, arg = 0.0, -1
        if j1 >= 0:
            js = np.arange(max(0, j0), j1 + 1)
            if len(js):
                pen = tightness * np.log((i - js) / p) ** 2
                cand = score[js] - pen
                k = int(np.argmax(cand))
                best, arg = cand[k], int(js[k])
        if arg >= 0 and best > 0:
            score[i], prev[i] = act[i] + best, arg
        else:
            score[i] = act[i]
    tail = int(max(1, 1.5 * period[-1]))
    i = int(np.argmax(score[-tail:]) + n - tail)
    path = []
    while i >= 0:
        path.append(i)
        i = prev[i]
    path = np.array(path[::-1])
    path = path[act[path] > 0.05] if len(path) > 8 else path
    beats = path / fps
    if len(path) == 0:
        return np.array([]), np.array([])
    dsum = [down[path[k::beats_per_bar]].sum() for k in range(beats_per_bar)]
    phase = int(np.argmax(dsum))
    return beats, beats[phase::beats_per_bar]


# ---------- one tempo reading for the whole song ----------
# track() works the tempo out afresh every few seconds, so it can slip between a song's tempo and half,
# double or two thirds of it part-way through. track_song() finds the single most likely path through
# the whole song instead: tempo and place in the bar together, where a change of tempo has to be earned.
LO, HI = 60, 210        # beats per minute
CHANGE = 1000.0         # how unlikely a tempo change is, beat to beat (real drift is a percent or so)
ON = 8                  # a beat is heard in the first 1/ON of its length
RANGES = ((60, 125), (115, 210))  # also tried on their own, against settling on two thirds of the tempo
CLEARLY = 0.1           # and taken when they explain this much more of the beats heard
NEAR = 0.1              # a beat may move this share of its length to the peak it belongs to
HEARD = 0.5             # network output that counts as a beat heard


@lru_cache(maxsize=1)
def _path():
    """The search itself, compiled on first use (numba comes with librosa)."""
    from numba import njit

    @njit(cache=True)
    def path(n, bars, T, w, quiet, downs, beats_, change, start):
        # quiet, downs, beats_: running sums of how well each frame fits no beat, a downbeat, another beat
        m = len(T)
        V = np.full((n + 1, bars, m), -1e18)            # best score with a beat of length T[j] starting at frame t
        back = np.full((n + 1, bars, m), -1, np.int16)  # the length of the beat before it, -1 for the first
        end = np.empty(m)
        for t in range(n + 1):
            for q in range(bars):
                for j in range(m):
                    V[t, q, j] = quiet[t] + start
            for q in range(bars if t else 0):
                on = downs if q == 0 else beats_
                top = -1e18
                for i in range(m):
                    k = t - T[i]
                    end[i] = -1e18
                    if k >= 0:
                        e = min(k + w[i], n)
                        end[i] = V[k, q, i] + on[e] - on[k] + quiet[t] - quiet[e]
                    top = max(top, end[i])
                nq = (q + 1) % bars
                for j in range(m):
                    best, arg = V[t, nq, j], -1
                    if top > best:
                        for i in range(m):
                            x = end[i] + change[i, j]
                            if x > best:
                                best, arg = x, i
                    V[t, nq, j], back[t, nq, j] = best, arg
        top, at, q, i = -1e19, 0, 0, 0
        for t in range(max(0, n - T[m - 1]), n):  # the last beat runs past the end
            for b in range(bars):
                on = downs if b == 0 else beats_
                for j in range(m):
                    if t + T[j] >= n:
                        e = min(t + w[j], n)
                        x = V[t, b, j] + on[e] - on[t] + quiet[n] - quiet[e]
                        if x > top:
                            top, at, q, i = x, t, b, j
        out = [(at, q)]
        while back[at, q, i] >= 0:
            p = back[at, q, i]
            at, q, i = at - T[p], (q - 1) % bars, p
            out.append((at, q))
        return out[::-1]
    return path


def _one_path(beat, down, fps, lo, hi, bars):
    n = len(beat)
    b, d = np.clip(beat, 1e-3, 1 - 1e-3), np.clip(np.minimum(down, beat), 1e-3, 1 - 1e-3)
    total = lambda x: np.r_[0.0, np.cumsum(x)]
    T = np.arange(int(np.ceil(60 * fps / hi)), int(60 * fps / lo) + 1)
    change = -CHANGE * np.abs(T[None, :] / T[:, None] - 1)
    change -= np.log(np.exp(change).sum(1, keepdims=True))
    found = _path()(n, bars, T.astype(np.int64), np.maximum(1, np.round(T / ON)).astype(np.int64),
                    total(np.log((1 - b) / (ON - 1) + 1e-9)), total(np.log(d)), total(np.log(np.clip(b - d, 1e-3, 1))),
                    change, -np.log(len(T) * bars))
    at = np.array([x for x, _ in found], float)
    length = np.median(np.diff(at)) if len(at) > 1 else fps / 2
    near, clear = max(3, int(round(length * NEAR))), np.zeros(len(at), bool)
    for i, (x, _) in enumerate(found):  # each beat onto the clearest peak beside it
        peaks = [k for k in range(max(1, x - near), min(n - 1, x + near + 1))
                 if beat[k] > 0.15 and beat[k - 1] <= beat[k] >= beat[k + 1]]
        if peaks:
            g = max(peaks, key=lambda k: beat[k] * (1 - 0.5 * abs(k - x) / near))
            y0, y1, y2 = beat[g - 1:g + 2]
            bend = y0 - 2 * y1 + y2  # and between frames, half a frame at most
            at[i], clear[i] = g + (0.5 * (y0 - y2) / bend if bend < -1e-6 else 0), True
    if clear.sum() > 1:  # a beat nobody plays goes evenly between the clear ones around it
        k = np.arange(len(at))
        inside = (k > k[clear][0]) & (k < k[clear][-1]) & ~clear
        at[inside] = np.interp(k[inside], k[clear], at[clear])
    return at / fps, np.array([q for _, q in found]) == 0


def _explained(beats, heard, tol=0.05) -> float:
    """How well the beats and the beats heard agree (F-measure)."""
    if len(beats) < 2 or not len(heard):
        return 0.0
    j = np.searchsorted(beats, heard)
    off = np.minimum(np.abs(heard - beats[np.clip(j, 0, len(beats) - 1)]), np.abs(heard - beats[np.clip(j - 1, 0, len(beats) - 1)]))
    return 2 * float((off <= tol).sum()) / (len(beats) + len(heard))


def track_song(beat: np.ndarray, down: np.ndarray, fps: float = features.FPS, beats_per_bar=4):
    """The same as track(), with one steady reading of the tempo for the whole song."""
    from . import nn
    beat, down = np.asarray(beat, float), np.asarray(down, float)
    if len(beat) < 10 * fps:
        return track(beat, down, fps, beats_per_bar=beats_per_bar)
    heard = np.array([f / fps for f, _, _ in nn.pick(beat[:, None], HEARD)])
    best, down_at = _one_path(beat, down, fps, LO, HI, beats_per_bar)
    top = _explained(best, heard) + CLEARLY
    for lo, hi in RANGES:
        b, d = _one_path(beat, down, fps, lo, hi, beats_per_bar)
        s = _explained(b, heard)
        if s > top:
            best, down_at, top = b, d, s
    return best, best[down_at]
