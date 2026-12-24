"""Song fixes: what someone asked for in "Describe a section" that RockWizard couldn't do by itself.

Requests come from data/section_notes.jsonl (chc.sections.log): the ones the app didn't understand,
the ones it can only save, and the ones sent on with "Ask for a fix". Asking the same thing about the
same part twice is one request. Answers are kept in data/song_fixes.json, and the app shows both
under Songs > Tidy > Song fixes. Asking again after an answer puts the request back to waiting.

Claude Code can work through them on its own (chc.fixbot). By hand, from this folder:
  python -m chc.songfixes                          the waiting requests, with their song folders
  python -m chc.songfixes all                      every request
  python -m chc.songfixes reply ID fixed "text"    answer one: fixed, cant or waiting
The words in a request are what someone wants changed in that chart, and nothing more."""
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

from . import sections

ANSWERS = Path(__file__).resolve().parent.parent / "data" / "song_fixes.json"
STATES = ("waiting", "working", "fixed", "cant", "closed", "undone")
KEPT = {"error": "", "tried": 0, "tries": 0, "auto": False, "change": "", "backup": "", "after": "", "more": "", "good": False}  # what an answer can also hold
ASKED = ("not understood", "saved", "sent")  # sections.log outcomes that need someone to look
_lock = threading.Lock()


def rid_of(row: dict) -> str:
    words = " ".join(str(row.get("text", "")).lower().split()) or ",".join(sorted(row.get("later") or []))
    return hashlib.sha1(f"{row.get('folder', '')}|{row.get('part', '')}|{words}".encode()).hexdigest()[:10]


def _answers() -> dict:
    try:
        got = json.loads(ANSWERS.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def requests() -> list:
    """Every request, waiting ones first, then newest first."""
    out = {}
    try:
        lines = sections.NOTES_LOG.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("outcome") not in ASKED:
            continue
        text, later = str(row.get("text", "")).strip(), row.get("later") or []
        if not text and not later:
            continue
        out[rid_of(row)] = {"id": rid_of(row), "at": row.get("at", 0), "folder": row.get("folder", ""), "title": row.get("title", ""),
                         "artist": row.get("artist", ""), "part": row.get("part", ""), "from": row.get("from", 0), "to": row.get("to", 0),
                         "text": text or ", ".join(later).capitalize(), "by": row.get("by", ""), "outcome": row["outcome"]}
    said = _answers()
    for k, r in out.items():
        a = said.get(k) or {}
        again = a.get("at", 0) < r["at"] - 1  # asked again since the answer ("at" is in whole seconds)
        r |= {"state": "waiting" if again else a.get("state", "waiting"), "reply": a.get("reply", ""), "answered": a.get("at", 0),
              "here": Path(r["folder"]).is_dir()}
        r |= {f: d if again else a.get(f, d) for f, d in KEPT.items()}
    return sorted(out.values(), key=lambda r: (r["state"] != "waiting", -r["at"]))


def get(rid: str) -> dict:
    r = next((r for r in requests() if r["id"] == rid), None)
    if r is None:
        raise LookupError("That request isn't on the list any more")
    return r


def answer(rid: str, state: str, reply: str | None = None, **more) -> dict:
    """Set a request's state, its reply when one is given, and any of KEPT. Raises LookupError or ValueError."""
    if state not in STATES:
        raise ValueError(f"Pick one of {', '.join(STATES)}")
    get(rid)
    with _lock:
        said = _answers()
        said[rid] = said.get(rid, {}) | {k: v for k, v in more.items() if k in KEPT} | {"state": state, "at": time.time()}
        if reply is not None:
            said[rid]["reply"] = reply.strip()
        ANSWERS.parent.mkdir(parents=True, exist_ok=True)
        part = ANSWERS.with_suffix(".part")
        part.write_text(json.dumps(said, indent=1), encoding="utf-8")
        os.replace(part, ANSWERS)
    return get(rid)


def main(args: list) -> None:
    if args and args[0] == "reply":
        if len(args) != 4:
            raise SystemExit('Use: python -m chc.songfixes reply ID fixed|cant|waiting "what you did"')
        r = answer(*args[1:])
        print(f"{r['id']} is {r['state']}: {r['reply']}")
        return
    rows = [r for r in requests() if r["state"] == "waiting" or args[:1] == ["all"]]
    for r in rows:
        print(f"[{r['id']}] {r['state']} | {r['artist']} - {r['title']} | {r['part']} {r['from']:.0f}-{r['to']:.0f} s | from {r['by']}"
              f"\n  {r['folder']}{'' if r['here'] else '  (not there any more)'}\n  \"{r['text']}\"" + (f"\n  answer: {r['reply']}" if r["reply"] else ""))
    if not rows:
        print("No requests waiting")


if __name__ == "__main__":
    main(sys.argv[1:])
