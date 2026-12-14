#!/bin/bash
# Run 14 (a few hours, not started): the note-by-note writer (train.fret_writer). Keeps Blaze 3.1's
# note times and learns to write each note's frets in order, from what Blaze heard and the frets
# before it. Scored on test songs against Blaze's own frets on exactly the same notes.
# Nothing here goes into the app by itself.
#   bash train/run_v3p.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh p
cd "$(dirname "$0")/.."
source train/run_lib.sh
keep_awake "v3 part 14 training done"
log "v3 part 14 training start"
step fretw_cache "$PY -m train.fret_writer cache" data/v3/fretw_cache.log
step train_fret_writer "$PY -m train.fret_writer train --steps 30000" data/v3/train_fret_writer.log
step score_fret_writer "$PY -m train.fret_writer score" data/v3/score_fret_writer.log
grep -A6 "^test songs" data/v3/score_fret_writer.log >> $LOG
log "v3 part 14 training done"
