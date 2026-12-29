"""Cloud DinD interactive task-builder adapter (`benchmarks/traj2task_builder`).

Seeds the full pre-mutation workspace (`C1` + `C3` + `C4` anchors) into `/app/repo` via `pre_solve`
(`initial.patch`, up to 32 MiB on `:v3` `workdir_ready` base images) and creates `/opt/task_build/`
for authoring `instruction.md`, `metadata.json` (`steps`), and `hidden_tests/`.

`post_verify` injects the tamper-proof `/tests/truth_bundle.tar` AFTER `solve` terminates, enforces
the 4+3 anti-cheat hard locks (locked `C3` hashes, `C2` absence, deterministic `apply_mutations_to_s0`
replay, `<=20%` / 80-line stub cap, anti-spoiler + secret regex check, and read-only `cand` dual-state
`nop=0.0` & `oracle=1.0` execution), and exports `/logs/verifier/task_artifacts.tar.gz` when passed.
"""

from __future__ import annotations

import collections
import json
import shlex
import zipfile
from pathlib import Path
from core.files import encoded, sha
from .._harbor import output

backend = "dind"
allow_internet = False
dependencies = ("_closed.py", "_harbor.py")

_SOURCES_ROOT = Path(__file__).resolve().parents[3] / ".data/raw/general-rollout"
_LOCK_CACHE: dict[str, tuple[tuple[int, int, int], dict]] = {}


def _resolve_lock(lock: dict, src: Path | None = None) -> dict:
    if "cases" in lock:
        return lock
    rel = lock["dynamic_source_rel"]
    fp = (src if src is not None else _SOURCES_ROOT) / rel
    st = fp.stat()
    sig = (st.st_ino, st.st_mtime_ns, st.st_size)
    cached = _LOCK_CACHE.get(str(fp))
    if cached and cached[0] == sig:
        return cached[1]
    data = json.loads(fp.read_text(encoding="utf-8"))
    _LOCK_CACHE[str(fp)] = (sig, data)
    return data


def image(lock, cid):
    resolved = _resolve_lock(lock)
    return resolved["cases"][cid]["image"]


def _make_builder_setup_command(workdir: str) -> str:
    q_wd = shlex.quote(workdir)
    return (
        f"set -eu; mkdir -p {q_wd} /opt/task /opt/task_build/hidden_tests; "
        f"chown -R root:root {q_wd} /opt/task /opt/task_build; "
        "rm -rf /opt/task_build/*; mkdir -p /opt/task_build/hidden_tests; "
        f"cd {q_wd}; "
        "rm -rf -- .git * .[!.]* ..?* 2>/dev/null || true; "
        "git init -q --template= -b main; "
        "git -c user.name=Evaluator -c user.email=evaluator@localhost commit --allow-empty -qm empty"
    )


