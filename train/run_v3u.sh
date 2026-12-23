#!/bin/bash
# Run 15b (about 30 minutes): run 15's writer again, reading only Blaze's 13 outputs per note.
# Run 15's writer read Blaze's trunk features too, but the 4 held-out copies were trained apart
# (from scratch), so their trunk features mean different things from each other and from Blaze 17,
# which hears the val and test songs. The writer scored 0.138 exact frets, half of Blaze's 0.277.
# Outputs mean the same thing in every copy. Reuses run 15's cache (data/v3/fretw_oof).
# To beat on the 52 test songs: Blaze 17's own frets on the same notes, 0.277 exact frets.
# Nothing here goes into the app by itself.
#   bash train/run_v3u.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh u
cd "$(dirname "$0")/.."
source train/run_lib.sh
export RW_V3_INDEX=data/v3/index_plus.json
BASE=models/v3/blaze17_tap.pt
keep_awake "v3 part 15b training done"
log "v3 part 15b training start"
step train_fret_writer_oof_out "$PY -m train.fret_writer train --outputs-only --steps 30000 --base $BASE --dir data/v3/fretw_oof --out models/v3/fret_writer_oof_out.pt" data/v3/train_fret_writer_oof_out.log
step score_fret_writer_oof_out "$PY -m train.fret_writer score --outputs-only --base $BASE --dir data/v3/fretw_oof --out models/v3/fret_writer_oof_out.pt" data/v3/score_fret_writer_oof_out.log
grep -A6 "^test songs" data/v3/score_fret_writer_oof_out.log >> $LOG
log "v3 part 15b training done"
