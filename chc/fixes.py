"""Tap-to-fix: the owner fixes notes of a RockWizard chart from the note highway.

Edits are on the Expert part of one instrument, chord by chord (a chord is everything that starts
on one tick), in the highway's lane masks (chc.preview): guitar and bass bits 0-4 are green to
orange and bit 5 an open note; drums bit 0 is the kick and bits 1-4 red, yellow, blue, green.

  {"op": "set", "tick": t, "mask": m}     the chord on tick t becomes these lanes (0 removes it)
  {"op": "delete", "tick": t}             the chord on tick t goes
  {"op": "add", "time": s, "mask": m}     a new chord at s seconds, on the nearest 16th or
                                          third of a beat, never less than a 16th from another
                                          chord (merged into it when that one is nearest)
  {"op": "ok", "tick": t}                 the chord on tick t is right as it is (a check spot)
  {"op": "ok", "time": s}                 no note belongs here (a check spot the model nearly filled)

On guitar and bass a "set" or "add" may also say
  "hold": s       the sustain, in seconds (0: a plain note)
  "hopo": h       "hopo" forces a hammer-on, "strum" a strum, "tap" makes it a tap, "auto" lets
                  the game decide
A set that only changes those keeps the lanes it has.

Any edit may say which check spot it came from ("spot": note, frets or missing, chc.spots). "ok"
changes nothing in the chart; when every edit is one, the chart file isn't touched at all.

Everything else in the Expert part stays message for message (star power, solos, hammer-on, tap
and tom markers); Hard, Medium and Easy are made again from the fixed Expert, the way Rechart's
"made from Expert" does. The old notes.mid goes to chart backups first, and the new one is read back
and checked before it replaces it. The chart then differs from the kept original, so the app
counts it as changed by hand (library.hand_edited) and Update charts leaves it alone.

Every fix and check is appended to data/fixes.jsonl with the model that made the part, so the
models learn from them (train.fixes_set). Song fixes someone asked for (chc.fixbot) are there too,
with the request they answer ("req"), and count for as long as that fix stands. Only those moments
may become training data: the rest of RockWizard's own charts never is."""
import json
import time
from pathlib import Path

import mido

from . import chart, library, rechart, tidy

LOG = Path(__file__).resolve().parent.parent / "data" / "fixes.jsonl"
INSTS = ("guitar", "bass", "drums")
EXPERT = chart.DIFF_BASE["expert"]
OPEN_NOTE, OPEN_BIT = EXPERT - 1, 5
FORCE = {"hopo": EXPERT + 5, "strum": EXPERT + 6, "tap": chart.TAP_MARK}  # Expert's force markers and the tap marker; "auto" is none


class Refused(ValueError):
    pass


def _bit(note: int, drums: bool, opens: bool) -> int | None:
    """The mask bit an Expert note sits on, or None for anything that isn't a lane note."""
    if drums:
        return 0 if note in (EXPERT - 1, EXPERT) else note - EXPERT if EXPERT < note <= EXPERT + 4 else None
    if note == OPEN_NOTE and opens:
        return OPEN_BIT
    return note - EXPERT if EXPERT <= note <= EXPERT + 4 else None


def _note(bit: int) -> int:
    return OPEN_NOTE if bit == OPEN_BIT else EXPERT + bit


def _mask(notes: dict, drums: bool, opens: bool) -> int:
    return sum(1 << b for b in {_bit(n, drums, opens) for n in notes} if b is not None)


