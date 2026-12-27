#!/usr/bin/env python3
"""Auditable HTTP 413 input-splitting transport recovery for Task-33 (contests verify & openthoughts solve).

Preserves every original test byte and SHA-256 verification inside the guest sandbox.
Re-submits each absent 413 run under its existing UUID without modifying frozen general-rollout/.
"""

import fcntl
import json
import os
import shlex
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))

from backends import abra, analysis_host  # noqa: E402
from benchmarks import contests  # noqa: E402
from core import archive, campaign, controller, grade, ledger  # noqa: E402
from core.files import declared, encoded, freeze, read, sha, write  # noqa: E402
from core.prepare import BASE as ROLLOUT_BASE, validate_material  # noqa: E402

require = abra.require
PART = 24 * 1024**2
SPLIT_THRESHOLD = 45 * 1024**2
_ORIG_CONTESTS_VERIFY = contests.verify_input
_ORIG_MANIFEST = ledger.manifest
_ORIG_ARCHIVE_INPUTS = archive.inputs


def is_locked(path: Path) -> bool:
    if not path.exists():
        return False
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True


def split_contests(data, spec, timeout):
    require(
        set(data) == {"input.gz", "testlib.h", "runner.py"}
        and spec["command"] == "python3 /tests/runner.py"
    )
    require(
        spec["files"]
        == {k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()}
    )
    raw = data["input.gz"]
    step = max(PART, (len(raw) + 5) // 6)
    parts = {
        f"suite-{i // step}.bin": raw[i : i + step] for i in range(0, len(raw), step)
    }
    require(1 < len(parts) <= 6 and b"".join(parts.values()) == raw)
    sent = {k: v for k, v in data.items() if k != "input.gz"} | parts
    command = (
        "import pathlib,hashlib,sys;root=pathlib.Path('/tests');"
        f"parts=[root/k for k in {list(parts)!r}];data=b''.join(f.read_bytes() for f in parts);"
        f"hashlib.sha256(data).hexdigest()=='{sha(raw)}' or sys.exit(73);"
        "(root/'input.gz').write_bytes(data);[f.unlink() for f in parts]"
    )
    packed = dict(
        spec,
        command="python3 -c " + shlex.quote(command) + " && " + spec["command"],
        files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in sent.items()},
    )
    return sent, packed, timeout


