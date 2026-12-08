"""Task-4 input freezing, credential checks and atomic evidence."""

import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
import fcntl

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OLD = HERE.parent / "task-3-coding"
MATH = HERE.parent / "task-2-math-knowledge"
PRIVATE = ROOT / ".private"
RESTRICTED = PRIVATE / HERE.name
sys.path.extend([str(OLD), str(ROOT / "examples/deepseek")])
from runtime import now, sha, read
from service import credential_values, model_config, MODEL

SERVICE = "ds41_metagross_tmp_router"
WITHHELD = set()


@contextmanager
def lock():
    with open(
        RESTRICTED / "run.lock",
        "a",
        opener=lambda path, flags: os.open(path, flags, 0o600),
    ) as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def encoded(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def check_public(data, private=PRIVATE):
    for key in credential_values(private):
        if (
            key.encode() in data
            or json.dumps(key, ensure_ascii=False)[1:-1].encode() in data
        ):
            raise ValueError("Credential-bearing public artifact")


def write(path, data, *, frozen=False):
    path = Path(path)
    private = path.is_relative_to(RESTRICTED)
    if not private:
        check_public(data)
    boundary = RESTRICTED if private else HERE
    if (
        boundary not in path.parents
        or boundary not in path.resolve().parents
        or path.is_symlink()
    ):
        raise ValueError("Unexpected artifact path")
    for d in reversed(path.parents):
        if d.is_relative_to(boundary):
            d.mkdir(mode=0o700 if private else 0o755, exist_ok=True)
            if d.is_symlink() or (private and d.stat().st_mode & 0o077):
                raise ValueError("Invalid output directory")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), 0o600 if private else 0o644)
            os.fsync(f.fileno())
            if frozen:
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    if (
                        not path.is_file()
                        or path.is_symlink()
                        or path.read_bytes() != data
                    ):
                        raise ValueError("Frozen artifact changed")
            else:
                os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def save(path, value, *, frozen=False):
    return write(path, encoded(value), frozen=frozen)


def update_ops(**changes):
    """Publish task progress while preserving the separately timestamped cloud observation."""
    path = ROOT / "abra-ops/state.json"
    state = read(path)
    if state.get("active_task") != HERE.name:
        raise ValueError("Operations ledger is owned by another active task")
    if "active_runs" in changes:
        state["active_runs"] = changes.pop("active_runs")
    state["tasks"][HERE.name].update(changes)
    state["updated_at"] = now()
    encoded_state = encoded(state)
    check_public(encoded_state)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encoded_state)
        f.flush()
        os.fchmod(f.fileno(), 0o644)
        os.fsync(f.fileno())
    os.replace(f.name, path)


def closed_disposition(pi_stops, receipt_stop, answer, ready, infra_cause=None):
    stops = set(pi_stops) | {receipt_stop}
    if stops & {"length", "max_tokens"}:
        return "model_zero", "length"
    if stops & {"stop", "end_turn"}:
        if not (answer or "").strip():
            return "model_zero", "empty"
        if ready and pi_stops and receipt_stop in {"stop", "end_turn"}:
            return "grade", "ready"
        return "review", "archive_incomplete"
    if (
        infra_cause in {"gateway_error", "platform_error"}
        and not (answer or "").strip()
    ):
        return "infrastructure", infra_cause
    return "review", "no_verified_termination"


def closed_archive_outcome(
    pi_stops, receipt_stop, puck_stop, visible, answer, ready, cause
):
    stops = list(pi_stops)
    if puck_stop in {"length", "max_tokens"}:
        stops.append(puck_stop)
    # An empty Pi text field is a model result even when the wrapper emits a fallback.
    body = visible if visible is not None else (answer or "")
    decision, reason = closed_disposition(stops, receipt_stop, body, ready, cause)
    if decision == "grade" and (
        visible is None or visible.strip() != (answer or "").strip()
    ):
        return "review", "inconsistent_final_answer", body
    return decision, reason, body
