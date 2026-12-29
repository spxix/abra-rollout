"""Prepare selected private material independently of the public experiment ledger."""

import os, sys, subprocess, json
from pathlib import Path
from configs.workspace import store
from benchmarks import adapter
from core.files import encoded, read, sha, write
from core.ledger import Sample

BASE = Path(__file__).resolve().parents[1]
PRIVATE = store(".data") / "processed/general-rollout"
SOURCES = BASE.parent / ".data/raw/general-rollout"
ENVS = BASE.parent / ".local/general-rollout"


def dependencies(order, backends=None):
    yield BASE / "rollout"
    yield from (BASE / "core").glob("*.py")
    yield BASE / "configs/service.py"
    yield BASE / "configs/workspace.py"
    yield BASE / "configs/pools.json"
    yield from (BASE / "training").glob("*.py")
    yield BASE / "training/tokenizer.json"
    for name in ("__init__", "ingest", "measure"):
        yield BASE / "training/occ" / (name + ".py")
    yield from (BASE / "backends").glob("*.py")
    if "fc" in (backends or {}).values():
        yield from (BASE / "backends/fc").glob("*.py")
        yield BASE / "configs/cloud.txt"
    yield BASE / "configs/models.json"
    b = BASE / "benchmarks"
    yield b / "__init__.py"
    yield b / "material.py"
    for name in order:
        mod, _, _ = adapter(name)
        yield Path(mod.__file__)
        yield from (b / name).glob("*.json")
        yield from (b / name).glob("*.txt")
        for dep in getattr(mod, "dependencies", ()):
            yield b / dep


def validate_material(files, spec, backend):
    hidden = spec.get("post_verify", {}).get("files", {})
    mounts = spec.get("guest", {}).get("mounts", {})
    if len(files) > 10 or hidden.keys() & mounts.keys():
        raise ValueError("input isolation")
    if "reference.json" in files and not (
        "reference.json" in hidden and backend == "dind"
    ):
        raise ValueError("exposed reference")
    for key, desc in hidden.items():
        if sha(files[key]) != desc["sha256"]:
            raise ValueError("hidden verification digest")
    for image in spec.get("images", []):
        if sha(files[image["filename"]]) != image["sha256"]:
            raise ValueError("image digest")
    if (
        "system_prompt_sha256" in spec
        and sha(files["system_prompt.md"]) != spec["system_prompt_sha256"]
    ):
        raise ValueError("system prompt digest")
    if sha(files["instruction.md"]) != spec["prompt_sha256"]:
        raise ValueError("prompt digest")
    if "followups" in spec:
        turns = spec["followups"]
        raw = files["followups.json"]
        if (
            backend != "local"
            or sha(raw) != turns["sha256"]
            or not turns["turns"]
            or [sha(x.encode()) for x in json.loads(raw)] != turns["turns"]
        ):
            raise ValueError("dialogue drift")
    if backend == "local" and (
        spec.get("tools") or spec.get("guest") or spec.get("enable_subagent")
    ):
        raise ValueError("local tool isolation")
    if backend == "dind" and (
        type(spec.get("allow_internet")) is not bool or "@sha256:" not in spec["image"]
    ):
        raise ValueError("guest binding")


def share_material(dest, name, cid, meta):
    """Publish immutable inputs once. Never link mutable attempt or judge files."""
    import tempfile

    Sample(name, cid, 1)
    key = sha(encoded([name, cid, meta["files"], meta["reference"]]))
    shared = PRIVATE / "materials" / key
    hashes = {"inputs/" + k: v for k, v in meta["files"].items()}
    hashes["reference.json"] = meta["reference"]

    def check(path, digest):
        if (
            not path.is_file()
            or path.resolve() != path
            or path.stat().st_mode & 0o777 != 0o600
            or path.parent.stat().st_mode & 0o777 != 0o700
            or sha(path.read_bytes()) != digest
        ):
            raise ValueError("unsafe or changed material")

    if not dest.is_relative_to(PRIVATE) or any(
        Path(k).name != k or not k for k in meta["files"]
    ):
        raise ValueError("invalid material path")
    for k, h in hashes.items():
        check(dest / k, h)
        if (shared / k).exists():
            check(shared / k, h)
    for k, h in hashes.items():
        path, source = dest / k, shared / k
        source.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if (
            source.parent.resolve() != source.parent
            or source.parent.stat().st_mode & 0o077
        ):
            raise ValueError("unsafe material store")
        try:
            os.link(path, source)
        except FileExistsError:
            check(source, h)
            if not path.samefile(source):
                with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                    link = Path(folder) / "shared"
                    os.link(source, link)
                    check(link, h)
                    check(path, h)
                    os.replace(link, path)
        check(path, h)
        if not path.samefile(source):
            raise ValueError("material link")


