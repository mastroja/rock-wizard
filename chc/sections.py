"""Section feedback: say what's off in a stretch of a RockWizard chart, in your own words, and have
just that stretch charted again the way you asked ("the chorus at 1:40 is way too busy, too many
notes between the chords").

When a chart is made (or its check spots found) the app keeps what the models heard, frame by frame,
next to the song (FILE), so a section can be charted again in a moment without listening again.
What someone writes is read for a place (a time like 1:40 or 1:40-2:05, or a section name like
"second chorus") and for what's wrong (NUDGES: too busy, chords too big, holds too long, ...).
Each nudge moves the decoding settings of that one stretch a step (more steps for "way too ...");
the model's output itself is the same.

The new notes come back as a proposal: the note highway shows them in place of the old ones as
unsaved fixes, to hear and keep, try stronger or weaker, or undo. Kept, they are saved like any
tap-to-fix (chc.fixes, marked "section") and so are moments a person looked at, which the models
may later learn from. Every request is also written to data/section_notes.jsonl, with the words
as typed, so the ones the app couldn't turn into a change can be read later."""
import json
import re
import time
from pathlib import Path

import numpy as np

from . import feedback, ml

FILE = "rockwizard_heard.npz"
NOTES_LOG = Path(__file__).resolve().parent.parent / "data" / "section_notes.jsonl"
DEFAULT_SPAN = 12.0  # seconds a section runs from a lone time like "1:40" when no named section holds it
MAX_STEP = 4

# what can be asked for: name -> (what the app calls it, which parts it applies to)
NUDGES = {
    "busy": ("Fewer notes", ("guitar", "bass", "drums")),
    "sparse": ("More notes", ("guitar", "bass", "drums")),
    "between": ("Fewer notes between chords", ("guitar", "bass")),
    "chords_big": ("Smaller chords", ("guitar", "bass")),
    "chords_small": ("Bigger chords", ("guitar", "bass")),
    "holds_long": ("Shorter holds", ("guitar", "bass")),
    "holds_short": ("Longer holds", ("guitar", "bass")),
    "hopos_many": ("Fewer hammer-ons", ("guitar", "bass")),
    "hopos_few": ("More hammer-ons", ("guitar", "bass")),
    "taps_many": ("Fewer taps", ("guitar",)),
    "taps_few": ("More taps", ("guitar",)),
    "frets_jumpy": ("Frets follow the melody more", ("guitar", "bass")),
}
SAVED_ONLY = {"hopos_many", "hopos_few", "taps_many", "taps_few"}  # understood, but a fix can't change markers yet
OPPOSITE = {"busy": "sparse", "chords_big": "chords_small", "holds_long": "holds_short",
            "hopos_many": "hopos_few", "taps_many": "taps_few"}
OPPOSITE |= {b: a for a, b in OPPOSITE.items()}