def _snap(tm, t: float, taken=()) -> int:
    """The tick a note tapped at t seconds goes on: the nearest 16th or third of a beat. With the
    chart's chords (`taken`), never a tick less than a 16th from one of them: a 16th and a triplet
    line can sit 40 or 80 ticks apart, too close to play, so the tap then joins that chord or goes
    on the nearest line clear of it, whichever is nearer."""
    raw = tm.raw_tick(t)
    grids = (chart.GRID, chart.TPQ // 3)
    cands = [int(round(raw / g)) * g for g in grids]  # first: what it always snapped to
    cands += [int(raw // g) * g + k * g for g in grids for k in (-1, 0, 1, 2)]
    near = [c for c in taken if abs(c - raw) < 2 * chart.GRID]
    clear = [c for c in cands if c >= 0 and all(c == k or abs(c - k) >= chart.GRID for k in taken)]
    return min(clear + near, key=lambda c: abs(c - raw))


def _read(folder: Path, inst: str):
    path = folder / "notes.mid"
    if (folder / "notes.chart").exists() or not path.exists():
        raise Refused("Only RockWizard's notes.mid charts can be fixed here")
    mid = mido.MidiFile(str(path), clip=True)
    if mid.ticks_per_beat != chart.TPQ:
        raise Refused("This chart isn't one RockWizard wrote")
    name = rechart.TRACK[inst]
    track = next((t for t in mid.tracks if t.name.strip().upper() == name), None)
    if track is None:
        raise Refused(f"This chart has no {inst} part")
    tempos = [(tick, m.tempo) for tick, m in rechart._abs(mid.tracks[0]) if m.type == "set_tempo"]
    if not tempos:
        raise Refused("This chart has no tempo map")
    if tempos[0][0]:
        tempos.insert(0, (0, 500000))
    delay = float(tidy.read_ini(folder).get("delay", "0") or 0) / 1000
    tm = rechart.ChartTempo(tempos, delay)
    tm.snap = False
    return mid, track, tm


def chords(track, drums: bool, opens: bool) -> dict:
    """{tick: {note: end tick}} of the Expert lane notes."""
    out = {}
    for a, n, b in rechart._spans(track):
        if _bit(n, drums, opens) is not None:
            out.setdefault(a, {})[n] = b
    return out


def changed_by_hand(folder: Path, inst: str | None = None) -> bool:
    """Whether the Expert notes of an instrument (any of them when inst is None) differ from what the
    app wrote. Unlike library.hand_edited it looks at the notes, not the file: a rechart rewrites
    the file in another order without anyone having touched a note."""
    folder = Path(folder)
    if (folder / "notes.chart").exists():  # saved from an editor
        return library.is_ours(folder)
    kept, mid = library.original_of(folder), folder / "notes.mid"
    if not kept or not mid.exists():
        return False

    def parts(path):
        out = {}
        for tr in mido.MidiFile(str(path), clip=True).tracks:
            for i in rechart.INSTS:
                if tr.name.strip().upper() == rechart.TRACK[i]:
                    drums = i == "drums"
                    out[i] = {t: sorted(n) for t, n in chords(tr, drums, rechart._has_opens(tr)).items()}
        return out
    now, was = parts(mid), parts(kept)
    # a part missing from the kept copy was never written by the app (charted by hand, then kept)
    return any(i in now and i in was and now[i] != was[i] for i in ([inst] if inst else rechart.INSTS))


def _no_overlap(expert: dict) -> None:
    """A held note ends before the next one on the same lane (a note added during a hold)."""
    last = {}  # note -> the tick it started on last
    for tick in sorted(expert):
        for n in expert[tick]:
            if n in last and expert[last[n]][n] > tick:
                expert[last[n]][n] = max(last[n] + 1, tick - chart.GRID)
            last[n] = tick


def _forces(track, forces: dict) -> list:
    """Expert's force and tap markers as (start, note, end) once the chords in `forces` ({tick:
    "hopo", "strum", "tap" or "auto"}) are set: a marker spanning one of them is cut around it."""
    out = []
    for a, n, b in rechart._spans(track):
        if n not in FORCE.values():
            continue
        cuts = sorted(k for k in forces if a <= k < max(b, a + 1))
        for k in cuts:
            if k > a:
                out.append((a, n, k))
            a = k + 1
        if not cuts or a < b:
            out.append((a, n, max(b, a + 1)))
    return out + [(k, FORCE[v], k + 1) for k, v in forces.items() if v in FORCE]


def _with_expert(track, name: str, expert: dict, drums: bool, opens: bool, toms=(), forces=None) -> mido.MidiTrack:
    """The track with its Expert lane notes replaced by `expert`, and hammer-ons forced or freed
    on the chords in `forces`; every other message as it was."""
    redo = set(FORCE.values()) if forces else set()
    msgs = [(tick, m) for tick, m in rechart._abs(track)
            if m.type not in ("track_name", "end_of_track")
            and not (m.type in ("note_on", "note_off") and (_bit(m.note, drums, opens) is not None or m.note in redo))]
    for a, n, b in (_forces(track, forces) if forces else ()):
        msgs += [(a, mido.Message("note_on", note=n, velocity=100)), (b, mido.Message("note_off", note=n, velocity=0))]
    for a, notes in expert.items():
        for n, b in notes.items():
            msgs += [(a, mido.Message("note_on", note=n, velocity=100)), (max(b, a + 1), mido.Message("note_off", note=n, velocity=0))]
    for tick, lane in toms:  # new hits on a tom; without the marker they'd be cymbals
        note = chart.TOM_MARK[lane]
        msgs += [(tick, mido.Message("note_on", note=note, velocity=100)), (tick + 1, mido.Message("note_off", note=note, velocity=0))]
    msgs.sort(key=lambda e: (e[0], 0 if e[1].type == "note_off" or (e[1].type == "note_on" and not e[1].velocity) else 1))
    tr, last = mido.MidiTrack([mido.MetaMessage("track_name", name=name, time=0)]), 0
    for tick, m in msgs:
        tr.append(m.copy(time=tick - last))
        last = tick
    tr.append(mido.MetaMessage("end_of_track", time=0))
    return tr


def apply(folder: Path, inst: str, edits: list, by: str, record: bool = True, req: str = "") -> dict:
    """Make the fixes and save the chart. Returns {"fixes": how many, "backup": folder}.
    req: the song fix request this answers, if any (chc.songfixes).
    record=False for fixes nobody asked for or looked at (a check's suggested fix): they stay out of
    data/fixes.jsonl, so they can never become training data. An "add" may say how long the note
    is held ("hold", seconds) and, on drums, which of its lanes are toms ("toms", a mask)."""
    folder = Path(folder)
    if inst not in INSTS:
        raise Refused("Pick guitar, bass or drums")
    oks = [e for e in edits if e.get("op") == "ok"]
    edits = [e for e in edits if e.get("op") != "ok"]
    if not edits and not oks:
        raise Refused("No fixes to save")
    mid, track, tm = _read(folder, inst)
    name, drums, opens = rechart.TRACK[inst], inst == "drums", rechart._has_opens(track)
    expert = chords(track, drums, opens)
    plain = 1  # what RockWizard writes for a note with no sustain
    log, toms, forces = [], set(), {}
    for e in edits:
        op = e.get("op")
        if op == "add":
            tick = _snap(tm, float(e["time"]), expert)
        else:
            tick = int(e.get("tick", -1))
            if tick not in expert:
                raise Refused("A note you fixed isn't in the chart any more. Close the highway and open it again.")
        before = _mask(expert.get(tick, {}), drums, opens)
        mask = 0 if op == "delete" else int(e.get("mask", 0))
        if op not in ("set", "delete", "add"):
            raise Refused(f"Unknown fix: {op}")
        if mask & (1 << OPEN_BIT) and (drums or not opens):
            raise Refused("This chart has no open notes")
        if mask >> (5 if drums else 6):
            raise Refused("That isn't a lane on this part")
        hold, hopo = e.get("hold"), e.get("hopo")
        if op == "delete" or drums:
            hold = hopo = None
        if hopo is not None and hopo not in ("auto", *FORCE):
            raise Refused(f"Unknown hammer-on setting: {hopo}")
        if hold is not None:
            hold = max(0.0, float(hold))
        if op == "add":
            if drums:  # only lanes that are new here: a hit already there keeps what it is
                toms |= {(tick, lane) for lane in chart.TOM_MARK if e.get("toms", 0) & (1 << lane) and not before & (1 << lane)}
            mask |= before
        old = expert.get(tick, {})
        if not mask:
            expert.pop(tick, None)
        else:
            end = max(old.values(), default=tick + plain)
            if op == "add" and not old and hold:
                end = max(end, int(tm.raw_tick(float(e["time"]) + hold)))
            keep = {n: b for n, b in old.items() if (1 << _bit(n, drums, opens)) & mask}
            have = {_bit(n, drums, opens) for n in keep}
            keep |= {_note(b): end for b in range(6) if mask & (1 << b) and b not in have}
            if hold is not None and (op == "set" or old):  # the whole chord gets the sustain asked for
                to = int(round(tm.raw_tick(tm.time(tick) + hold))) if hold > 0 else tick + plain
                keep = {n: max(to, tick + plain) for n in keep}
            expert[tick] = keep
            if hopo is not None:
                forces[tick] = hopo
        row = {"op": op, "tick": tick, "time": round(tm.time(tick), 3), "before": before, "after": mask,
               "spot": e.get("spot") or ""}
        if hold is not None:
            row["hold"] = round(hold, 3)
        if hopo is not None:
            row["hopo"] = hopo
        log.append(row)
    for e in oks:  # checked and right as it is (after the fixes above)
        if "tick" in e:
            tick = int(e["tick"])
            if tick not in expert:
                raise Refused("A note you checked isn't in the chart any more. Close the highway and open it again.")
        else:
            tick = _snap(tm, float(e["time"]))
        mask = _mask(expert.get(tick, {}), drums, opens)
        log.append({"op": "ok", "tick": tick, "time": round(tm.time(tick), 3), "before": mask, "after": mask,
                    "spot": e.get("spot") or ""})
    if edits:
        _no_overlap(expert)
    saved = _save(folder, mid, track, name, inst, expert, drums, opens, tm, toms, forces) if edits else None
    if record:
        if drums:  # a yellow, blue or green hit is a tom only where the chart marks it as one
            marks = _tom_marks(track)
            for row in log:
                row["toms"] = sum(1 << lane for lane, note in chart.TOM_MARK.items() if row["after"] & (1 << lane)
                                  and ((row["tick"], lane) in toms or any(a <= row["tick"] < b for a, b in marks[note])))
        _log(folder, inst, by, log, req)
    return {"fixes": len(edits), "checked": len(oks), "backup": str(saved) if saved else ""}


def _save(folder: Path, mid, track, name: str, inst: str, expert: dict, drums: bool, opens: bool, tm,
          toms=(), forces=None) -> Path:
    """Write the fixed Expert part (Hard, Medium and Easy made again from it); returns the backup."""
    # Hard, Medium and Easy again, from the fixed Expert
    fixed = _with_expert(track, name, expert, drums, opens, toms, forces)
    timed = (rechart._hand_hits if drums else rechart._hand_fretted)(fixed, tm)
    built = chart.by_difficulty(timed, tm, chart.drum_notes if drums else chart.guitar_notes, inst) if timed else {}
    ev = chart._events({lv: built[lv] for lv in rechart.DIFFS[1:] if lv in built}, drums=drums)
    if drums:  # tom markers are shared, and the Expert part has them
        ev = [x for x in ev if x[2] not in rechart.TOMS]
    new = rechart._rebuild(name, fixed, {"expert"}, True, drums, list(set(ev)))
    out = mido.MidiFile(type=1, ticks_per_beat=mid.ticks_per_beat)
    out.tracks += [new if t is track else t for t in mid.tracks]
    part = folder / "notes.mid.part"
    out.save(str(part))
    try:  # read it back: the Expert part must be exactly what was asked for
        back = mido.MidiFile(str(part))
        tr = next(t for t in back.tracks if t.name.strip().upper() == name)
        if chords(tr, drums, opens) != {a: {n: max(b, a + 1) for n, b in v.items()} for a, v in expert.items()}:
            raise RuntimeError("The fixed chart didn't read back the same, so nothing was saved")
        saved = library.backup(folder, "before tap fixes", files=["notes.mid"])
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(folder / "notes.mid")
    return saved


def _tom_marks(track) -> dict:
    """{marker note: [(start tick, end tick)]} of a drum part's tom markers."""
    out, on, tick = {n: [] for n in chart.TOM_MARK.values()}, {}, 0
    for m in track:
        tick += m.time
        if m.type in ("note_on", "note_off") and m.note in out:
            if m.type == "note_on" and m.velocity:
                on.setdefault(m.note, tick)
            elif m.note in on:
                a = on.pop(m.note)
                out[m.note].append((a, max(tick, a + 1)))
    return out


def log_undone(req: str) -> None:
    """A song fix was undone: what it changed isn't training data any more."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 1), "op": "undone", "req": req}) + "\n")


def _audio_size(folder: Path, inst: str) -> int:
    """Size of the audio the part was charted from, to tell later whether it was replaced."""
    names = [inst] if inst != "drums" or list(folder.glob("drums.*")) else [f"drums_{i}" for i in range(1, 5)]
    return sum(p.stat().st_size for n in names for p in sorted(folder.glob(f"{n}.*"))[:1])


def _log(folder: Path, inst: str, by: str, log: list, req: str = "") -> None:
    drums = inst == "drums"
    ini = tidy.read_ini(folder)
    models = dict(x.split(":", 1) for x in ini.get("chc_models", "").split() if ":" in x)
    head = {"t": round(time.time(), 1), "folder": folder.name, "artist": ini.get("artist", ""), "title": ini.get("name", ""),
            "part": inst, "model": models.get(inst, ""), "engine": ini.get("chc_engine", ""),
            "stems": ini.get("chc_bass_stems" if inst == "bass" else "chc_stems", "") if not drums else "", "by": by, "audio": _audio_size(folder, inst)}
    if req:
        head["req"] = req
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        for row in log:
            f.write(json.dumps(head | row) + "\n")
