#!/usr/bin/env bash
set -eo pipefail
umask 077
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/.cache/abra-leaderboard-official/venv/bin/python
until [[ -f $D/g2/off.json && -f $D/g2/medium.json && -f $D/g2/max.json ]]; do sleep 10; done
if [[ ! -f $D/task12-mixed/retirement.json ]]; then
  [[ ! -f $D/task12-mixed/events.jsonl && ! -f $D/g3/task12-external/events.jsonl ]] || exit 2
  "$PY" -Bu "$D/drill.py"
fi
"$PY" -Bu "$D/check_drill.py"
for name in multi formal; do
  if [[ $name == formal ]]; then "$PY" -Bu "$D/pipeline.py" compare; fi
  if [[ ! -f $D/task12-$name/retirement.json ]]; then
    "$PY" -Bu "$D/measure.py" "$name" | tail -2
    "$PY" -Bu "$D/finish.py" "$D/task12-$name"
  fi
  if [[ $name == multi ]]; then "$PY" -Bu "$D/multi.py"; fi
done