# words -> nudge, checked in order (the first pattern that matches a clause wins for that nudge)
_N = r"(?:notes?|gems?)"
RULES = [
    ("between", r"between (?:the |all the |each )?(?:chords|power ?chords|strums)|in between|filler|fill(?:er)? notes"),
    ("chords_big", r"chords? (?:are |is |look |feel )?too (?:big|wide|full|thick)|too many (?:chords|3|three|triple)|too many (?:big |full )?chords|(?:fewer|less) chords|single notes? not chords"),
    ("chords_small", r"(?:needs?|want|more|bigger) (?:more |bigger )?chords|too few chords|chords? (?:are |is )?too (?:small|thin)|(?:should|could) be chords"),
    ("holds_long", r"(?:holds?|sustains?|tails?) (?:are |is )?(?:way |too |much )*(?:long|many)|too many (?:holds|sustains)|held too long"),
    ("holds_short", r"(?:holds?|sustains?|tails?) (?:are |is )?(?:way |too |much )*short|(?:needs?|more|missing) (?:holds|sustains)|should (?:be )?(?:held|sustain)"),
    ("taps_many", r"too many taps|(?:shouldn'?t|should not) be taps?|(?:fewer|less|no) taps"),
    ("taps_few", r"(?:needs?|more|missing|should be) taps?|tapping (?:part|section)"),
    ("hopos_many", r"too many (?:hopos?|hammer|pull)|(?:shouldn'?t|should not) be (?:hopos?|hammer)|(?:fewer|less) (?:hopos?|hammer)|should be strum"),
    ("hopos_few", r"(?:needs?|more|missing) (?:hopos?|hammer)|should be (?:hopos?|hammer)"),
    ("frets_jumpy", r"jump(?:s|y|ing)? around|all over the (?:place|board|neck)|random frets|wrong (?:frets|direction|way)|doesn'?t follow|go(?:es)? (?:up|down) when|melody"),
    ("busy", rf"too (?:busy|dense|cluttered|crowded|hard|much|many {_N})|(?:extra|random|ghost|phantom) {_N}|overcharted|spam|(?:fewer|less) {_N}|{_N} that (?:aren'?t|are not) there|nothing (?:is )?(?:there|playing)"),
    ("sparse", rf"too (?:sparse|empty|easy|thin|few {_N})|(?:missing|missed) {_N}|not enough {_N}|undercharted|(?:needs?|more) {_N}|{_N} missing|left out"),
]
STRONG = r"way too|really|very|super|so (?:busy|many|much|sparse)|extremely|insanely|completely|totally|much too|far too|ridiculous"
MILD = r"a (?:little|bit|tad)|slightly|somewhat|kind of|kinda|a touch"
_TIME = r"(\d{1,2}):(\d{2})(?:\.(\d))?"
_ORD = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
        "fifth": 5, "5th": 5, "last": -1, "final": -1}
_KINDS = r"intro|verse|pre-?chorus|chorus|bridge|solo|outro|breakdown|riff|interlude|hook|refrain|instrumental|middle"


def _secs(m, i=0) -> float:
    return int(m.group(1 + i)) * 60 + int(m.group(2 + i)) + (int(m.group(3 + i)) / 10 if m.group(3 + i) else 0)


def understand(text: str, sections: list) -> dict:
    """What someone wrote -> {"nudges": [...], "step": 1-3, "from", "to", "where"} (no place when it
    names none). sections: the chart's named sections [{name, from, to}] in seconds."""
    t = " " + (text or "").lower().replace("’", "'") + " "
    found = []
    for name, pat in RULES:
        if re.search(pat, t) and name not in found and OPPOSITE.get(name) not in found:
            found.append(name)
    if "between" in found and "busy" in found:
        found.remove("busy")  # extra notes between chords is the more exact ask
    step = 2 if re.search(STRONG, t) else 1
    out = {"nudges": found, "step": step}
    m = re.search(_TIME + r"\s*(?:-|–|to|until|till|through)\s*" + _TIME, t)
    if m:
        out |= {"from": _secs(m), "to": _secs(m, 3), "where": f"{m.group(0).strip()}"}
        return out
    m = re.search(rf"(?:(\w+)\s+)?({_KINDS})(?:\s+(\d+))?", t)
    named = None
    if m and sections:
        kind = m.group(2).replace("-", "").replace("pre chorus", "prechorus")
        same = [s for s in sections if kind in s["name"].lower().replace("-", "").replace(" ", "")
                and (kind != "chorus" or "pre" not in s["name"].lower())]
        n = _ORD.get(m.group(1) or "", 0) or (int(m.group(3)) if m.group(3) else 0)
        if same:
            named = same[n - 1] if 0 < n <= len(same) else same[-1] if n == -1 else None
            if named is None and len(same) == 1:
                named = same[0]
            out["matches"] = same
    m = re.search(_TIME, t)
    if m:  # "the chorus at 1:40": the named section that holds 1:40, else the section around it
        at = _secs(m)
        holding = [s for s in (out.get("matches") or sections) if s["from"] <= at + 0.5 < s["to"]]
        if holding:
            s = holding[0]
            out |= {"from": s["from"], "to": s["to"], "where": f"{s['name']} ({_mmss(s['from'])})"}
        else:
            out |= {"from": at, "to": at + DEFAULT_SPAN, "where": m.group(0)}
    elif named:
        out |= {"from": named["from"], "to": named["to"], "where": f"{named['name']} ({_mmss(named['from'])})"}
    out.pop("matches", None)
    return out


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


