#!/bin/bash
# Start a v3 run once the current one ends: bash train/after.sh p
# Waits for the running run to finish; if it was paused (data/v3/PAUSE), the queued run is not started.
cd "$(dirname "$0")/.."
LOG=data/v3/run.log
echo "run $1 queued to start after the current run $(date)" >> $LOG
# hold the PC awake through the hand-off: the running run's helper lets go as soon as it ends,
# and an idle PC can fall asleep in the minute or two before the queued run starts its own.
# This helper lets go once a "run $1 ..." line (starting / not started) is written.
powershell.exe -NoProfile -Command "Start-Process -WindowStyle Hidden -WorkingDirectory '$(pwd -W)' \
  -FilePath '.venv\\Scripts\\pythonw.exe' -ArgumentList 'train/keep_awake.py','\"run $1 \"','$LOG'"
while [ -f data/v3/RUNNING ] && kill -0 "$(cat data/v3/RUNNING 2>/dev/null)" 2>/dev/null; do sleep 60; done
if [ -f data/v3/PAUSE ]; then echo "run $1 not started: the run before it was paused $(date)" >> $LOG; exit 0; fi
sleep 30  # let the finished run release the GPU
echo "run $1 starting $(date)" >> $LOG
exec bash train/resume.sh "$1"
