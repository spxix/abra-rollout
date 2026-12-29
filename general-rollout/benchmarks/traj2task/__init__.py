"""Thin Harbor 0.25 DinD adapter for traj-to-task reconstructed software engineering tasks.

Supports two workspace-seeding modes on the 3 shared offline sandbox base images:
  1. Unbounded `pre_solve` binary git-patch mode (`workdir_ready=True`, `:v3` base images with `/app/repo`
     pre-initialized): streams `initial.patch` up to 32 MiB via `reseed.sh` with `cwd="/app/repo"`,
     bypassing the 32 KiB `setup_command` ceiling completely.
  2. Legacy `setup_command` inline `lzma+base64` mode (`workdir_ready=False`, `:v2` base images) for
     backwards-compatible replay/certification of Wave 1 `TierA` runs.
"""

from __future__ import annotations

import base64
import collections
import io
import json
import lzma
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path
from core.errors import InconclusiveVerifier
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


def _pack_tar(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for rel_p in sorted(members):
            raw = members[rel_p]
            info = tarfile.TarInfo(name=rel_p)
            info.size = len(raw)
            info.mtime = 1793534400  # deterministic 2026-11-01T12:00:00Z
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mode = 0o755 if rel_p.endswith(".sh") else 0o644
            tf.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


def _base_tar_to_git_patch(base_tar: bytes) -> bytes:
    """Deterministically convert S0 `base.tar` into a binary git patch for `pre_solve` (`reseed.sh`)."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
        }
        subprocess.run(["git", "init", "-q", "--template=", "-b", "main"], cwd=repo, env=env, check=True)
        subprocess.run(
            ["git", "-c", "user.name=Evaluator", "-c", "user.email=evaluator@localhost", "commit", "--allow-empty", "-qm", "empty"],
            cwd=repo,
            env=env,
            check=True,
        )
        with tarfile.open(fileobj=io.BytesIO(base_tar), mode="r:*") as tf:
            tf.extractall(repo)
        for sub_git in list(repo.rglob(".git")):
            if sub_git != repo / ".git":
                if sub_git.is_dir() and not sub_git.is_symlink():
                    shutil.rmtree(sub_git)
                else:
                    sub_git.unlink()
        subprocess.run(["git", "add", "-f", "-A"], cwd=repo, env=env, check=True)
        res = subprocess.run(
            ["git", "diff", "--cached", "--binary", "HEAD"],
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
        )
        return res.stdout


def _make_workdir_reset_command(workdir: str) -> str:
    q_wd = shlex.quote(workdir)
    return (
        f"set -eu; mkdir -p {q_wd} /opt/task; chown -R root:root {q_wd} /opt/task; cd {q_wd}; "
        "rm -rf -- .git * .[!.]* ..?* 2>/dev/null || true; "
        "git init -q --template= -b main; "
        "git config core.logAllRefUpdates false; "
        "git -c user.name=Evaluator -c user.email=evaluator@localhost commit --allow-empty -qm empty"
    )


def _make_setup_command(base_tar: bytes, workdir: str) -> str:
    b64 = base64.b64encode(lzma.compress(base_tar, preset=6)).decode("ascii")
    q_wd = shlex.quote(workdir)
    py_unpack = (
        "import base64,io,lzma,os,tarfile;"
        f"os.makedirs({workdir!r},exist_ok=True);"
        f"raw=lzma.decompress(base64.b64decode({b64!r}));"
        f"tarfile.open(fileobj=io.BytesIO(raw)).extractall({workdir!r})"
    )
    cmd = (
        f"set -e; rm -rf {q_wd}; mkdir -p {q_wd} /opt/task; "
        f"python3 -c {shlex.quote(py_unpack)}; "
        f"cd {q_wd}; "
        "git init -q -b main; git add -A; "
        "GIT_AUTHOR_DATE='2026-11-01T12:00:00+0000' GIT_COMMITTER_DATE='2026-11-01T12:00:00+0000' "
        "git -c user.name='task' -c user.email='task@example.invalid' -c commit.gpgsign=false "
        "commit -q -m 'initial baseline'; "
        f"chown -R agent:agent {q_wd} 2>/dev/null || true"
    )
    if len(cmd.encode("utf-8")) > 32000:
        raise ValueError(f"setup_command exceeds 32 KiB DinD cap ({len(cmd)} bytes)")
    return cmd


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
    namelists: dict[str, list[str]] = {}
    try:
        for arc in sorted(by_archive):
            exp_sha = all_cases[by_archive[arc][0]].get("archive_sha256") or archives_map.get(arc) or default_sha
            zpath = src / arc
            if digest(zpath) != exp_sha:
                raise ValueError(f"traj2task archive mismatch: {arc}")
            zf = zipfile.ZipFile(zpath)
            opened_zips[arc] = zf
            namelists[arc] = zf.namelist()

        for cid in cids:
            meta = all_cases[cid]
            arc = meta.get("archive_rel") or default_arc
            z = opened_zips[arc]
            base = meta["folder"]
            cfg = tomllib.loads(z.read(base + "task.toml").decode())
            prompt_b = z.read(base + "instruction.md")
            tests = {
                n[len(base) + len("tests/"):]: z.read(n)
                for n in namelists[arc]
                if n.startswith(base + "tests/") and not n.endswith("/")
            }
            if "test.sh" not in tests or "base.tar" not in tests:
                raise ValueError(f"missing tests/test.sh or tests/base.tar for {cid}")

            base_tar = tests["base.tar"]
            tests_bundle = _pack_tar(tests)
            workdir = (cfg.get("environment") or {}).get("workdir", "/app/repo")
            q_wd = shlex.quote(workdir)
            workdir_ready = bool(meta.get("workdir_ready", False))

            files = {
                "instruction.md": prompt_b,
                "tests_bundle.tar": tests_bundle,
            }
            hidden = {
                "tests_bundle.tar": dict(
                    path="/tests/tests_bundle.tar",
                    sha256=sha(tests_bundle),
                )
            }
            outputs = {
                "reward.txt": output("reward.txt", required=True),
                "reward.json": output("reward.json", required=False),
                "test-stdout.txt": output("test-stdout.txt", required=False, log=True),
                "candidate.diff": output("candidate.diff", required=False),
            }
            collect_and_verify = (
                "set -e; mkdir -p /logs/artifacts /logs/verifier /tests; "
                "tar -xf /tests/tests_bundle.tar -C /tests; "
                "rm -f /tests/tests_bundle.tar; "
                'W=$(mktemp -d); mkdir -p "$W/repo"; cd "$W/repo"; '
                "tar --no-same-owner -xf /tests/base.tar; "
                "git init -q --template= -b main; git add -A; "
                "git -c user.name=c -c user.email=c@localhost commit --allow-empty -qm base; "
                "find . -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +; "
                f"(tar -C {q_wd} --exclude=.git --exclude=__pycache__ --exclude=.pytest_cache "
                "--exclude=.mypy_cache --exclude=.ruff_cache --exclude='*.pyc' --exclude=node_modules "
                "--exclude=target --exclude=.cargo --exclude=CMakeFiles --exclude=.cache --exclude=.venv "
                "--exclude=venv --exclude='*.o' --exclude='*.rlib' --exclude='*.rmeta' -cf - . 2>/dev/null || true) "
                "| tar --no-same-owner -xf -; "
                "git add -A -f >/dev/null 2>&1 || true; "
                "git diff --cached --binary --no-ext-diff --no-textconv HEAD > /logs/artifacts/model.patch 2>/dev/null || : > /logs/artifacts/model.patch; "
                'cd / && rm -rf "$W"; '
                "bash /tests/test.sh; "
                "(head -c 65536 /logs/artifacts/model.patch > /logs/verifier/candidate.diff 2>/dev/null || true); "
                "(test -s /logs/verifier/candidate.diff || echo '# (no text diff)' > /logs/verifier/candidate.diff)"
            )
            if workdir_ready:
                init_patch = _base_tar_to_git_patch(base_tar)
                if init_patch:
                    files["initial.patch"] = init_patch
                    spec = dict(
                        cwd=workdir,
                        task_env=(cfg.get("environment") or {}).get("env", {}),
                        artifact_mode="git_patch",
                        patch_source="worktree",
                        timeout_sec=int((cfg.get("agent") or {}).get("timeout_sec", 1200)),
                        allow_internet=False,
                        setup_command=_make_workdir_reset_command(workdir),
                        pre_solve=dict(file="initial.patch", sha256=sha(init_patch)),
                        post_verify=dict(
                            command=collect_and_verify,
                            timeout_sec=int((cfg.get("verifier") or {}).get("timeout_sec", 300)),
                            files=hidden,
                            outputs=outputs,
                        ),
                    )
                else:
                    spec = dict(
                        cwd=workdir,
                        task_env=(cfg.get("environment") or {}).get("env", {}),
                        artifact_mode="final_message",
                        timeout_sec=int((cfg.get("agent") or {}).get("timeout_sec", 1200)),
                        allow_internet=False,
                        setup_command=_make_workdir_reset_command(workdir),
                        post_verify=dict(
                            command=collect_and_verify,
                            timeout_sec=int((cfg.get("verifier") or {}).get("timeout_sec", 300)),
                            files=hidden,
                            outputs=outputs,
                        ),
                    )
            else:
                spec = dict(
                    cwd="/",
                    task_env=(cfg.get("environment") or {}).get("env", {}),
                    artifact_mode="final_message",
                    timeout_sec=int((cfg.get("agent") or {}).get("timeout_sec", 1200)),
                    allow_internet=False,
                    setup_command=_make_setup_command(base_tar, workdir),
                    post_verify=dict(
                        command=collect_and_verify,
                        timeout_sec=int((cfg.get("verifier") or {}).get("timeout_sec", 300)),
                        files=hidden,
                        outputs=outputs,
                    ),
                )
            yield cid, (files, spec, encoded({"id": cid, "primary_stack": meta.get("primary_stack", "")}))
    finally:
        for z in opened_zips.values():
            z.close()


def grade(ref, a, files, *, src, lock):
    receipt = a.get("receipt") or {}
    cmd_exit = receipt.get("command_exit")
    issues = receipt.get("verifier_issues") or {}

    if cmd_exit in (124, 137):
        return dict(score=0, label="verifier_timeout")

    raw_txt = (files.get("reward.txt") or b"").strip()
    if raw_txt in (b"1", b"1.0"):
        value = 1
    elif raw_txt in (b"0", b"0.0"):
        value = 0
    else:
        raise ValueError(f"invalid traj2task reward.txt: {raw_txt!r}")

    fatal_issues = {k: v for k, v in issues.items() if k not in ("candidate.diff", "reward.json", "test-stdout.txt")}
    if value == 1 and (cmd_exit != 0 or fatal_issues):
        raise ValueError("incomplete traj2task verification on passing sample")
    if value == 0 and ("reward.txt" in issues or (cmd_exit not in (0, 124, 137))):
        raise ValueError(f"unexpected traj2task verifier failure: exit={cmd_exit}, issues={issues}")

    detail = {}
    if "reward.json" in files:
        try:
            detail = json.loads(files["reward.json"].decode("utf-8", "replace"))
        except Exception:
            detail = {}
    if detail.get("outcome") == "verifier_error":
        return dict(score=0, label="verifier_error")

    return dict(score=value, label="pass" if value else "fail")
