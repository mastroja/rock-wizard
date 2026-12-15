#!/bin/bash
# Run 16 (about 1 night): better ears. MERT-v1-330M (chc.mert), a model pre-trained on a huge amount
# of music, hears every guitar stem once (train.mert_feats); Blaze 3.1's recipe is then trained again
# with what MERT heard as an extra input next to the spectrograms (--ext mert), and scored against
# Blaze 3.1 on the test songs. Nothing here goes into the app by itself. Run 15 (resume.sh q) waits
# for this, to be redone on whichever Blaze wins.
#   bash train/run_v3r.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh r
cd "$(dirname "$0")/.."
source train/run_lib.sh
keep_awake "v3 part 16 training done"
log "v3 part 16 training start"
step mert_fit "$PY -m train.mert_feats fit" data/v3/mert_fit.log
step mert_extract "$PY -m train.mert_feats extract" data/v3/mert_extract.log
step train_blaze_mert "$PY -m train.train guitar_hr --data v3 --dm-src sw --ext mert --steps 30000 --hidden 256 --dm-frac 0.6 --rel --size --layers 4 --wide 2 --win 3072 --batch 6 --pitch-aug 2 --lr 1e-3 --out models/v3/blaze_mert.pt" \
     data/v3/train_blaze_mert.log
step calibrate_blaze_mert "$PY -m train.calibrate guitar models/v3/blaze_mert.pt" data/v3/calibrate_blaze_mert.log
step compare_blaze_mert "$PY -m train.compare guitar models/v3/guitar_sw.pt models/v3/blaze_mert.pt" data/v3/compare_blaze_mert.log
grep -A12 "test songs in both" data/v3/compare_blaze_mert.log >> $LOG
log "v3 part 16 training done"