def prepare(src, lock, wanted=None):
    from .._closed import digest

    resolved = _resolve_lock(src=src, lock=lock)
    all_cases = resolved["cases"]
    archives_map = resolved.get("archives") or {}
    default_arc = resolved.get("archive_rel", "")
    default_sha = resolved.get("archive_sha256", "")

    if wanted is not None:
        cids = sorted(set(wanted) & all_cases.keys())
    else:
        cids = sorted(all_cases.keys())

    by_archive: dict[str, list[str]] = collections.defaultdict(list)
    for cid in cids:
        arc = all_cases[cid].get("archive_rel") or default_arc
        by_archive[arc].append(cid)

    opened_zips: dict[str, zipfile.ZipFile] = {}
    try:
        for arc in sorted(by_archive):
            exp_sha = all_cases[by_archive[arc][0]].get("archive_sha256") or archives_map.get(arc) or default_sha
            zpath = src / arc
            if digest(zpath) != exp_sha:
                raise ValueError(f"traj2task_builder archive mismatch: {arc}")
            opened_zips[arc] = zipfile.ZipFile(zpath)

        for cid in cids:
            meta = all_cases[cid]
            arc = meta.get("archive_rel") or default_arc
            z = opened_zips[arc]
            base = meta["folder"]
            prompt_b = z.read(base + "instruction.md")
            init_patch = z.read(base + "initial.patch")
            truth_tar = z.read(base + "truth_bundle.tar")

            workdir = "/app/repo"
            files = {
                "instruction.md": prompt_b,
                "initial.patch": init_patch,
                "truth_bundle.tar": truth_tar,
            }
            hidden = {
                "truth_bundle.tar": dict(
                    path="/tests/truth_bundle.tar",
                    sha256=sha(truth_tar),
                )
            }
            outputs = {
                "reward.txt": output("reward.txt", required=True),
                "reward.json": output("reward.json", required=True),
                "verify-stdout.txt": output("verify-stdout.txt", required=False, log=True),
                "task_artifacts.tar.gz": output("task_artifacts.tar.gz", required=False),
            }
            verify_cmd = (
                "set -uo pipefail; "
                "mkdir -p /logs/verifier /tests && chown root:root /logs/verifier && chmod 0755 /logs/verifier; "
                "printf '0\\n' > /logs/verifier/reward.txt; "
                "printf '{\"reward\":0,\"score\":0,\"outcome\":\"post_verify_incomplete\"}\\n' > /logs/verifier/reward.json; "
                "tar -xf /tests/truth_bundle.tar -C /tests && rm -f /tests/truth_bundle.tar; "
                "/usr/local/bin/python3 -I /tests/verify_and_package.py > /logs/verifier/verify-stdout.txt 2>&1 || true; "
                "exit 0"
            )
            spec = dict(
                cwd=workdir,
                task_env=meta.get("task_env") or {},
                artifact_mode="git_patch",
                patch_source="worktree",
                timeout_sec=int(meta.get("timeout_sec", 900)),
                allow_internet=False,
                setup_command=_make_builder_setup_command(workdir),
                pre_solve=dict(file="initial.patch", sha256=sha(init_patch)),
                post_verify=dict(
                    command=verify_cmd,
                    timeout_sec=int(meta.get("verify_timeout_sec", 300)),
                    files=hidden,
                    outputs=outputs,
                ),
            )
            yield cid, (
                files,
                spec,
                encoded({"id": cid, "sub_tier": meta.get("sub_tier", ""), "primary_stack": meta.get("primary_stack", "")}),
            )
    finally:
        for z in opened_zips.values():
            z.close()


def grade(ref, a, files, *, src, lock):
    receipt = a.get("receipt") or {}
    cmd_exit = receipt.get("command_exit")
    issues = receipt.get("verifier_issues") or {}

    if cmd_exit in (124, 137):
        return dict(score=0, label="post_verify_timeout")

    raw_txt = (files.get("reward.txt") or b"").strip()
    if raw_txt in (b"1", b"1.0"):
        value = 1
    elif raw_txt in (b"0", b"0.0"):
        value = 0
    else:
        raise ValueError(f"invalid traj2task_builder reward.txt: {raw_txt!r}")

    detail = {}
    if "reward.json" in files:
        try:
            detail = json.loads(files["reward.json"].decode("utf-8", "replace"))
        except Exception:
            detail = {}

    if value == 1:
        artifact_b = files.get("task_artifacts.tar.gz") or b""
        if cmd_exit != 0 or issues or len(artifact_b) < 64:
            raise ValueError(
                f"passing traj2task_builder sample missing valid task_artifacts.tar.gz "
                f"(exit={cmd_exit}, issues={issues}, bytes={len(artifact_b)})"
            )
        return dict(score=1, label="pass")

    unexpected_issues = {k: v for k, v in issues.items() if k not in ("task_artifacts.tar.gz", "verify-stdout.txt")}
    if cmd_exit not in (0, 124, 137) or unexpected_issues:
        raise ValueError(f"unexpected traj2task_builder verifier failure: exit={cmd_exit}, issues={issues}")

    outcome = str(detail.get("outcome") or "build_rejected")[:64]
    return dict(score=0, label=outcome)
