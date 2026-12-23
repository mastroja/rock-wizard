"""Where the current run (RUN, now run 18) is, step by step, for the progress bar in docs/overview.html.

Reads data/v3/run.log, the step logs and data/v3/done/ (nothing else) and prints one JSON object:
{updated, state, pct, eta, steps: [{id, part, label, state, pct, detail}]}. Each step's share of the
whole bar is its expected hours; a running step's own log gives how far it is and how fast it goes,
so the finish time follows the real speed.
   .venv/Scripts/python -m train.progress          (--doc also writes it into docs/overview.html)
"""
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

V3 = Path(__file__).resolve().parent.parent / "data" / "v3"
LOG, DONE = V3 / "run.log", V3 / "done"
DOC = V3.parent.parent / "docs" / "overview.html"

# (id, part, label, expected hours, log, total units or None). "Part" groups steps on the page.
RUN, BEGIN, END = "Run 18", "v3 part 18 training start", "v3 part 18 training done"
AFTER = "v3 part 15b training done"  # only lines after this count
STEPS = [
    ("big_pilot", "Pilot", "Learn for 5,000 steps, then a look", 2.5, "big_pilot", 5000),
    ("big_train", "Full run", "Keep learning to 60,000 steps", 25.0, "big_train", 60000),
    ("big_score", "Full run", "Score it against Blaze on the 52 test songs", 0.5, "big_score", None),
]


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r", "\n") if p.exists() else ""


# steps that write to their log at least every few minutes; the rest can go quiet for a while
QUICK = {"encore_separate", "encore_mert_own", "encore_mert_sep", "r17_mert_bass_extract"}


def stalled(logname, quick) -> bool:
    """True when neither the step's log nor run.log has changed for far longer than the step ever
    stays quiet: the run died (a crash or restart killed it) rather than still working."""
    newest = max((p.stat().st_mtime for p in (V3 / f"{logname}.log", LOG) if p.exists()), default=0)
    return time.time() - newest > (45 if quick else 180) * 60


def live(sid, logname, total):
    """(fraction done, hours left, detail) for a running step, from its own log; None if unknown."""
    text = read(V3 / f"{logname}.log")
    if sid == "encore_separate":
        m = re.findall(r"^(\d+) of \d+ songs to separate", text, re.M)
        done = len(re.findall(r"^\d+ \d+ .*s/song", text, re.M))
        rate = re.findall(r"\((\d+)s/song", text)
        if m:
            left = int(m[0])
            sec = int(rate[-1]) if rate else 39
            return done / left, (left - done) * sec / 3600, f"{done:,} of {left:,} songs"
    if total:  # training: "step N loss L Ts", T counted from the process start
        pts = [(int(a), int(b)) for a, b in re.findall(r"^step (\d+) loss \S+ (\d+)s", text, re.M)]
        if pts:
            n = pts[-1][0]
            recent = [p for p in pts[-20:] if p[1] < pts[-1][1] and p[0] < n]
            spd = (pts[-1][1] - recent[0][1]) / (n - recent[0][0]) if recent else 1.0
            return n / total, (total - n) * spd / 3600, f"step {n:,} of {total:,}"
        return 0.0, None, "starting"
    m = (re.findall(r"^(\d+)/(\d+) \(([\d.]+)s each\)", text, re.M)
         or re.findall(r"^(\d+) (\d+) .*\(([\d.]+)s/song\)", text, re.M))
    if m:
        a, b, s = int(m[-1][0]), int(m[-1][1]), float(m[-1][2])
        return a / b, (b - a) * s / 3600, f"{a:,} of {b:,}"
    return None


def main():
    log = read(LOG)
    log = log[log.rfind(AFTER):] if AFTER in log else log
    start = log.find(BEGIN)
    log = log[start:] if start >= 0 else ""
    lines = log.strip().splitlines()
    started = {l.split()[0] for l in lines if re.match(r"^\S+ start ", l)}
    paused = bool(lines) and lines[-1].startswith("paused") or (V3 / "PAUSE").exists()
    failed = [l.split()[0] for l in lines if " FAILED " in l and not (DONE / l.split()[0]).exists()]

    steps, have, total, left_h, running = [], 0.0, 0.0, 0.0, None
    for sid, part, label, est, logname, units in STEPS:
        st, pct, detail = "waiting", 0.0, ""
        if (DONE / sid).exists():
            st, pct = "done", 1.0
        elif sid in failed:
            st = "failed"
        elif sid in started:
            st = "paused" if paused else "running"
            got = live(sid, logname, units)
            if got:
                pct, hrs, detail = got
                left_h += hrs if hrs is not None else est * (1 - pct)
            else:
                left_h += est / 2
                pct = 0.5 if st == "running" else 0.0
            if st == "running" and stalled(logname, units or sid in QUICK):
                st = "stalled"
            running = running or sid
        if st == "waiting":
            left_h += est
        total += est
        have += est * pct
        steps.append({"id": sid, "part": part, "label": label, "state": st, "pct": round(pct, 4), "detail": detail, "hours": est})

    state = ("done" if END in log else "failed" if failed else "paused" if paused
             else "stalled" if any(s["state"] == "stalled" for s in steps) else "running")
    eta = datetime.now() + timedelta(hours=left_h)
    out = json.dumps({
        "run": RUN,
        "updated": datetime.now().strftime("%a %b %d, %I:%M %p").replace(" 0", " "),
        "updated_ts": int(time.time()),
        "state": state,
        "pct": round(have / total, 4) if total else 0,
        "eta": eta.strftime("%a %b %d, around %I %p").replace(" 0", " ") if state == "running" else "",
        "hours_left": round(left_h, 1),
        "steps": steps,
    })
    print(out)
    if "--doc" in sys.argv:  # also bake it into the page, so it shows even without the live copy
        page = DOC.read_text(encoding="utf-8")
        page = re.sub(r'(<script id="run-data" type="application/json">).*?(</script>)',
                      lambda m: m[1] + out.replace("<", "\\u003c") + m[2], page, count=1, flags=re.S)
        DOC.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
