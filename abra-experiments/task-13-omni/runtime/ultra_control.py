"""Check the published UltraTerminal separate-verifier protocol on fresh guests."""

import os, sys, shlex, traceback
from pathlib import Path
from control import (
    D,
    PRIVATE,
    G,
    live,
    old,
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
from benchmarks import ultraterminal as mod

commit = "3b4d2fc9957f835faeebd6e63daa10b1017d5f96"


def control(record, index, kind):
    item = read(record)[index]
    group, ref = read(PRIVATE / "runtime" / record.name.removeprefix("registry-"))[
        index
    ]
    need(group == "ultra-hard" and sha(ref.encode()) == item["source_sha256"])
    m = "sha256:" + item["dev"]["manifest"]["sha256"]
    repo = "spx-sandbox/ultraterminal"
    tag = "sha-" + m[7:31]
    path = D / "mirror/ultraterminal" / tag
    need(
        read(path / "published.json")["digest"] == m
        and read(path / "receipt.json")["source"] == item["source_sha256"]
    )
    (row,) = [
        r
        for p in (PRIVATE / "data/ultra_probes").glob("*.json")
        if (r := read(p))["pool"] == "mimo_code"
    ]
    cid = row["id"]
    expected = row["sha256"]
    case = dict(image_cwd=item["dev"]["cwd"], source_sha256=item["source_sha256"])
    material, options, _ = mod.material(cid, expected, case)
    path, cfg = mod.source(cid, expected)
    prefix = "omni-ultra-code-" + m[7:19]
    name = prefix + "-" + kind
    root = D / "controls" / name
    old.c = c = dict(
        live.ready(commit), resources=dict(cpuMillis=4000, memoryMiB=16384)
    )
    with ledger.locked(root):
        if (root / "result.json").exists():
            return
        clear = live.gate(c)
        schedule = read(G / "configs/schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        instruction = b"Run the offline official control."
        if kind.endswith("-verify"):
            variant = kind.removesuffix("-verify")
            prev = read(root.parent / (prefix + "-" + variant) / "result.json")
            model = (
                PRIVATE / "runtime" / (prefix + "-" + variant + ".patch")
            ).read_bytes()
            need(sha(model) == prev["result"]["patch_sha256"])
            data, v, timeout = mod.replay(cid, expected, model)
        else:
            need(kind in ("oracle", "nop"))
            data, files, commands = (
                mod.attachments(path, "solution") if kind == "oracle" else ({}, {}, [])
            )
            commands = ["set -eu", *commands]
            if kind == "oracle":
                commands += [
                    "mv /logs/solution /solution",
                    "bash /solution/solve.sh >/logs/oracle.log 2>&1",
                ]
            commands += [
                "bash -c "
                + shlex.quote(material["export.sh"].decode())
                + " -- /logs/output.patch"
            ]
            v = dict(
                command="\n".join(commands),
                files=files,
                outputs={
                    "output.patch": dict(path="/logs/output.patch", required=True)
                },
            )
            timeout = int(cfg["agent"]["timeout_sec"])
        options.pop("patch_export")
        spec = dict(
            options,
            mode="verify",
            execution_env="dind",
            instance_id=name,
            tools=[],
            timeout_sec=timeout,
            limits=dict(
                cpu=cfg["environment"]["cpus"],
                memory_mib=cfg["environment"]["memory_mb"],
            ),
            image=old.api.REGISTRY + "/" + repo + "@" + m,
            prompt_sha256=sha(instruction),
            verification=v,
        )
        freeze(
            root / "contract.json",
            dict(
                group=group,
                source=item["source_sha256"],
                archive=expected,
                network=False,
                image=spec["image"],
                model_requests=0,
                script=sha(Path(__file__).read_bytes()),
                adapter=sha(Path(mod.__file__).read_bytes()),
            ),
        )
        s = ledger.Sample("ultraterminal", name, 1)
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
        need(not r.get("oom_observed") and r["task_cwd"] == "/testbed")
        if kind.endswith("-verify"):
            result = mod.verified(outputs, {"model.patch": model}, r["verifier_issues"])
            result["expected"] = int(variant == "oracle")
        else:
            patch = outputs["output.patch"]
            write(PRIVATE / "runtime" / (name + ".patch"), patch)
            result = dict(patch_sha256=sha(patch), bytes=len(patch))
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
