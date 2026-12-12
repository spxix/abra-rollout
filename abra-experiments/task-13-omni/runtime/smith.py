"""Calibrate a frozen SWE-smith profile with independent, model-free DinD controls."""

import os, sys, traceback, shlex
from pathlib import Path
from control import (
    D,
    PRIVATE,
    G,
    live,
    old,
    commit,
    ledger,
    abra,
    archive,
    grade,
    read,
    freeze,
    encoded,
    write,
    need,
    sha,
)
from benchmarks import swe_smith as mod


def control(record, index, kind):
    item = read(record)[index]
    group, ref = read(PRIVATE / "runtime" / record.name.removeprefix("registry-"))[
        index
    ]
    need(group == item["group"] and group.startswith("SWE-smith-"))
    m = "sha256:" + item["dev"]["manifest"]["sha256"]
    repo = "spx-sandbox/swe-smith"
    tag = "sha-" + m[7:31]
    path = D / "mirror/swe-smith" / tag
    need(
        read(path / "published.json")["digest"] == m
        and read(path / "receipt.json")["source"] == item["source_sha256"]
    )
    profile = PRIVATE / "runtime/profiles" / (sha(ref.encode()) + ".json")
    raw = profile.read_bytes()
    info = read(profile)
    need(info["instance"]["image_name"] == ref)
    prefix = "omni-" + group.lower() + "-" + m[7:19]
    baseline_dir = D / "controls" / prefix
    selected = commit
    if (baseline_dir / "result.json").exists():
        baseline = read(baseline_dir / "result.json")
    else:
        # The identity probe uses final-message quiescence, which requires Python.
        # A failed probe is diagnostic only. All four worktree controls must independently
        # pass full archival, cleanup and identity checks on the restart-capable image.
        baseline = read(baseline_dir / "audit-failed.json")
        need(
            baseline["metrics"]["kill_ok"]
            and baseline["metrics"]["export_error"] == "artifact_operation_failed"
            and not baseline["probe"]["tools"]["python3"]
        )
        selected = "3b4d2fc9957f835faeebd6e63daa10b1017d5f96"
    need(baseline["metrics"]["network"] == "none" and baseline["probe"]["tools"]["git"])
    name = prefix + "-" + kind
    root = D / "controls" / name
    old.c = c = dict(
        live.ready(selected), resources=dict(cpuMillis=4000, memoryMiB=16384)
    )
    with ledger.locked(root):
        if (root / "result.json").exists():
            return
        clear = live.gate(c)
        schedule = read(G / "configs/schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        instruction = b"Run the offline official control."
        extra = {}
        if kind == "initialize":
            fault = profile.with_suffix(".patch").read_bytes()
            data = {"initial.patch": fault}
            extra["pre_solve"] = dict(file="initial.patch", sha256=sha(fault))
            cmd = [
                "set -eu",
                'test "$(git rev-list --count --all)" = 1',
                'test -z "$(git remote)"',
                'test -z "$(git tag)"',
                "test ! -e .git/logs",
                "test ! -e /tests",
                "test ! -e /solution",
                "git diff --quiet HEAD",
            ]
            cmd += ["test ! -e " + shlex.quote(x) for x in info["remove"]]
            cmd += ["git rev-parse HEAD >/logs/base"]
            v = dict(
                command="\n".join(cmd),
                files={},
                outputs={"base": dict(path="/logs/base", required=True)},
            )
            timeout = 180
        else:
            data, v, timeout = mod.replay(info, b"", control=kind)
        spec = dict(
            mode="verify",
            execution_env="dind",
            instance_id=name,
            cwd=item["dev"]["cwd"],
            tools=[],
            artifact_mode="git_patch",
            patch_source="worktree",
            timeout_sec=timeout,
            limits=dict(cpu=4, memory_mib=12288),
            image=old.api.REGISTRY + "/" + repo + "@" + m,
            prompt_sha256=sha(instruction),
            verification=v,
            **extra,
        )
        freeze(
            root / "contract.json",
            dict(
                group=group,
                source=item["source_sha256"],
                profile=sha(raw),
                network=False,
                image=spec["image"],
                model_requests=0,
                script=sha(Path(__file__).read_bytes()),
                adapter=sha(Path(mod.__file__).read_bytes()),
            ),
        )
        s = ledger.Sample("swe_smith", name, 1)
        dest = archive.packet(root, s, "verify") / "inputs"
        files = data | {"instruction.md": instruction, "task_spec.json": encoded(spec)}
        for k, v in files.items():
            write(dest / k, v)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {name: dict(sample=vars(s), files=hashes, backend="dind", clear=clear)}
        payload = abra.payload(
            c, schedule, clear, s.dataset, "dind", {name: (dest, hashes)}, True
        )
        rec, task, _ = old.run(root, "verify", meta, payload)
        proof = archive.capture(root, rec, task)
        archive.validate(root, rec, task, proof)
        a, outputs = grade.original(root, s, proof, "verify")
        r = a["receipt"]
        need(
            not r.get("oom_observed")
            and r["image_cwd"] == "/testbed"
            and r["network"] == "none"
            and r["kill_ok"]
            and r["quiesced"]
        )
        if kind == "initialize":
            need(
                outputs["base"].decode().strip() == r["base_sha"]
                and r["pre_solve_sha256"] == sha(fault)
            )
            result = dict(base=r["base_sha"], initial_sha256=sha(fault))
        else:
            result = mod.verified_with_reference(
                outputs, {}, r["verifier_issues"], info
            )
            result["expected"] = int(kind == "oracle")
            if kind == "nop":
                need(outputs["initial.patch"])
                write(profile.with_suffix(".patch"), outputs["initial.patch"])
        freeze(
            root / "result.json",
            dict(
                identity=proof["identity"],
                result=result,
                metrics={
                    k: r.get(k)
                    for k in (
                        "sandbox_id",
                        "kill_ok",
                        "model_requests",
                        "memory_peak_bytes",
                        "guest_disk_free_bytes",
                    )
                },
            ),
        )
        print(name, result, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        control(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