# ---------- what the models heard ----------
def save_heard(folder: Path, probs: dict, extra: dict, offset: float, replace: bool = False) -> None:
    """Keep each part's frame-by-frame model output (to 1/255), its threshold and tap column.
    offset: seconds the chart sits after the audio the models heard (the intro bars added).
    replace: a whole new chart, so parts heard before are dropped."""
    folder = Path(folder)
    arrays = {} if replace else {k: v for k, v in (_raw(folder) or {}).items()}
    q = lambda a: np.round(np.clip(np.asarray(a, np.float32), 0, 1) * 255).astype(np.uint8)
    for part, (prob, thr) in probs.items():
        if prob is None:
            continue
        for k in [k for k in arrays if k.startswith(part + "__")]:
            del arrays[k]
        arrays[f"{part}__prob"] = q(prob)
        arrays[f"{part}__thr"] = np.float32(thr)
        arrays[f"{part}__offset"] = np.float32(offset)
        info = extra.get(part) or {}
        arrays[f"{part}__model"] = np.array(info.get("model") or part)
        if info.get("tap") is not None:
            arrays[f"{part}__tap"] = q(info["tap"])
    if not arrays:
        return
    tmp = folder / (FILE + ".part")
    with open(tmp, "wb") as f:
        np.savez_compressed(f, **arrays)
    tmp.replace(folder / FILE)


def _raw(folder: Path) -> dict | None:
    try:
        with np.load(Path(folder) / FILE) as z:
            return {k: z[k] for k in z.files}
    except (OSError, ValueError):
        return None


def heard(folder: Path) -> dict:
    """{part: {"prob", "thr", "offset", "model", "tap"}} of what the models heard, or {}."""
    raw = _raw(folder) or {}
    out = {}
    for k, v in raw.items():
        part, name = k.split("__", 1)
        if name in ("prob", "tap"):
            v = v.astype(np.float32) / 255
        elif name in ("thr", "offset"):
            v = float(v)
        elif name == "model":
            v = str(v)
        out.setdefault(part, {})[name] = v
    return {p: d for p, d in out.items() if "prob" in d}


# ---------- charting a stretch again ----------
def _checkpoint_info(model: str) -> dict:
    """A model file's threshold and decoding settings, read without keeping the network (ml.load
    would keep it on this device, and charting wants it on the graphics card)."""
    import torch
    ck = torch.load(ml.MODEL_DIR / f"{model}.pt", map_location="cpu", weights_only=False)
    return {"thr": ck.get("thr", 0.4), "decode": ck.get("decode")}