def prepare_one(
    name,
    folder,
    ids,
    backend,
    limits=None,
    registry=None,
    solve_timeout_sec=None,
    binding=None,
    share=False,
):
    if registry is None:
        registry = "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com"
    if solve_timeout_sec is not None and (
        type(solve_timeout_sec) is not int or solve_timeout_sec <= 0
    ):
        raise ValueError("invalid solve timeout")
    if limits is None:
        limits = dict(cpu=2, memory_mib=8192)
    if set(limits) != {"cpu", "memory_mib"} or not all(
        type(v) is int and v > 0 for v in limits.values()
    ):
        raise ValueError("invalid guest limits")
    mod, lock, default = adapter(name, binding)
    if backend not in (("local",) if default == "local" else ("dind", "fc")):
        raise ValueError("incompatible backend")
    cases = {}
    wanted = None if ids is None else set(ids)
    for cid, (files, spec, ref) in mod.prepare(SOURCES, lock, wanted):
        Sample(name, cid, 1)
        if cid in cases:
            raise ValueError("duplicate source case")
        if default != "local":
            image = mod.image(lock, cid) if hasattr(mod, "image") else lock["image"]
            spec = (
                dict(
                    mode="solve",
                    execution_env=backend,
                    instance_id=cid,
                    cwd="/app",
                    enable_subagent=False,
                    prompt_sha256=sha(files["instruction.md"]),
                    tools=["read", "bash", "edit", "write"],
                )
                | spec
            )
            if backend == "dind":
                spec.setdefault("allow_internet", getattr(mod, "allow_internet", True))
                spec.update(
                    image=registry + "/" + image["repo"] + "@" + image["digest"],
                    limits=limits,
                )
        original = spec.get("timeout_sec", 10800)
        if solve_timeout_sec is not None:
            spec["timeout_sec"] = solve_timeout_sec
        if backend == "dind":
            from core.transport import pack_guest_mounts, pack_verification_files

            files, spec = pack_guest_mounts(files, spec)
            if spec.get("post_verify"):
                pv = spec["post_verify"]
                pv_data = {k: files[k] for k in pv.get("files", {}) if k in files}
                packed_pv_data, packed_pv = pack_verification_files(pv_data, pv)
                if packed_pv is not pv:
                    for k in pv_data:
                        files.pop(k)
                    files.update(packed_pv_data)
                    spec = dict(spec, post_verify=packed_pv)
        files["task_spec.json"] = encoded(spec)
        validate_material(files, spec, backend)
        dest = folder / name / cid if folder is not None else None
        for k, data in files.items():
            if dest is None:
                break
            path = dest / "inputs" / k
            if path.parent != dest / "inputs" or path.resolve() != path:
                raise ValueError("invalid input path")
            write(path, data)
        if dest is not None:
            write(dest / "reference.json", ref)
        cases[cid] = dict(
            backend=backend,
            files={k: sha(v) for k, v in files.items()},
            reference=sha(ref),
        )
        if share:
            share_material(dest, name, cid, cases[cid])
        if default != "local":
            cases[cid]["image"] = image
        if solve_timeout_sec is not None and original < solve_timeout_sec:
            cases[cid]["previous_timeout_sec"] = original
    return cases


def prepare(root):
    from backends import abra

    config = read(root / "config.json")
    abra.resource_options(config)
    schedule = read(root / "schedule.json")
    order = schedule["order"]
    overrides = config.get("backends", {})
    if overrides.keys() - set(order):
        raise ValueError("unused backend")
    result = {}
    from core.files import freeze

    freeze(
        PRIVATE / "experiments" / root.name / "owner.json",
        dict(experiment=str(root.resolve())),
    )
    for name in order:
        mod, _, default = adapter(name)
        args = [
            name,
            str(PRIVATE / "experiments" / root.name),
            schedule.get("ids", {}).get(name),
            overrides.get(name, default),
            config.get("limits_by_dataset", {}).get(name, config.get("limits")),
            config.get("cloud", {}).get("registry"),
            config.get("solve_timeout_sec"),
            schedule.get("bindings", {}).get(name),
            config.get("share_material", False),
        ]
        if getattr(mod, "interpreter", None):
            proc = subprocess.run(
                [ENVS / mod.interpreter, "-B", "-m", "core.prepare"],
                cwd=BASE,
                input=encoded(args),
                capture_output=True,
            )
            if proc.returncode:
                raise ValueError("isolated preparation failed")
            result[name] = json.loads(proc.stdout)
        else:
            result[name] = prepare_one(name, Path(args[1]), *args[2:])
    return result


if __name__ == "__main__":
    import contextlib, io

    os.umask(0o077)
    name, path, ids, backend, *limits = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        rows = prepare_one(name, Path(path), ids, backend, *limits)
    print(json.dumps(rows))
