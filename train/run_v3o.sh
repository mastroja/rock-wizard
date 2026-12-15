#!/bin/bash
# Run 13 (about an hour, not started): the two cheap experiments before the note-by-note writer.
# Taps: a small side network on the app's guitar model that learns which notes are taps, with
# every existing weight frozen, so notes come out exactly as before (train.tap_head). Compared
# with the app's model: the note scores must match to the last digit, and tap F1 is the news
# (run 11's all-in-one tap output managed 0.158).
# Rhythm: five fine-tunes, each leaving out a fifth of the 25 songs with a rhythm chart, scored
# against the guitar model as it is and against copying the lead chart (train.rhythm).
# Nothing here goes into the app by itself.
#   bash train/run_v3o.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh o
cd "$(dirname "$0")/.."
source train/run_lib.sh
keep_awake "v3 part 13 training done"
log "v3 part 13 training start"
step train_guitar_taphead "$PY -m train.tap_head" data/v3/train_guitar_taphead.log
step compare_guitar_taphead "$PY -m train.compare guitar models/guitar.pt models/v3/guitar_taphead.pt" data/v3/compare_guitar_taphead.log
grep -v Warning data/v3/compare_guitar_taphead.log >> $LOG
step rhythm_index "$PY -m train.rhythm index" data/v3/score_rhythm.log
for k in 0 1 2 3 4; do
  step train_rhythm_$k "$PY -m train.train guitar_hr --data v3 --dm-src sw --index data/v3/rhythm_fold$k.json --steps 1500 --hidden 256 --dm-frac 1.0 --rel --size --layers 4 --wide 2 --win 3072 --batch 6 --pitch-aug 2 --lr 1e-4 --init models/v3/guitar_sw.pt --out models/v3/rhythm_fold$k.pt" \
       data/v3/train_rhythm.log
done
step score_rhythm "$PY -m train.rhythm score" data/v3/score_rhythm.log
grep -A12 "^rhythm part" data/v3/score_rhythm.log >> $LOG
log "v3 part 13 training done"
