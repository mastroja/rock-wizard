"""How long a job has left.

The progress bar's fraction doesn't move at a steady rate, so it isn't used. Each finished job
records how long each of its steps took; the estimate is the usual time of the steps still to
come, sped up or slowed down by how this job has gone so far (a long song, or a graphics card
that is busy with something else).
"""
import json
import statistics
import time
from pathlib import Path

FILE = Path.home() / ".rockwizard_times.json"
KEEP = 20  # finished jobs remembered per kind
DOWNLOAD = "Downloading the song"  # depends on the internet, not on the PC: says nothing about pace

# seconds per step until this PC has finished a job of that kind
DEFAULTS = {
    "convert": {DOWNLOAD: 12, "Reading your song": 8, "Splitting it into instruments": 65,
                "Finding the beat": 10, "Writing the notes": 30, "Saving the song folder": 5},
    "update": {"Reading the song's audio": 40, "Finding the guitar": 20, "Finding the beat": 10, "Writing the new notes": 25},
    "rechart": {"Reading your chart": 5, "Splitting it into instruments": 70, "Writing the parts": 30, "Saving the song": 5},
    "spots": {"Reading the song's audio": 10, "Finding the guitar": 40, "Finding the unsure spots": 15},
    "fill": {"Reading the song's audio": 10, "Listening again, closer": 40, "Writing the new notes": 10},
}

_runs: dict | None = None


def _load() -> dict:
    global _runs
    if _runs is None:
        try:
            _runs = json.loads(FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _runs = {}
    return _runs


def typical(kind: str, step: str) -> float:
    times = [r[step] for r in _load().get(kind, []) if step in r]
    return statistics.median(times) if times else DEFAULTS.get(kind, {}).get(step, 20.0)


def total(job) -> float:
    return sum(typical(job.kind, s) for s in job.steps)


def _done_steps(job) -> list[tuple[str, float]]:
    """(step, seconds) of each step the job has got through. The first one counts from the start."""
    out = []
    for n, ((step, began), (_, ended)) in enumerate(zip(job.marks, job.marks[1:])):
        if step < len(job.steps):
            out.append((job.steps[step], ended - (job.started if n == 0 else began)))
    return out


def left(job, now: float | None = None) -> float:
    """Seconds a running job probably still needs."""
    now = now or time.time()
    if not job.marks:
        return max(total(job) - (now - job.started), 5.0)
    step, began = job.marks[-1]
    if step >= len(job.steps):
        return 0.0
    if len(job.marks) == 1:
        began = job.started
    done = [(s, t) for s, t in _done_steps(job) if s != DOWNLOAD]
    usual = sum(typical(job.kind, s) for s, _ in done)
    pace = min(max(sum(t for _, t in done) / usual, 0.5), 3.0) if usual >= 8 else 1.0
    name = job.steps[step]
    expect = typical(job.kind, name) * (1.0 if name == DOWNLOAD else pace)
    now_left = max(expect - (now - began), expect * 0.1, 3.0)  # running late: still a little to go
    return now_left + pace * sum(typical(job.kind, s) for s in job.steps[step + 1:])


def record(job) -> None:
    """Remember how long a finished job's steps took."""
    times = {s: round(t, 1) for s, t in _done_steps(job)}
    if not times:
        return
    runs = _load()
    runs[job.kind] = (runs.get(job.kind, []) + [times])[-KEEP:]
    try:
        FILE.write_text(json.dumps(runs), encoding="utf-8")
    except OSError:
        pass  # the estimate is a nicety; never fail a finished job over it
