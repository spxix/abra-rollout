#!/usr/bin/env bash
# Keep the original controller running. Regulate only after acceptance. No dispatch or retries here.
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../.."
campaign="$here/budget-256k/t20-budget-256k"
batch="$campaign/t20-256k"
py="$PWD/.local/general-rollout/omni/py312/bin/python"
export PYTHONPATH="$PWD/general-rollout:$PWD/.local/omni/main-extra"
export PYTHONDONTWRITEBYTECODE=1
exec 9>"$campaign/checks/finish.lock"
flock -n 9
stage() {
    printf '%s %s\n' "$(date -u +%FT%TZ)" "$1"
}
stage pilot
while [[ ! -f "$campaign/checks/pilot.json" ]]; do sleep 10; done
stage regulate
"$py" "$here/budget.py" regulate 9>&- >"$campaign/checks/workers/regulation.log" 2>&1 &
regulator=$!
printf '%s\n' "$regulator" >"$campaign/checks/workers/regulator.pid"
"$py" - "$batch" <<'PY'
import sys, time
from pathlib import Path
from core import allocation, ledger
from core.files import read

batch = Path(sys.argv[1])
while True:
    status = read(batch / 'status.json')
    if status['scored'] + status['quarantined'] == status['planned'] == 543:
        grants=read(batch.parent / 'allocation.json')
        if not status['reserved_runs'] and allocation.totals(grants) == allocation.ZERO:
            if status['quarantined'] or status['unknown'] or status['holds']:
                sys.exit('Review unresolved records before certification')
            try:
                with ledger.locked(batch):
                    break
            except BlockingIOError:
                pass
    time.sleep(20)
PY
stage certify
"$py" general-rollout/rollout certify "$batch" >/dev/null
stage compare
"$py" "$here/budget_results.py"
stage summary
"$py" "$here/budget_summary.py"
stage retire
"$py" general-rollout/rollout retire "$batch" >/dev/null
stage settle
PYTHONPATH="$PYTHONPATH:$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages" \
    "$py" general-rollout/rollout settle "$campaign" >/dev/null
wait "$regulator"
stage complete