def _settings(part: str, model: str, nudges: list, step: int) -> dict:
    """The decoding settings new charts use for this part, moved `step` steps for each nudge."""
    if part == "drums":
        thr = ml._cache["drums"][1] if "drums" in ml._cache else _checkpoint_info("drums")["thr"]
        s = feedback.tuned("drums", {"thr": thr}, ml.model_tag("drums"))
    else:
        if model not in ml._cache and model not in ml._settings:
            info = _checkpoint_info(model)
            if info["decode"]:
                ml._settings[model] = info["decode"]
        s = ml.play_settings(part, model)
        if model == part:
            s = feedback.tuned(part, s, ml.model_tag(part))
    s = dict(s)
    note = 0.05 if part == "guitar" else 0.07
    clamp = lambda v: float(max(0.05, min(0.95, v)))
    for n in nudges:
        if n == "busy":
            s["thr"] = clamp(s["thr"] + note * step)
        elif n == "sparse":
            s["thr"] = clamp(s["thr"] - note * step)
        elif n == "chords_big" and "size_bias" in s:
            s["size_bias"] = [b * 0.6 ** step for b in s["size_bias"]]
        elif n == "chords_small" and "size_bias" in s:
            s["size_bias"] = [b / 0.6 ** step for b in s["size_bias"]]
        elif n == "holds_long":
            s["sus"] = clamp(s.get("sus", 0.5) + 0.12 * step)
            s["gap_hold"] = None if step > 1 else s.get("gap_hold")
        elif n == "holds_short":
            s["sus"] = clamp(s.get("sus", 0.5) - 0.12 * step)
            s["min_hold"] = max(0.1, (s.get("min_hold") or ml.MIN_SUSTAIN) - 0.05 * step)
        elif n == "hopos_many":
            s["hopo"] = clamp(s.get("hopo", 0.5) + 0.15 * step)
        elif n == "hopos_few":
            s["hopo"] = clamp(s.get("hopo", 0.5) - 0.12 * step)
        elif n == "taps_many":
            s["tap"] = min(0.99, s.get("tap", 0.5) + 0.07 * step)
        elif n == "taps_few":
            s["tap"] = clamp(s.get("tap", 0.5) - 0.12 * step)
        elif n == "frets_jumpy" and s.get("rel", 0) > 0:
            s["rel"] = s["rel"] * 2.0 ** step
    return s


def _thin_between(notes: list, thr: float, step: int, window: float = 0.75) -> list:
    """Drop the weaker single notes that sit between chords (a chord within `window` seconds on
    both sides): below thr + 0.12 a step, and every one of them from step 3."""
    chords = [n[0] for n in notes if len(n[1]) > 1]
    out = []
    for n in notes:
        if len(n[1]) == 1 and chords:
            j = np.searchsorted(chords, n[0])
            before = j > 0 and n[0] - chords[j - 1] <= window
            after = j < len(chords) and chords[j] - n[0] <= window
            if before and after and (step >= 3 or n[4] < thr + 0.12 * step):
                continue
        out.append(n)
    return out


def _decoded(folder: Path, part: str, nudges: list, step: int) -> list:
    """The whole part decoded with the nudges, in chart seconds: [(time, mask, hold, toms)]."""
    got = heard(folder).get(part)
    if got is None:
        raise LookupError(part)
    off, prob = got.get("offset", 0.0), got["prob"]
    s = _settings(part, got.get("model") or part, nudges, step)
    if part == "drums":
        moments: dict = {}
        for t, lane, tom, *_ in ml.decode_drums(prob, s["thr"]):
            key = round(t + off, 3)
            mask, toms = moments.get(key, (0, 0))
            moments[key] = (mask | 1 << lane, toms | (1 << lane if tom else 0))
        return [(t, m, 0.0, toms) for t, (m, toms) in sorted(moments.items())]
    notes = ml.decode_fretted(part, prob, taps=got.get("tap"), **s)
    if "between" in nudges:
        notes = _thin_between(notes, s["thr"], step)
    return [(round(t + off, 3), sum(1 << l for l in lanes), float(hold), 0) for t, lanes, hold, *_ in notes]


MATCH = 0.07  # seconds: a chart note and a decoded note this close are the same moment


