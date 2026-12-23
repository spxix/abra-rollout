#!/usr/bin/env bash
# "attach" never starts another controller for the first open batch.
set -euo pipefail
source abra-experiments/task-29-general-rollout/env.sh
private=".data/processed/${D##*/}"
test "$(stat -c %a "$private")" = 700
git check-ignore -q "$private/driver.lock"
exec 9>"$private/driver.lock"
flock -n 9
mode=${1:-run}
[[ "$mode" == attach || "$mode" == run ]]
for n in {1..10}; do
    printf -v name "t29-b%02d" "$n"
    root="$D/$name"
    if [[ -e "$root/checks/settlement.json" || -e "$root/checks/interim.json" ]]; then continue; fi
    echo "$(date -Is) $name $mode"
    if [[ "$mode" == run ]]; then
        "$PY" -B - "$n" <<'PY'
import sys
from batch import root_for, read, require
from core import grade,allocation
from forecast import freeze_next
n = int(sys.argv[1])
if n > 1:
    require(allocation.MAX_CAPACITY["sandbox_slots"] >= 288)
    c = read(root_for(n-1)/"checks/config.json")
    if grade.quota(c["teachers"]["gemini"]["provider"]).paused():
        sys.exit("teacher paused")
    freeze_next(n-1)
PY
        # Finish in-flight publications before recording the new registry baseline.
        if [[ -f "$private/image-queue/worker-ahead/lock" ]]; then
            flock "$private/image-queue/worker-ahead/lock" true
        fi
        "$PY" -B "$D/operate.py" prepare "$n"
        dest="$private/$name"
        "$PY" -B -c 'import batch,sys; batch.fixtures(batch.PRIVATE/sys.argv[1]/"index.json")' "$name" >>"$dest/fixtures.log" 2>&1 9>&- &
        (
            "$PY" -Bu "$D/image_queue.py" "$n"
            "$PY" -Bu "$D/bind_ready.py" "$n" >>"$dest/bind.log" 2>&1 &
            if [[ "$n" -lt 10 ]]; then
                "$PY" -Bu "$D/sync_queue.py" "$n" ahead 1 >>"$dest/ahead.log" 2>&1 &
            fi
            "$PY" -Bu "$D/sync_queue.py" "$n" sync 2
        ) >>"$dest/mirror.log" 2>&1 9>&- &
        "$PY" -Bu "$D/operate.py" run "$n" >>"$dest/operator.log" 2>&1 9>&- &
        "${py[@]}" -u "$D/office_replay.py" "$n" >>"$dest/office.log" 2>&1 9>&- &
        (
            for i in 1 2; do
                "$PY" -Bu "$D/recover.py" "$n"
                [[ -e "$root/$name-science/report.json" ]] && exit 0
            done
            "$PY" -Bu "$D/recover.py" "$n" audit
        ) >>"$dest/science.log" 2>&1 9>&- &
    fi
    status=$("$PY" -B -c 'import sys,disk_queue; print(disk_queue.wait(int(sys.argv[1])))' "$n")
    mode=run
    echo "$(date -Is) $name $status"
    if [[ "$status" == interim ]]; then
        "${py[@]}" "$D/settlement.py" interim "$n"
    else
        [[ "$status" == close ]]
        "${py[@]}" "$D/settlement.py" "$n"
    fi
done
if [[ $(find "$D" -path '*/t29-b??/checks/settlement.json' -type f | wc -l) != 10 ]]; then
    echo "$(date -Is) pending recovery before publication"
    exit 0
fi
if [[ ! -e "$D/checks/2026-12-22-v1-published.json" ]]; then
    "${py[@]}" "$D/settlement.py" publish
fi