def split_seeds(data):
    raw = data["seeds.json"]
    spec = json.loads(data["task_spec.json"])
    guest = spec["guest"]
    mount = guest["mounts"]["seeds.json"]
    custom = guest["custom_tools"]
    require(mount == dict(name="seeds.json", mode="400", sha256=sha(raw)))
    require(
        custom["init"] == "python3 /tmp/abra-guest/bridge.py init"
        and spec["solve_user"] == "root"
    )
    require(
        spec["mode"] == "solve"
        and spec["execution_env"] == "dind"
        and not spec["allow_internet"]
    )
    require(set(guest["mounts"]) == {"bridge.py", "seeds.json"})
    step = max(PART, (len(raw) + 4) // 5)
    blocks = {
        f"seed-{i // step}.bin": raw[i : i + step] for i in range(0, len(raw), step)
    }
    require(1 < len(blocks) <= 5 and b"".join(blocks.values()) == raw)
    root = "/tmp/abra-guest/"
    names = " ".join(root + k for k in blocks)
    path = root + "seeds.json"
    prefix = (
        f"cat {names} > {path} && chmod 400 {path} && "
        f"echo '{sha(raw)}  {path}' | sha256sum -c - >/dev/null && rm {names} && "
    )
    mounts = {k: dict(name=k, mode="400", sha256=sha(v)) for k, v in blocks.items()}
    wire = dict(
        spec,
        guest=dict(
            guest,
            mounts={"bridge.py": guest["mounts"]["bridge.py"], **mounts},
            custom_tools=dict(custom, init=prefix + custom["init"]),
        ),
    )
    sent = {k: v for k, v in data.items() if k != "seeds.json"} | blocks
    sent["task_spec.json"] = encoded(wire)
    require(len(sent) <= 10 and all(len(v) <= step for v in sent.values()))
    validate_material(sent, wire, "dind")
    return sent


def install_hooks(main: Path):
    """Install in-memory transport verification hooks for any staged 413 proofs in main."""
    tdir = main / "checks" / "transport"
    if not tdir.exists():
        return
    contest_proofs = {}
    seed_proofs = {}
    for p in sorted(tdir.glob("*/transport.json")):
        z = read(p)
        for item in z.get("cases", []):
            if item["kind"] == "contests_verify":
                contest_proofs[item["sample_sha256"]] = item
            elif item["kind"] == "openthoughts_seed":
                seed_proofs[item["sample_sha256"]] = item

    if contest_proofs:

        def patched_verify_input(src, cid, ref, a, files):
            built = _ORIG_CONTESTS_VERIFY(src, cid, ref, a, files)
            key = sha(encoded(vars(ledger.Sample("contests", cid, 1))))
            if key not in contest_proofs:
                return built
            z = contest_proofs[key]
            require(sha(built[0]["input.gz"]) == z["before"]["input.gz"])
            sent, v, t = split_contests(*built)
            require(
                all(sha(f) == z["files"][k] for k, f in sent.items())
                and t == z["timeout"]
            )
            return sent, v, t

        contests.verify_input = patched_verify_input

    if seed_proofs:
        main_resolved = main.resolve()

        def patched_manifest(root, *args, **kwargs):
            cur = _ORIG_MANIFEST(root, *args, **kwargs)
            if Path(root).resolve() != main_resolved:
                return cur
            out = dict(cur)
            for s, meta in cur.items():
                key = sha(encoded(vars(s)))
                if key in seed_proofs:
                    z = seed_proofs[key]
                    dest = Path(z["dest"])
                    declared(dest, z["files"])
                    out[s] = dict(meta, files=z["files"])
            return out

        def patched_inputs(root, s, kind, backend):
            if Path(root).resolve() == main_resolved and kind == "answer":
                key = sha(encoded(vars(s)))
                if key in seed_proofs:
                    require(backend == "dind")
                    return Path(seed_proofs[key]["dest"])
            return _ORIG_ARCHIVE_INPUTS(root, s, kind, backend)

        ledger.manifest = patched_manifest
        archive.inputs = patched_inputs
        controller.input_folder = patched_inputs
        grade.input_folder = patched_inputs


def recover_main(main: Path):
    main = main.resolve()
    cfg = read(main / "config.json")
    analysis_host.configure(cfg)
    clear = abra.preflight(cfg)
    schedule = read(main / "schedule.json")
    campaign.verify_batch(main, cfg, schedule)

    st = read(main / "status.json")
    rids = []
    for rid in st.get("reserved_runs", []):
        rdir = main / "runs" / rid
        if not rdir.exists() or (rdir / "observed.json").exists():
            continue
        subs = sorted(rdir.glob("submit-*.json"))
        if subs and not any(read(s).get("accepted") for s in subs):
            rids.append(rid)
    if not rids:
        print(abra.now(), main.name, "no unaccepted runs to recover", flush=True)
        return

    print(abra.now(), main.name, f"pausing controller to recover {len(rids)} 413 runs", flush=True)
    marker = main / "pause-controller"
    write(marker, encoded({"at": abra.now(), "reason": "transport_413_recovery"}), replace=True)
    while is_locked(main / "lock"):
        time.sleep(1)

    try:
        with ledger.locked(main):
            rows = _ORIG_MANIFEST(main, ROLLOUT_BASE)
            for rid in rids:
                folder = main / "runs" / rid
                out = main / "checks" / "transport" / rid
                orig_dir = out / "original"
                if (folder / "observed.json").exists():
                    continue
                if any(read(f).get("accepted") for f in folder.glob("submit-*.json")):
                    continue

                rec = (
                    read(orig_dir / "receipt.json")
                    if orig_dir.exists()
                    else abra.reconcile_absent(main, cfg, rid)
                )
                samples = [ledger.Sample(**rec["inputs"][cid]["sample"]) for cid in rec["ids"]]
                cases_meta = []

                if rec["kind"] == "verify":
                    for cid, s in zip(rec["ids"], samples, strict=True):
                        require(s.dataset == "contests")
                        before = rec["inputs"][cid]["files"]
                        inputs_dir = _ORIG_ARCHIVE_INPUTS(main, s, "verify", "dind")
                        keep = inputs_dir.with_name("inputs-" + rid)
                        raw = declared(keep if keep.exists() else inputs_dir, before)
                        if len(raw["input.gz"]) <= SPLIT_THRESHOLD:
                            continue
                        answer = read(main / s.path / "answer.json")["artifacts"]
                        a, files = grade.original(main, s, answer, "answer")
                        ref = (archive.material(main, s) / "reference.json").read_bytes()
                        require(sha(ref) == rows[s]["reference"])
                        data, spec, t = _ORIG_CONTESTS_VERIFY(
                            grade.SOURCES, s.case, json.loads(ref), a, files
                        )
                        full = json.loads(raw["task_spec.json"])
                        require(
                            full["verification"] == spec
                            and full["timeout_sec"] == t
                            and full["mode"] == "verify"
                            and not full["allow_internet"]
                        )
                        require(all(raw[k] == v for k, v in data.items()))
                        sent, v, _ = split_contests(data, spec, t)
                        after = dict(
                            sent,
                            **{
                                "instruction.md": raw["instruction.md"],
                                "task_spec.json": encoded(dict(full, verification=v)),
                            },
                        )
                        hashes = {k: sha(z) for k, z in after.items()}
                        ready = main / s.path / "verify-ready.json"
                        c_out = out / cid
                        if not (c_out / "verify-ready.json").exists():
                            require(read(ready) == before)
                            c_out.mkdir(mode=0o700, parents=True, exist_ok=True)
                            ready.rename(c_out / "verify-ready.json")
                        if not keep.exists():
                            inputs_dir.rename(keep)
                        for k, z in after.items():
                            write(inputs_dir / k, z)
                        declared(inputs_dir, hashes)
                        freeze(ready, hashes)
                        cases_meta.append(
                            dict(
                                kind="contests_verify",
                                cid=cid,
                                sample_sha256=sha(encoded(vars(s))),
                                input_bytes=len(data["input.gz"]),
                                parts=len(sent) - 2,
                                before=before,
                                files=hashes,
                                timeout=t,
                            )
                        )
                    require(cases_meta)
                    meta, payload = controller.request(
                        main, rows, samples, "verify", cfg, schedule, clear
                    )

                elif rec["kind"] == "answer":
                    bound = dict(rows)
                    dest_map = {}
                    for cid, s in zip(rec["ids"], samples, strict=True):
                        require(s.dataset == "openthoughts")
                        inp = _ORIG_ARCHIVE_INPUTS(main, s, "answer", "dind")
                        if (inp / "seeds.json").stat().st_size <= SPLIT_THRESHOLD:
                            continue
                        data = declared(inp, rows[s]["files"])
                        sent = split_seeds(data)
                        hashes = {k: sha(v) for k, v in sent.items()}
                        dest = archive.material(main, s) / ("transport-" + rid)
                        for name, v in sent.items():
                            write(dest / name, v)
                        declared(dest, hashes)
                        bound[s] = dict(rows[s], files=hashes)
                        dest_map[s] = dest
                        cases_meta.append(
                            dict(
                                kind="openthoughts_seed",
                                cid=cid,
                                sample_sha256=sha(encoded(vars(s))),
                                input_bytes=len(data["seeds.json"]),
                                parts=len(sent) - len(data) + 1,
                                before=rows[s]["files"],
                                files=hashes,
                                dest=str(dest),
                            )
                        )
                    require(cases_meta)

                    def _bind_once(root, s, kind, backend):
                        if s in dest_map and kind == "answer":
                            return dest_map[s]
                        return _ORIG_ARCHIVE_INPUTS(root, s, kind, backend)

                    archive.inputs = controller.input_folder = grade.input_folder = _bind_once
                    try:
                        meta, payload = controller.request(
                            main, bound, samples, "answer", cfg, schedule, clear
                        )
                    finally:
                        archive.inputs = controller.input_folder = grade.input_folder = _ORIG_ARCHIVE_INPUTS
                else:
                    raise ValueError(f"unsupported kind {rec['kind']}")

                stamp = dict(
                    run=rid,
                    kind=rec["kind"],
                    original_receipt=sha(encoded(rec)),
                    after_payload=sha(payload),
                    cases=cases_meta,
                    adapter=sha(Path(__file__).read_bytes()),
                )
                freeze(out / "transport.json", stamp)
                revised = dict(
                    rec,
                    inputs=meta,
                    payload_sha256=sha(payload),
                    transport=sha(encoded(stamp)),
                )
                if not orig_dir.exists():
                    require(abra.reconcile_absent(main, cfg, rid) == rec)
                    orig_dir.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    folder.rename(orig_dir)
                freeze(folder / "receipt.json", revised)
                if not any(read(f).get("accepted") for f in folder.glob("submit-*.json")):
                    require(abra.reconcile_absent(main, cfg, rid) == revised)
                    ok = abra.send(main, revised, payload, grade.quota(cfg))
                    require(ok)
                print(
                    abra.now(),
                    main.name,
                    "RESUBMITTED",
                    rid,
                    rec["kind"],
                    [(c["input_bytes"], c["parts"]) for c in cases_meta],
                    flush=True,
                )
    finally:
        if marker.exists():
            marker.unlink()
        print(abra.now(), main.name, "unpaused controller", flush=True)


def run_with_hooks(main: Path):
    main = main.resolve()
    install_hooks(main)
    controller.run(main)


def main_cli():
    cmd = sys.argv[1]
    if cmd == "recover":
        batch = sys.argv[2]
        round_num = int(sys.argv[3])
        rdir = HERE / batch / f"{batch}-r{round_num:02d}"
        recover_main(rdir / f"{rdir.name}-main")
    elif cmd == "run":
        run_with_hooks(Path(sys.argv[2]))
    else:
        raise SystemExit(f"unknown cmd: {cmd}")


if __name__ == "__main__":
    os.umask(0o077)
    main_cli()
