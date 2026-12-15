#!/bin/bash
# Run 15 (about 4 nights): the note-by-note writer, done properly. Run 14's writer learned from what
# Blaze heard on its own training songs, which it knows by heart (top fret in the real chord 64% vs
# 48% on new songs), so it learned to copy Blaze. Here 4 copies of Blaze are trained with Blaze 3.1's
# recipe, each leaving out a quarter of the training songs (train.oof); every training song is then
# heard by the copy that never saw it, and the writer learns from that. Val and test are unchanged.
# Nothing here goes into the app by itself.
#   bash train/run_v3q.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh q
cd "$(dirname "$0")/.."
source train/run_lib.sh
keep_awake "v3 part 15 training done"
log "v3 part 15 training start"
step oof_index "$PY -m train.oof index" data/v3/oof_index.log
for k in 0 1 2 3; do
  step train_blaze_fold$k "$PY -m train.train guitar_hr --data v3 --dm-src sw --index data/v3/blaze_fold$k.json --steps 30000 --hidden 256 --dm-frac 0.6 --rel --size --layers 4 --wide 2 --win 3072 --batch 6 --pitch-aug 2 --lr 1e-3 --out models/v3/blaze_fold$k.pt" \
       data/v3/train_blaze_fold$k.log
done
step fretw_oof_cache "$PY -m train.fret_writer cache --oof --dir data/v3/fretw_oof" data/v3/fretw_oof_cache.log
step oof_check "$PY -m train.oof check --dir data/v3/fretw_oof" data/v3/oof_check.log
cat data/v3/oof_check.log >> $LOG
step train_fret_writer_oof "$PY -m train.fret_writer train --steps 30000 --dir data/v3/fretw_oof --out models/v3/fret_writer_oof.pt" data/v3/train_fret_writer_oof.log
step score_fret_writer_oof "$PY -m train.fret_writer score --dir data/v3/fretw_oof --out models/v3/fret_writer_oof.pt" data/v3/score_fret_writer_oof.log
grep -A6 "^test songs" data/v3/score_fret_writer_oof.log >> $LOG
log "v3 part 15 training done"
