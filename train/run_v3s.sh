#!/bin/bash
# Run 17 (about 1-2 nights): more training songs. ~2,470 official game charts from Chorus Encore that the
# library doesn't have (train.encore; kept on S: as training-only songs, never in the game's folders)
# are unpacked and indexed into data/v3/index_plus.json (library + Encore; Encore songs are always
# "train", so val and test are unchanged). Their own guitar/bass/drum tracks give training files in
# minutes; then BS-RoFormer separates each full mix the way the app hears songs (~37 s a song, the
# long part), and the music model (MERT) hears both. No model is trained here.
#   bash train/run_v3s.sh      (progress: data/v3/run.log)
# Pause: bash train/pause.sh   Resume: bash train/resume.sh s
cd "$(dirname "$0")/.."
source train/run_lib.sh
export RW_V3_INDEX=data/v3/index_plus.json
keep_awake "v3 part 17 more songs done"
log "v3 part 17 more songs start"
until grep -q "^downloaded" "/s/RockWizard training/encore/download.log" 2>/dev/null; do sleep 60; done
step encore_unpack "$PY -m train.encore unpack" data/v3/encore_unpack.log
step encore_index "$PY -m train.encore index" data/v3/encore_index.log
step encore_feats_own "$PY -m train.feats_v3 guitar_hr,bass_hr,drums" data/v3/encore_feats_own.log
step encore_mert_own "$PY -m train.mert_feats extract" data/v3/encore_mert_own.log
step encore_separate "tools/sepenv/Scripts/python -m train.separate_sw" data/v3/encore_separate.log
step encore_feats_sep "$PY -m train.feats_v3 guitar_hr,bass_hr,drums" data/v3/encore_feats_sep.log
step encore_mert_sep "$PY -m train.mert_feats extract" data/v3/encore_mert_sep.log
log "v3 part 17 more songs done"
