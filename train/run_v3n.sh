#!/bin/bash
# Run 12 (~10 h): drums on the bigger network. The app's drums (Drums 2) are still the small
# October network on the v2 set; the best drum recipe since is run 5's drums_hq (Demucs drums at
# 44.1 kHz, so hi-hats and cymbals keep their top end). This trains that recipe on the network
# Guitar 7 uses (4 attention layers, wider convolutions, longer windows) and the bigger set: the
# ~170 songs that came in since October get their full-quality Demucs stems first (run 11 only
# made BS-RoFormer ones, which were worse for drums in run 9). Compared with run 5's drums_hq
# (same features, small network, smaller set) and with the app's drums.
#   bash train/run_v3n.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh n
cd "$(dirname "$0")/.."
source train/run_lib.sh
keep_awake "v3 part 12 done"
log "v3 part 12 start"
step separate_hq_more "$PY -m train.separate_hq" data/v3/separate_hq_more.log
step features_hq_more "$PY -m train.feats_v3 drums_hq" data/v3/features_hq_more.log
step train_drums_big "$PY -m train.train drums_hq --data v3 --dm-src ft --steps 30000 --hidden 256 --dm-frac 0.6 --layers 4 --wide 2 --win 3072 --batch 6 --lr 1e-3 --out models/v3/drums_big.pt" \
     data/v3/train_drums_big.log
step compare_drums_big_hq "$PY -m train.compare drums models/v3/drums_hq.pt models/v3/drums_big.pt" data/v3/compare_drums_big_hq.log
grep -v Warning data/v3/compare_drums_big_hq.log >> $LOG
step compare_drums_big "$PY -m train.compare drums models/drums.pt models/v3/drums_big.pt" data/v3/compare_drums_big.log
grep -v Warning data/v3/compare_drums_big.log >> $LOG
log "v3 part 12 done"
