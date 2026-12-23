#!/bin/bash
# Run 18, "the big one" (a pilot of 2-3 hours, then about a day): one model from the guitar audio
# to the whole guitar chart (train.big_one). Blaze 17's ears plus a decoder that writes each note's
# time, frets, sustain, hammer-on and tap in order, seeing the notes it already wrote.
# The pilot is the first 5,000 of the 60,000 steps; the run then stops for a look and goes on only
# once data/v3/BIG_GO exists (touch it, then bash train/resume.sh v).
# To beat on the 52 test songs: Blaze 17, 0.277 exact frets, 0.850 notes at the right time.
# Nothing here goes into the app by itself.
#   bash train/run_v3v.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh v
cd "$(dirname "$0")/.."
source train/run_lib.sh
export RW_V3_INDEX=data/v3/index_plus.json
keep_awake "v3 part 18 training done"
log "v3 part 18 training start"
step big_pilot "$PY -m train.big_one train --steps 60000 --stop-at 5000" data/v3/big_pilot.log
[ -f $DONE/big_pilot ] || exit 0
if [ ! -f data/v3/BIG_GO ]; then
  log "paused after the pilot: waiting for a look before the full run"
  # keep_awake stops at a "paused" line
  exit 0
fi
step big_train "$PY -m train.big_one train --steps 60000" data/v3/big_train.log
[ -f $DONE/big_train ] || exit 0
step big_score "$PY -m train.big_one score" data/v3/big_score.log
grep -A12 "^test songs" data/v3/big_score.log >> $LOG
log "v3 part 18 training done"
