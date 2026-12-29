# Source at the root of the primary checkout. Set REVISION to the frozen checkout for a live campaign.
umask 077
export OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
D=abra-experiments/task-39-general-data-v4-rollout
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
export PYTHONPATH="${REVISION:-$PWD}/general-rollout:$PWD/.local/task-39-libs:$PWD/.local/omni/main-extra:$PWD/.local/task36-py/lib/python3.12/site-packages:$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages:$PWD/.local/general-rollout/omni/py312/lib/python3.12/site-packages"
