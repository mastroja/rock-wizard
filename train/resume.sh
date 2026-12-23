#!/bin/bash
# Resume (or start) a v3 run: bash train/resume.sh a|b|...|j   (a = part 1 ... g = part 7, h = part 8 separation, i = part 8 training, j = part 9, k = part 10, l = part 11 data, m = part 11 training, n = part 12 drums, o = part 13 taps and rhythm, p = part 14 note-by-note writer, q = part 15 writer with held-out Blaze copies, r = part 16 better ears (MERT), s = part 17 more songs (Encore), t = part 17 training, u = part 15b writer on outputs only, v = part 18 the big one)
# Finished steps are skipped and a paused training run continues from its last snapshot.
# Runs in the foreground; launch it detached (e.g. Start-Process) to keep it going.
cd "$(dirname "$0")/.."
rm -f data/v3/PAUSE
exec bash train/run_v3${1:-a}.sh
