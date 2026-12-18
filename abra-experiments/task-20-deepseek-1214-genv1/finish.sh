#!/usr/bin/env bash
# Automatic readback for a fully scored Task-20 batch. Never dispatch new work.
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../.."
campaign="$here/t20-deepseek-1214-genv1"
batch="$campaign/t20-main"
py="$PWD/.local/general-rollout/omni/py312/bin/python"
export PYTHONPATH="$PWD/general-rollout:$PWD/.local/omni/main-extra"
export PYTHONDONTWRITEBYTECODE=1
exec 9>"$campaign/checks/finish.lock"
flock -n 9

"$py" - "$batch" <<'PY'
import sys, time
from pathlib import Path
from core import allocation, ledger
from core.files import read

batch = Path(sys.argv[1])
while True:
    state = read(batch / "status.json")
    if state["scored"] + state["quarantined"] == state["planned"] == 2679:
        grants = read(batch.parent / "allocation.json")
        if not state["reserved_runs"] and allocation.totals(grants) == allocation.ZERO:
            if state["quarantined"] or state["unknown"] or state["holds"]:
                sys.exit("Review unresolved records before certification")
            try:
                with ledger.locked(batch):
                    break
            except BlockingIOError:
                pass
    time.sleep(30)
PY
stage() {
    printf '%s %s\n' "$(date -u +%FT%TZ)" "$1"
}
stage certify
"$py" general-rollout/rollout certify "$batch" >/dev/null
stage compare
"$py" "$here/results.py"
stage retire
"$py" general-rollout/rollout retire "$batch" >/dev/null
stage settle
PYTHONPATH="$PYTHONPATH:$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages" \
    "$py" general-rollout/rollout settle "$campaign" >/dev/null
stage summary
"$py" "$here/summary.py"
stage complete