def propose(folder: Path, part: str, chart: list, t0: float, t1: float, nudges: list, step: int) -> dict:
    """What the nudges change in [t0, t1) of the chart as it is now (hand fixes and the repeated-
    sections pass included), as {"remove": [chart ticks], "add": [[time, mask, hold, toms]]}; a
    changed note is in both. Each nudge only does its own kind of change: fewer notes only takes
    notes out, more notes only adds, chords and frets only change lanes, holds only lengths.
    chart: the part's notes from chc.preview ([time, mask, hold, tick])."""
    step = max(1, min(MAX_STEP, int(step)))
    got = heard(folder).get(part)
    if got is None:
        raise LookupError(part)
    from . import features

    def lane_probs(t):  # the model's five lane outputs around a chart time
        fr = int(round((t - got.get("offset", 0.0)) * features.FPS))
        return got["prob"][max(0, fr - 2): fr + 3, :5].max(axis=0) if part != "drums" else None
    new = [n for n in _decoded(folder, part, nudges, step) if t0 - MATCH <= n[0] < t1 + MATCH]
    times = np.array([n[0] for n in new]) if new else np.zeros(0)
    old = [n for n in chart if t0 <= n[0] < t1]

    def match(t):
        if not len(times):
            return None
        j = int(np.argmin(np.abs(times - t)))
        return new[j] if abs(times[j] - t) <= MATCH else None
    remove, add = [], []
    fewer = "busy" in nudges and part == "drums"
    thr = _settings(part, got.get("model") or part, [], 1)["thr"] if part != "drums" else 0.0
    if "busy" in nudges and part != "drums":  # the notes the model was least sure of go first
        raise_by = (0.03 if part == "guitar" else 0.05) * step
        remove += [n[3] for n in old if not n[1] & 32 and lane_probs(n[0]).max() < thr + raise_by]
    if "between" in nudges and part != "drums":  # read off the chart itself: weak single notes between its chords
        chords = [n[0] for n in chart if bin(n[1] & 31).count("1") > 1]
        for n in old:
            if bin(n[1] & 31).count("1") != 1 or not chords:
                continue
            j = np.searchsorted(chords, n[0])
            if j > 0 and n[0] - chords[j - 1] <= 0.75 and j < len(chords) and chords[j] - n[0] <= 0.75:
                if step >= 3 or lane_probs(n[0]).max() < thr + 0.12 * step:
                    remove.append(n[3])
    lanes = {"frets_jumpy"} & set(nudges)
    size = 0 if part == "drums" else -1 if "chords_big" in nudges else 1 if "chords_small" in nudges else 0
    holds = {"holds_long", "holds_short"} & set(nudges)
    hold_tol = 0.1  # seconds of difference in a hold worth changing
    for n in old:
        if n[3] in remove:
            continue
        m = match(n[0])
        if m is None:
            if fewer:
                remove.append(n[3])
            continue
        mask, hold = n[1], n[2]
        k_old, k_new = bin(n[1] & 31).count("1"), bin(m[1] & 31).count("1")
        if lanes and part != "drums" and not n[1] & 32:  # open notes stay open
            mask = m[1]
        elif size and not n[1] & 32 and (k_new - k_old) * size > 0:
            # the same frets, fewer of them (the ones the model was surest of) or more (its next likeliest)
            p = lane_probs(n[0])
            have = [l for l in range(5) if n[1] >> l & 1]
            if size < 0:
                keep = sorted(have, key=lambda l: -p[l])[:k_new]
            else:
                keep = have + [l for l in np.argsort(-p) if l not in have][:k_new - k_old]
            mask = sum(1 << int(l) for l in keep)
        if holds and abs(m[2] - n[2]) > hold_tol:
            hold = m[2]
        if mask != n[1] or hold != n[2]:
            remove.append(n[3])
            add.append([n[0], mask, hold, 0])
    if "sparse" in nudges:
        have = np.array([n[0] for n in old]) if old else np.zeros(0)
        for m in new:
            if t0 <= m[0] < t1 and (not len(have) or np.abs(have - m[0]).min() > MATCH):
                add.append(list(m))
    add.sort(key=lambda n: n[0])
    return {"remove": remove, "add": add, "before": len(old),
            "after": len(old) - len(remove) + len(add)}


def named_sections(folder: Path, inst: str) -> list:
    """The chart's named sections as [{name, from, to}] in the highway's seconds."""
    from . import fixes, rechart
    try:
        _, _, tm = fixes._read(Path(folder), inst)
        marks = rechart._sections(rechart.load(Path(folder)))
    except Exception:
        return []
    out = []
    for s in marks:
        a = tm.time(s["from"])
        b = tm.time(s["to"]) if s["to"] is not None else a + 30.0
        out.append({"name": s["name"], "from": round(a, 2), "to": round(b, 2)})
    return out


def log(row: dict) -> None:
    NOTES_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(NOTES_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": round(time.time())} | row) + "\n")
