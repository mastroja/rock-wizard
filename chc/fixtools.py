"""The chart tools a song fix is made with (chc.fixbot): an MCP server on stdin/stdout for one part
of one song. It reads the chart and that part's stem, and collects changes. It never writes the
chart: `finish` leaves {"outcome", "reply", "edits"} in a file, and RockWizard checks and applies them.

  python -m chc.fixtools JOB.json      {"folder", "part", "from", "to", "out"}"""
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

from . import audio, preview, sections, tidy

LANES = {"drums": ["kick", "red", "yellow", "blue", "green"], "guitar": ["green", "red", "yellow", "blue", "orange", "open"]}
LANES["bass"] = LANES["guitar"]
BAR, SLOT = 1920, 120  # ticks in a 4/4 bar and in a 16th note
WIN, SR = 2048, 44100
EDGES = np.geomspace(50, 16000, 33)


class Bad(ValueError):
    """Something in a call that can be put right; the words go back to the caller."""


class Chart:
    def __init__(self, job: dict):
        self.folder, self.part, self.out = Path(job["folder"]), job["part"], Path(job["out"])
        self.names = LANES[self.part]
        data = preview.notes(self.folder)
        self.length = data["length"]
        self.notes = data["parts"].get(self.part) or []
        if not self.notes:
            raise Bad(f"This chart has no {self.part} part")
        self.t0 = float(job.get("from") or 0)
        self.t1 = min(float(job.get("to") or self.length), self.length)
        if self.t1 <= self.t0:
            self.t0, self.t1 = 0.0, self.length
        self.hopo = (data.get("hopo") or {}).get(self.part) or {}
        self.at = {n[3]: n for n in self.notes}
        self.change, self.added = {}, []  # tick -> {"mask", "hold", "hopo"} (mask 0: gone); [[time, mask, hold]]
        self.picks, self.groups, self.sound_of, self.amount = {}, {}, {}, {}
        self._wave = self._heard = None
        self._on = {}
        self.done = False

    # ---------- reading ----------
    def lanes(self, mask: int) -> str:
        return "+".join(n for i, n in enumerate(self.names) if mask >> i & 1) or "nothing"

    def mask(self, lanes) -> int:
        lanes = [lanes] if isinstance(lanes, str) else list(lanes or [])
        bad = [x for x in lanes if x not in self.names]
        if bad or not lanes:
            raise Bad(f"Lanes on {self.part} are {', '.join(self.names)}")
        return sum(1 << self.names.index(x) for x in set(lanes))

    def span(self, a) -> tuple:
        t0, t1 = float(a.get("from", self.t0)), float(a.get("to", self.t1))
        if t1 <= t0:
            raise Bad("'to' has to be after 'from' (seconds)")
        return t0, t1

    def within(self, t0, t1) -> list:
        return [n for n in self.notes if t0 <= n[0] < t1]

    def wave(self) -> np.ndarray:
        if self._wave is None:
            stem = self.folder / f"{self.part}.ogg"
            if not stem.exists():
                raise Bad(f"This song has no {self.part} audio of its own to measure")
            with tempfile.TemporaryDirectory() as d:
                self._wave, _ = audio.read_wav(audio.to_wav(stem, Path(d) / "a.wav"))
        return self._wave

    def _cut(self, t: float, size: int) -> np.ndarray:
        a = max(0, int(t * SR))
        w = self.wave()[a:a + size]
        return np.pad(w, (0, size - len(w)))

    def _bands(self, t: float) -> np.ndarray:
        p = np.abs(np.fft.rfft(self._cut(t, WIN) * np.hanning(WIN))) ** 2
        cum = np.concatenate([[0], np.cumsum(p)])
        at = np.clip((EDGES * WIN / SR).round().astype(int), 0, len(p))
        return np.sqrt(np.maximum(cum[np.maximum(at[1:], at[:-1] + 1).clip(max=len(p))] - cum[at[:-1]], 0))

    def onset(self, n) -> np.ndarray:
        """What a note's start adds to the sound, in 32 bands from 50 Hz to 16 kHz."""
        if n[3] not in self._on:
            after = max((self._bands(n[0] + d) for d in (-0.01, 0, 0.01, 0.02)), key=lambda b: b.sum())
            self._on[n[3]] = np.maximum(after - 0.7 * self._bands(n[0] - 0.06), 0)
        return self._on[n[3]]

    def pitch(self, n) -> int | None:
        """The likeliest pitch at a note, as a MIDI number: a guess, and chords or keys can fool it."""
        w = self._cut(n[0] + 0.02, 8192)
        if np.sqrt((w ** 2).mean()) < 1e-3:
            return None
        p = np.abs(np.fft.rfft(w * np.hanning(8192), 32768))
        best = []
        for m in range(28 if self.part == "bass" else 40, 80):
            k = 440 * 2 ** ((m - 69) / 12) * 32768 / SR
            best.append((sum(p[int(k * h) - 1:int(k * h) + 2].max() / h ** 0.7 for h in range(1, 7)), m))
        return max(best)[1]

    def sure(self, n) -> float | None:
        """How sure the model was that something starts here (0-1)."""
        if self._heard is None:
            self._heard = sections.heard(self.folder).get(self.part) or {}
        if not self._heard:
            return None
        from . import features
        f = int(round((n[0] - self._heard.get("offset", 0.0)) * features.FPS))
        got = self._heard["prob"][max(0, f - 2):f + 3, :5]
        return round(float(got.max()), 2) if got.size else None

    def facts(self, ns: list) -> dict:
        if not ns:
            return {"notes": 0}
        slots = Counter((n[3] % BAR) // SLOT for n in ns)
        return {"notes": len(ns), "lanes": dict(Counter(self.lanes(n[1]) for n in ns).most_common(8)),
                "slot_in_bar": {str(k): v for k, v in sorted(slots.items())}, "first": ns[0][0], "last": ns[-1][0],
                "some_times": [n[0] for n in ns[::max(1, len(ns) // 6)][:6]]}

    # ---------- tools ----------
    def look(self, a):
        ini = tidy.read_ini(self.folder)
        ns, span = self.notes, self.within(self.t0, self.t1)
        return {"song": f"{ini.get('artist', '')} - {ini.get('name', '')}", "part": self.part, "length_s": self.length,
                "asked_about_s": [self.t0, self.t1], "named_sections": sections.named_sections(self.folder, self.part)[:40],
                "whole_part": self.facts(ns), "asked_stretch": self.facts(span),
                "notes_per_second": {"part": round(len(ns) / max(1, ns[-1][0] - ns[0][0]), 2), "stretch": round(len(span) / max(1, self.t1 - self.t0), 2)}}

    def show(self, a):
        t0, t1 = self.span(a)
        ns = self.within(t0, t1)
        rows = []
        for n in ns[:200]:
            c = self.change.get(n[3])
            r = {"id": n[3], "t": n[0], "bar": n[3] // BAR + 1, "slot": round(n[3] % BAR / SLOT, 2), "lanes": self.lanes(n[1]), "sure": self.sure(n)}
            if self.part != "drums":
                r |= {"hold": round(n[2], 2), "played": {"H": "hopo", "T": "tap", "S": "strum"}.get(str(self.hopo.get(n[3], ""))[:1].upper(), "auto"), "pitch": self.pitch(n)}
            if n[3] in self.sound_of:
                r["sound"] = self.sound_of[n[3]]
            if c:
                r["becomes"] = "gone" if not c["mask"] else self.lanes(c["mask"])
            rows.append(r)
        return {"notes": rows, "not_shown": max(0, len(ns) - 200), "to_add": [x for x in self.added if t0 <= x[0] < t1]}

    def sounds(self, a):
        t0, t1 = self.span(a)
        ns, k = self.within(t0, t1), max(2, min(8, int(a.get("groups", 4))))
        if len(ns) < 4 * k:
            raise Bad("Too few notes there to group by sound; use a longer stretch or fewer groups")
        on = np.array([self.onset(n) for n in ns])
        size = np.linalg.norm(on, axis=1) + 1e-9
        loud = 20 * np.log10(size)
        x = np.hstack([np.log10(on / size[:, None] + 0.03), (loud - np.median(loud))[:, None] / 15])
        rng = np.random.default_rng(0)
        best = None
        for _ in range(8):  # k-means, best of 8 starts
            c = x[rng.choice(len(x), 1)]
            while len(c) < k:
                d = ((x[:, None] - c[None]) ** 2).sum(2).min(1)
                c = np.vstack([c, x[rng.choice(len(x), p=d / d.sum())]]) if d.sum() > 0 else np.vstack([c, x[:1]])
            for _ in range(40):
                own = ((x[:, None] - c[None]) ** 2).sum(2).argmin(1)
                new = np.array([x[own == i].mean(0) if (own == i).any() else c[i] for i in range(k)])
                if np.allclose(new, c):
                    break
                c = new
            cost = ((x - c[own]) ** 2).sum()
            if best is None or cost < best[0]:
                best = (cost, own)
        self.groups, self.sound_of, self.amount = {}, {}, {}
        out, band = {}, lambda v, lo, hi: round(float(20 * np.log10(v[(EDGES[:-1] >= lo) & (EDGES[:-1] < hi)].sum() + 1e-6)), 1)
        for i in range(k):
            m = best[1] == i
            if not m.any():
                continue
            g = f"s{len(self.groups) + 1}"
            mine = [n for n, y in zip(ns, m) if y]
            self.groups[g] = [n[3] for n in mine]
            self.sound_of |= {n[3]: g for n in mine}
            avg = on[m].mean(0)
            out[g] = self.facts(mine) | {"loudness_db": round(float(np.median(loud[m])), 1), "average_db": {
                "low 50-150": band(avg, 50, 150), "body 150-450": band(avg, 150, 450), "mid 450-1500": band(avg, 450, 1500),
                "high 1.5-5k": band(avg, 1500, 5000), "hiss 5-16k": band(avg, 5000, 16000)}}
        return {"groups": out}

    def amounts(self, a):
        from scipy.optimize import nnls
        want = list(a.get("groups") or self.groups)
        if len(want) < 2 or any(g not in self.groups for g in want):
            raise Bad(f"Pick two or more of the sound groups: {', '.join(self.groups) or 'run group_sounds first'}")
        unit = lambda v: v / (np.linalg.norm(v) + 1e-9)
        basis = np.array([np.mean([unit(self.onset(self.at[t])) for t in self.groups[g]], 0) for g in want]).T
        t0, t1 = self.span(a)
        ns = self.within(t0, t1)
        got = np.array([nnls(basis, self.onset(n).astype(float))[0] for n in ns])
        out, steps = {}, [-99, -40, -30, -20, -15, -10, -5, 0, 99]
        for i, g in enumerate(want):
            own = [v for v, n in zip(got[:, i], ns) if self.sound_of.get(n[3]) == g and v > 0]
            if not own:
                continue
            db = np.clip(20 * np.log10(np.maximum(got[:, i], 1e-9) / np.median(own)), -98, 98)
            self.amount[g] = {n[3]: float(v) for n, v in zip(ns, db)}
            by = {}
            for n, v in zip(ns, db):
                by.setdefault(self.lanes(n[1]), []).append(v)
            out[g] = {l: np.histogram(v, steps)[0].tolist() for l, v in sorted(by.items(), key=lambda e: -len(e[1]))[:8]}
        return {"db_steps": steps[1:-1], "how_many_notes_in_each_step_by_lane": out,
                "reading": "0 dB is a typical hit of that sound; under -30 dB it is all but absent. Compare lanes that surely lack a sound to see how much leaks in."}

    def select(self, a):
        t0, t1 = self.span(a)
        ns, name = self.within(t0, t1), str(a.get("name") or f"pick{len(self.picks) + 1}")[:30]
        if a.get("ids"):
            ids = {int(i) for i in a["ids"]}
            if ids - set(self.at):
                raise Bad(f"No notes with these ids: {sorted(ids - set(self.at))[:5]}")
            ns = [self.at[i] for i in sorted(ids)]
        if a.get("lanes_have"):
            m = self.mask(a["lanes_have"]); ns = [n for n in ns if n[1] & m == m]
        if a.get("lanes_lack"):
            m = self.mask(a["lanes_lack"]); ns = [n for n in ns if not n[1] & m]
        if a.get("lanes_are"):
            m = self.mask(a["lanes_are"]); ns = [n for n in ns if n[1] == m]
        if a.get("sounds"):
            ns = [n for n in ns if self.sound_of.get(n[3]) in a["sounds"]]
        for c in a.get("amounts") or []:
            v = self.amount.get(c.get("sound"))
            if v is None:
                raise Bad("Run sound_amounts for that sound first")
            ns = [n for n in ns if n[3] in v and c.get("above", -999) <= v[n[3]] < c.get("below", 999)]
        if a.get("slots"):
            ns = [n for n in ns if (n[3] % BAR) // SLOT in a["slots"]]
        if a.get("not_slots"):
            ns = [n for n in ns if (n[3] % BAR) // SLOT not in a["not_slots"]]
        if "sure_below" in a:
            ns = [n for n in ns if (self.sure(n) if self.sure(n) is not None else 1) < a["sure_below"]]
        if "hold_over" in a:
            ns = [n for n in ns if n[2] > a["hold_over"]]
        if "chord_size" in a:
            ns = [n for n in ns if bin(n[1]).count("1") == a["chord_size"]]
        for p in a.get("without") or []:
            if p not in self.picks:
                raise Bad(f"No selection called {p}")
            ns = [n for n in ns if n[3] not in self.picks[p]]
        self.picks[name] = {n[3] for n in ns}
        return {"selection": name} | self.facts(ns)

    def edit(self, a):
        if a.get("selection") not in self.picks:
            raise Bad("Make a selection first (select)")
        do, moved = a.get("do"), 0
        frm, to = (self.mask(a[k]) if a.get(k) else 0 for k in ("from_lanes", "to_lanes"))
        if do in ("move", "drop_lanes") and not frm or do in ("move", "add_lanes", "set_lanes") and not to:
            raise Bad("Say which lanes: from_lanes and/or to_lanes")
        if self.part == "drums" and do in ("hold", "played"):
            raise Bad("Drums have no holds or hammer-ons")
        if do == "played" and a.get("played") not in ("hopo", "strum", "auto"):
            raise Bad("played is hopo, strum or auto; taps can't be set")
        if do == "hold" and not 0 <= float(a.get("seconds", -1)) <= 30:
            raise Bad("Say how long: seconds, 0 for a plain note")
        for t in self.picks[a["selection"]]:
            n = self.at[t]
            c = dict(self.change.get(t) or {"mask": n[1]})
            before = dict(c)
            if do == "delete":
                c = {"mask": 0}
            elif do == "move":
                c["mask"] = c["mask"] & ~frm | to if c["mask"] & frm else c["mask"]
            elif do == "drop_lanes":
                c["mask"] &= ~frm
            elif do == "add_lanes":
                c["mask"] |= to
            elif do == "set_lanes":
                c["mask"] = to
            elif do == "hold":
                c["hold"] = float(a["seconds"])
            elif do == "played":
                c["hopo"] = a["played"]
            else:
                raise Bad("do is delete, move, drop_lanes, add_lanes, set_lanes, hold or played")
            moved += c != before
            if c == {"mask": n[1]}:
                self.change.pop(t, None)
            else:
                self.change[t] = c
        return {"changed": moved} | self.summary({})

    def add(self, a):
        for n in a.get("notes") or []:
            t = float(n["t"])
            if not 0 <= t <= self.length:
                raise Bad(f"{t} s is outside the song")
            self.added.append([t, self.mask(n["lanes"]), max(0.0, float(n.get("hold") or 0))])
        return self.summary({})

    def redraw(self, a):
        kinds = [k for k in a.get("kinds") or [] if k in sections.NUDGES and self.part in sections.NUDGES[k][1] and k not in sections.SAVED_ONLY]
        if not kinds:
            raise Bad(f"kinds for {self.part}: " + ", ".join(k for k, v in sections.NUDGES.items() if self.part in v[1] and k not in sections.SAVED_ONLY))
        t0, t1 = self.span(a)
        try:
            ch = sections.propose(self.folder, self.part, self.notes, t0, t1, kinds, int(a.get("step", 1)))
        except LookupError:
            raise Bad("RockWizard didn't keep what its model heard for this song, so it can't chart a stretch again")
        adds = list(ch["add"])
        for t in ch["remove"]:
            same = next((x for x in adds if abs(x[0] - self.at[t][0]) < 0.002), None)
            if same:
                adds.remove(same)
                self.change[t] = {"mask": same[1]} | ({"hold": same[2]} if self.part != "drums" and abs(same[2] - self.at[t][2]) > 0.02 else {})
            else:
                self.change[t] = {"mask": 0}
        self.added += [[x[0], x[1], x[2]] for x in adds]
        return self.summary({})

    def summary(self, a):
        now = Counter()
        for n in self.notes:
            m = self.change.get(n[3], {"mask": n[1]})["mask"]
            now.update(x for x in self.lanes(m).split("+") if m)
        for x in self.added:
            now.update(self.lanes(x[1]).split("+"))
        was = Counter(x for n in self.notes for x in self.lanes(n[1]).split("+"))
        gone = sum(1 for c in self.change.values() if not c["mask"])
        out = [t for t in self.change if not self.t0 - 1 <= self.at[t][0] <= self.t1 + 1]
        return {"so_far": {"removed": gone, "changed": len(self.change) - gone, "added": len(self.added), "outside_the_asked_stretch": len(out),
                           "lanes_before": dict(was), "lanes_after": dict(now), "notes_before": len(self.notes),
                           "notes_after": len(self.notes) - gone + len(self.added)}}

    def start_over(self, a):
        self.change, self.added = {}, []
        return self.summary({})

    def finish(self, a):
        outcome, reply = a.get("outcome"), " ".join(str(a.get("reply") or "").split())[:900]
        if outcome not in ("fixed", "cant") or not reply:
            raise Bad("finish needs an outcome (fixed or cant) and a reply")
        edits = [{"op": "delete", "tick": t} if not c["mask"] else {"op": "set", "tick": t} | c for t, c in sorted(self.change.items())]
        edits += [{"op": "add", "time": t, "mask": m} | ({"hold": h} if h and self.part != "drums" else {}) for t, m, h in sorted(self.added)]
        if outcome == "fixed" and not edits:
            raise Bad("Nothing has been changed yet, so this can't be 'fixed'")
        self.out.write_text(json.dumps({"outcome": outcome, "reply": reply, "edits": edits if outcome == "fixed" else []}), encoding="utf-8")
        self.done = True
        return "Done. Stop here."


_num, _lanes = {"type": "number"}, {"type": "array", "items": {"type": "string"}}
_ints, _span = {"type": "array", "items": {"type": "integer"}}, {"from": {"type": "number"}, "to": {"type": "number"}}
TOOLS = {
    "look": ("The song, the part, the stretch asked about, and what's in it now. Start here. Slots are 16ths of a 4/4 bar (0 is beat 1, 4 beat 2, 8 beat 3, 12 beat 4).", {}, [], "look"),
    "show_notes": ("Notes one by one (up to 200) between two times in seconds: id, time, bar, slot, lanes, how sure the model was; on guitar and bass also the hold, how it's played and a guessed pitch (MIDI).", _span, [], "show"),
    "group_sounds": ("Group the notes in a stretch by what the recording sounds like at each one, whatever lane they're on. Tells apart different drums, or another instrument leaking in. Groups are called s1, s2, ...; try different numbers of groups.", _span | {"groups": {"type": "integer"}}, [], "sounds"),
    "sound_amounts": ("How much of each sound group is in every note, for notes where two sounds land together. Pick clean groups as the ingredients. The result can be used in select.", _span | {"groups": _lanes}, [], "amounts"),
    "select": ("Name a set of notes. All conditions must hold. Times default to the stretch asked about. slots are whole 16ths 0-15. amounts are from sound_amounts, in dB.", _span | {
        "name": {"type": "string"}, "ids": _ints, "lanes_have": _lanes, "lanes_lack": _lanes, "lanes_are": _lanes, "sounds": _lanes,
        "amounts": {"type": "array", "items": {"type": "object", "properties": {"sound": {"type": "string"}, "above": _num, "below": _num}, "required": ["sound"]}},
        "slots": _ints, "not_slots": _ints, "sure_below": _num, "hold_over": _num, "chord_size": {"type": "integer"}, "without": _lanes}, [], "select"),
    "change": ("Change every note in a selection: delete; move (from_lanes to to_lanes); drop_lanes (from_lanes); add_lanes or set_lanes (to_lanes); hold (seconds); played (hopo, strum or auto). On drums a hit moved to yellow, blue or green plays as a cymbal.", {
        "selection": {"type": "string"}, "do": {"type": "string"}, "from_lanes": _lanes, "to_lanes": _lanes, "seconds": _num, "played": {"type": "string"}}, ["selection", "do"], "edit"),
    "add_notes": ("Add notes at times in seconds; each goes to the nearest 16th or triplet.", {"notes": {"type": "array", "items": {"type": "object", "properties": {
        "t": _num, "lanes": _lanes, "hold": _num}, "required": ["t", "lanes"]}}}, ["notes"], "add"),
    "chart_again": ("Have RockWizard's own model chart a stretch again, leaning one way. kinds: busy (fewer notes), sparse (more notes), between, chords_big (smaller chords), chords_small (bigger chords), holds_long (shorter holds), holds_short (longer holds), frets_jumpy (frets follow the melody). step 1-4.",
                    _span | {"kinds": _lanes, "step": {"type": "integer"}}, ["kinds"], "redraw"),
    "summary": ("What the changes so far add up to.", {}, [], "summary"),
    "start_over": ("Forget every change so far.", {}, [], "start_over"),
    "finish": ("End the job. outcome fixed: the changes are applied. outcome cant: nothing changes. reply is what the person reads.", {
        "outcome": {"type": "string", "enum": ["fixed", "cant"]}, "reply": {"type": "string"}}, ["outcome", "reply"], "finish"),
}


def main() -> None:
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    wire, sys.stdout = sys.stdout.buffer, sys.stderr  # nothing else may print on the wire
    chart = None

    def send(msg):
        wire.write((json.dumps(msg) + "\n").encode())
        wire.flush()
    for line in sys.stdin.buffer:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m:
            continue
        kind, p = m.get("method"), m.get("params") or {}
        if kind == "initialize":
            r = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}}, "serverInfo": {"name": "chart", "version": "1"}}
        elif kind == "tools/list":
            r = {"tools": [{"name": k, "description": d, "inputSchema": {"type": "object", "properties": s, "required": need}} for k, (d, s, need, _) in TOOLS.items()]}
        elif kind == "tools/call":
            try:
                chart = chart or Chart(job)
                if chart.done:
                    raise Bad("The job is finished")
                if p.get("name") not in TOOLS:
                    raise Bad("No such tool")
                got, err = getattr(chart, TOOLS[p["name"]][3])(p.get("arguments") or {}), False
            except (Bad, KeyError, TypeError, ValueError) as e:
                got, err = f"{type(e).__name__}: {e}" if not isinstance(e, Bad) else str(e), True
            except Exception as e:
                got, err = f"That didn't work: {type(e).__name__}: {e}", True
            r = {"content": [{"type": "text", "text": got if isinstance(got, str) else json.dumps(got)}], "isError": err}
        elif kind == "ping":
            r = {}
        else:
            send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "Not supported"}})
            continue
        send({"jsonrpc": "2.0", "id": m["id"], "result": r})


if __name__ == "__main__":
    main()
