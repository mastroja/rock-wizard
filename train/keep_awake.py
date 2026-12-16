"""python train/keep_awake.py <marker> <log file> : keep Windows from idle-sleeping (the same
request a video player makes) until the log contains the marker, the run pauses, or 30 hours
pass."""
import ctypes
import sys
import time
from pathlib import Path

MARK, LOG = sys.argv[1], Path(sys.argv[2])
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
start = time.time()
# only lines written after this helper started count: the log may already end with an older
# run's "paused ..." line, which used to make the helper quit at once and let the PC sleep.
# Any "paused" line after that counts, not just the last one: another line (such as a queued
# run standing down) can land after it within the minute between checks.
seen = len(LOG.read_text(errors="replace")) if LOG.exists() else 0
while time.time() - start < 30 * 3600:
    if LOG.exists():
        text = LOG.read_text(errors="replace")[seen:]
        lines = text.strip().splitlines()
        if MARK in text or any(l.startswith("paused") for l in lines):
            break
    time.sleep(60)
ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
