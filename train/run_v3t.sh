#!/bin/bash
# Run 17, training half (about 3 days): every part learns again from the library plus the Encore
# songs prepared by train/run_v3s.sh (data/v3/index_plus.json; val and test are the library's own).
#  1. Guitar twice, the Blaze recipe at 60,000 steps (twice Blaze 3.1's, for ~3.7x the songs): plain,
#     and with better ears (MERT, --ext mert). Both calibrated and scored head to head on test songs;
#     the winner is the better average of timing, exact frets, hammer-ons and sustains
#     (train.pick_ears). The winner then gets the tap add-on (train.tap_head), as Blaze 3.2 did.
#  2. Bass (Quake recipe, 60,000 steps) with better ears only if better ears won for guitar; its
#     own MERT PCA and listening pass come first then (train.mert_feats --inst bass).
#  3. Drums (Thunder recipe on separated stems, 50,000 steps).
# Each new model is scored against what the app uses now. Nothing goes into the app by itself.
#   bash train/run_v3t.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh t
cd "$(dirname "$0")/.."
source train/run_lib.sh
export RW_V3_INDEX=data/v3/index_plus.json
keep_awake "v3 part 17 training done"
log "v3 part 17 training start"
BLAZE="guitar_hr --data v3 --dm-src sw --steps 60000 --hidden 256 --dm-frac 0.6 --rel --size --layers 4 --wide 2 --win 3072 --batch 6 --pitch-aug 2 --lr 1e-3"

step r17_train_blaze "$PY -m train.train $BLAZE --out models/v3/blaze17.pt" data/v3/r17_train_blaze.log
step r17_calibrate_blaze "$PY -m train.calibrate guitar models/v3/blaze17.pt" data/v3/r17_calibrate_blaze.log
step r17_train_blaze_ears "$PY -m train.train $BLAZE --ext mert --out models/v3/blaze17_ears.pt" data/v3/r17_train_blaze_ears.log
step r17_calibrate_blaze_ears "$PY -m train.calibrate guitar models/v3/blaze17_ears.pt" data/v3/r17_calibrate_blaze_ears.log
step r17_compare_blaze_vs_31 "$PY -m train.compare guitar models/v3/guitar_sw.pt models/v3/blaze17.pt" data/v3/r17_compare_blaze_vs_31.log
step r17_compare_ears "$PY -m train.compare guitar models/v3/blaze17.pt models/v3/blaze17_ears.pt" data/v3/r17_compare_ears.log
step r17_pick_ears "$PY -m train.pick_ears data/v3/r17_compare_ears.log" data/v3/r17_pick_ears.log
EARS=$(tail -1 data/v3/r17_pick_ears.log | tr -d '\r')
if [ "$EARS" != mert ] && [ "$EARS" != plain ]; then log "r17: no head-to-head result, stopping"; exit 1; fi
log "r17 guitar head to head (plain vs better ears): $(grep '^average' data/v3/r17_pick_ears.log) -> $EARS"
if [ "$EARS" = mert ]; then WINNER=blaze17_ears; else WINNER=blaze17; fi
step r17_tap "$PY -m train.tap_head --base models/v3/$WINNER.pt --out models/v3/blaze17_tap.pt" data/v3/r17_tap.log
step r17_compare_blaze_app "$PY -m train.compare guitar models/guitar.pt models/v3/blaze17_tap.pt" data/v3/r17_compare_blaze_app.log

QUAKE="bass_hr --data v3 --dm-src sw --steps 60000 --hidden 192 --dm-frac 0.6 --rel"
if [ "$EARS" = mert ]; then
  step r17_mert_bass_fit "$PY -m train.mert_feats fit --inst bass" data/v3/r17_mert_bass.log
  [ -f data/v3/mert/pca_bass.npz ] && cp data/v3/mert/pca_bass.npz models/mert/pca_bass.npz  # the app needs it to chart with a better-ears bass model
  step r17_mert_bass_extract "$PY -m train.mert_feats extract --inst bass" data/v3/r17_mert_bass.log
  QUAKE="$QUAKE --ext mert_bass"
fi
step r17_train_quake "$PY -m train.train $QUAKE --out models/v3/quake17.pt" data/v3/r17_train_quake.log
step r17_calibrate_quake "$PY -m train.calibrate bass models/v3/quake17.pt" data/v3/r17_calibrate_quake.log
step r17_compare_quake "$PY -m train.compare bass models/bass.pt models/v3/quake17.pt" data/v3/r17_compare_quake.log

step r17_train_thunder "$PY -m train.train drums --data v3 --dm-src sw --steps 50000 --hidden 192 --dm-frac 0.6 --out models/v3/thunder17.pt" \
     data/v3/r17_train_thunder.log
step r17_compare_thunder "$PY -m train.compare drums models/drums.pt models/v3/thunder17.pt" data/v3/r17_compare_thunder.log

for c in blaze_vs_31 ears blaze_app quake thunder; do
  echo "== r17 compare $c" >> $LOG
  grep -v Warning data/v3/r17_compare_$c.log | grep -A12 "songs in both" >> $LOG
done
log "v3 part 17 training done"
