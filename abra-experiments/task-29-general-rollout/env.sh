# Source from the workspace root.
umask 077
D=abra-experiments/task-29-general-rollout
B=abra-experiments/task-28-next-data-integration
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
export PYTHONPATH="$PWD/.local/omni/main-extra:$PWD/general-rollout:$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages:$PWD/$D:$PWD/$B:$PWD/.local/omni/runtime/env/lib/python3.12/site-packages:$HOME/.cache/abra-easy-bench-official/venv/lib/python3.12/site-packages:$PWD/.local/general-rollout/dialogue"
py=(uv run --offline --no-project --python "$PY" --with pillow==13.0.0 python -B)
