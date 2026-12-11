"""Tap-to-fix: the owner fixes notes of a RockWizard chart from the note highway.

Edits are on the Expert part of one instrument, chord by chord (a chord is everything that starts
on one tick), in the highway's lane masks (chc.preview): guitar and bass bits 0-4 are green to
orange and bit 5 an open note; drums bit 0 is the kick and bits 1-4 red, yellow, blue, green.

  {"op": "set", "tick": t, "mask": m}     the chord on tick t becomes these lanes (0 removes it)
  {"op": "delete", "tick": t}             the chord on tick t goes
  {"op": "add", "time": s, "mask": m}     a new chord at s seconds, on the nearest 16th or
                                          12th-of-a-beat (merged into a chord already there)

Everything else in the Expert part stays message for message (star power, solos, hammer-on, tap
and tom markers); Hard, Medium and Easy are made again from the fixed Expert, the way Rechart's
"made from Expert" does. The old notes.mid goes to chart backups first, and the new one is read back
and checked before it replaces it. The chart then differs from the kept original, so the app
counts it as changed by hand (library.hand_edited) and Update charts leaves it alone.

Every fix is appended to data/fixes.jsonl with the model that made the part, so the models can
learn from fixes later. Nothing reads that log for training yet, and RockWizard's own charts are
never training data."""
import json
import time
from pathlib import Path

import mido

from . import chart, library, rechart, tidy

LOG = Path(__file__).resolve().parent.parent / "data" / "fixes.jsonl"
INSTS = ("guitar", "bass", "drums")
EXPERT = chart.DIFF_BASE["expert"]
OPEN_NOTE, OPEN_BIT = EXPERT - 1, 5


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


def _snap(tm, t: float) -> int:
    raw = tm.raw_tick(t)
    return min((int(round(raw / g)) * g for g in (chart.GRID, chart.TPQ // 3)), key=lambda c: abs(c - raw))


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


def _with_expert(track, name: str, expert: dict, drums: bool, opens: bool) -> mido.MidiTrack:
    """The track with its Expert lane notes replaced by `expert`; every other message as it was."""
    msgs = [(tick, m) for tick, m in rechart._abs(track)
            if m.type not in ("track_name", "end_of_track")
            and not (m.type in ("note_on", "note_off") and _bit(m.note, drums, opens) is not None)]
    for a, notes in expert.items():
        for n, b in notes.items():
            msgs += [(a, mido.Message("note_on", note=n, velocity=100)), (max(b, a + 1), mido.Message("note_off", note=n, velocity=0))]
    msgs.sort(key=lambda e: (e[0], 0 if e[1].type == "note_off" or (e[1].type == "note_on" and not e[1].velocity) else 1))
    tr, last = mido.MidiTrack([mido.MetaMessage("track_name", name=name, time=0)]), 0
    for tick, m in msgs:
        tr.append(m.copy(time=tick - last))
        last = tick
    tr.append(mido.MetaMessage("end_of_track", time=0))
    return tr


def apply(folder: Path, inst: str, edits: list, by: str) -> dict:
    """Make the fixes and save the chart. Returns {"fixes": how many, "backup": folder}."""
    folder = Path(folder)
    if inst not in INSTS:
        raise Refused("Pick guitar, bass or drums")
    if not edits:
        raise Refused("No fixes to save")
    mid, track, tm = _read(folder, inst)
    name, drums, opens = rechart.TRACK[inst], inst == "drums", rechart._has_opens(track)
    expert = chords(track, drums, opens)
    plain = 1  # what RockWizard writes for a note with no sustain
    log = []
    for e in edits:
        op = e.get("op")
        if op == "add":
            tick = _snap(tm, float(e["time"]))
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
        if op == "add":
            mask |= before
        old = expert.get(tick, {})
        if not mask:
            expert.pop(tick, None)
        else:
            end = max(old.values(), default=tick + plain)
            keep = {n: b for n, b in old.items() if (1 << _bit(n, drums, opens)) & mask}
            have = {_bit(n, drums, opens) for n in keep}
            keep |= {_note(b): end for b in range(6) if mask & (1 << b) and b not in have}
            expert[tick] = keep
        log.append({"op": op, "tick": tick, "time": round(tm.time(tick), 3), "before": before, "after": mask})
    # Hard, Medium and Easy again, from the fixed Expert
    fixed = _with_expert(track, name, expert, drums, opens)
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
    ini = tidy.read_ini(folder)
    models = dict(x.split(":", 1) for x in ini.get("chc_models", "").split() if ":" in x)
    head = {"t": round(time.time(), 1), "folder": folder.name, "artist": ini.get("artist", ""), "title": ini.get("name", ""),
            "part": inst, "model": models.get(inst, ""), "engine": ini.get("chc_engine", ""),
            "stems": ini.get("chc_bass_stems" if inst == "bass" else "chc_stems", "") if not drums else "", "by": by}
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        for row in log:
            f.write(json.dumps(head | row) + "\n")
    return {"fixes": len(log), "backup": str(saved)}
