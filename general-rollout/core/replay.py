"""Replay the original verification or judge evidence. Never call a model."""

import tempfile
from pathlib import Path
from backends.abra import require as need
from core import grade
from core.errors import InconclusiveVerifier
from core.archive import material
from core.files import sha, read, encoded


def recorded_verification(batch, s, meta, mod, ref, a, files):
    """Re-evaluate archived test evidence only. A changed verifier needs a fresh sandbox."""
    proof = read(batch / s.path / "verification.json")
    receipt, logs = grade.original(batch, s, proof, "verify")
    data, spec, timeout = mod.verify_input(grade.SOURCES, s.case, ref, a, files)
    verified = receipt["receipt"]
    if (
        s.dataset == "deepcoder"
        and "input.json" in data
        and "input.json.gz" in verified["verification"]["files"]
    ):
        data, spec, _ = mod.packed(data, spec, timeout)
    need(verified["verification"] == spec)
    need(
        {k: sha(v) for k, v in data.items()}
        == {k: v["sha256"] for k, v in spec["files"].items()}
    )
    issues = verified["verifier_issues"]
    if hasattr(mod, "verified_with_reference"):
        return mod.verified_with_reference(logs, files, issues, ref)
    return mod.verified(logs, files, issues)


def recorded_judge(batch, s, ref, answer, *, folder=None):
    """Use the production stage parser on a private copy. Missing calls cannot go online."""
    from benchmarks._llm_judge import judge, JudgeExhausted, TransportExhausted
    from core.quota import QuotaPaused

    if folder is None:
        folder = material(batch, s) / s.path.name / "judge"
    model = read(batch / "schedule.json")["judge"]["model"]
    n = len(list(folder.glob("*.request")))
    need(n > 0 and n == len(list(folder.glob("*.json"))))
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        copy = Path(tmp)
        before = {}
        for i in range(n):
            for suffix in ("request", "json"):
                name = f"{i}.{suffix}"
                data = (folder / name).read_bytes()
                before[name] = sha(data)
                (copy / name).write_bytes(data)
            try:
                result = judge(
                    copy, s.dataset, ref, answer, model, {}, lambda: True, None
                )
            except QuotaPaused:
                # The next recorded call is allowed only if the protocol needed it.
                need(i + 1 < n)
            except (JudgeExhausted, TransportExhausted, InconclusiveVerifier):
                need(i + 1 == n)
                need(
                    all(sha((folder / k).read_bytes()) == v for k, v in before.items())
                )
                raise
            else:
                need(i + 1 == n)
        need(all(sha((folder / k).read_bytes()) == v for k, v in before.items()))
        return result


def recorded_score(batch, s, meta):
    try:
        result = grade.evaluate(
            batch, s, meta, verify=recorded_verification, replay_judge=recorded_judge
        )
    except ValueError as exc:
        if s.dataset != "tmax" or str(exc) != "verify TMax environment":
            raise
        from benchmarks.tmax.replay import failed_subprocess

        result = failed_subprocess(batch, s)
    if result.get("error_message"):
        result = dict(result)
        result["error_message_sha256"] = sha(encoded(result.pop("error_message")))
    return result
