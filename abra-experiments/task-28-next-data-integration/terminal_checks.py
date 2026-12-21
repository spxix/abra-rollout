"""Known prior positive replays and clean empty-workspace controls, with no answer reuse."""

import os, sys, re, json, gzip, base64
from concurrent.futures import ThreadPoolExecutor
from terminals import files, tasks, sha, DATA, HERE, require, read, encoded, freeze
from probe import verify
from benchmarks import deepcoder
from backends.fc import api
from filters import sensitive


def examples(name):
    if name == "lego":
        wanted = {"0cd9dfc0f985", "16d521d756f4", "15aab0164bfd"}
        path = next(p for p in files(name) if p.name.endswith(".tar.gz"))
        for key, d in tasks(path):
            digest = sha(key.encode())[:12]
            if digest in wanted:
                yield digest, d, d["solution/solve.sh"].decode()
    else:
        import pyarrow.parquet as pq

        for p in files("nemo_control"):
            if p.parent.name != "debugging":
                continue
            row = next(
                r
                for r in pq.read_table(p, columns=["task", "conversations"]).to_pylist()
                if sha(r["task"].encode())[:12] == "07b4a57c2339"
            )
            path = next(x for x in files(name) if x.name == "debugging.tar.gz")
            d = next(d for k, d in tasks(path) if k.split("/")[-1] == row["task"])
            commands = []
            for m in row["conversations"]:
                if m["role"] == "assistant":
                    part = json.loads(m["content"].split("</think>")[-1].strip())
                    commands.extend(x["keystrokes"] for x in part["commands"])
            require(
                all(
                    k.endswith("\n")
                    and not re.search(
                        r"https?://|\bcurl |\bwget |\bpip |\bC-[a-z]\b", k
                    )
                    for k in commands
                )
            )
            yield "07b4a57c2339", d, "".join(commands)


def control(args):
    name, digest, d, command, positive, lane = args
    require(not sensitive(command))
    folder = HERE / "runtime/terminal"
    if not folder.exists():
        folder = HERE.parents[1] / "general-rollout/benchmarks/_terminal"
    raw = {k: (folder / k).read_bytes() for k in ("runner.py", "bridge.py")}
    hashes = {k: sha(v) for k, v in raw.items()}

    def bundle(prefix):
        return {
            k[len(prefix) :]: base64.b64encode(v).decode()
            for k, v in d.items()
            if k.startswith(prefix) and k != "tests/test.sh"
        }

    lego = name == "lego"
    cwd = "/app"
    case = dict(
        initial=dict(
            base="/app/task_file" if lego else "/app",
            seeds=bundle("environment/task_file/" if lego else "environment/files/"),
            mkdir_output=bool(
                re.search(r"mkdir[^\n]*/output\b", d["environment/Dockerfile"].decode())
            ),
            cwd=cwd,
        ),
        tests=bundle("tests/"),
        control=command if positive else "true",
        cwd=cwd,
        timeout=600,
    )
    if lego:
        sys.path.insert(0, str(folder))
        from prelude import prepare

        setup = prepare(d["tests/test.sh"].decode())
        if setup:
            case["prelude"] = setup
    raw["bundle.gz"] = gzip.compress(encoded(case), mtime=0)
    im = read(HERE / "checks/images/ubuntu.bound.json")["image"]
    env = deepcoder.verification_env(None, "control", {})
    env.update(image=api.REGISTRY + "/" + im["repo"] + "@" + im["digest"], cwd="/app")
    tag = "terminal-" + sha(encoded({k: sha(v) for k, v in raw.items()}))[:12]
    result = verify(tag, raw, env=env, lane=lane, timeout=1200)
    print(name, digest, positive, result, flush=True)
    record = dict(
        probe=tag,
        image=im,
        files=hashes,
        sample=digest,
        positive=positive,
        observed=result,
    )
    freeze(HERE / f"verification/t28-{tag}/diagnostic.json", record)
    return record


def main():
    os.umask(0o077)
    jobs = []
    for name in sys.argv[1:]:
        for key, d, cmd in examples(name):
            for yes in [True, False]:
                jobs.append((name, key, d, cmd, yes, len(jobs) + 1))
    with ThreadPoolExecutor() as ex:
        results = list(ex.map(control, jobs))
    for name in sys.argv[1:]:
        items = [r for args, r in zip(jobs, results) if args[0] == name]
        require(
            items
            and all(
                r["observed"].get("score") == int(r["positive"])
                and not r["observed"]["deps"]
                for r in items
            )
        )
        freeze(
            HERE / f"checks/full/{name}.controls.json",
            dict(
                samples=items,
                image=items[0]["image"],
                files=items[0]["files"],
                sha256=read(HERE / f"checks/{name}.json")["sha256"],
            ),
        )


if __name__ == "__main__":
    main()


def publish_setup():
    """Retain every approved row and the frozen pilots while extending the verifier bootstrap."""
    from publish import BASE, digest, write, assets, adapter, pool, prepare
    from readback import one
    from core import campaign

    base = HERE / "checks"
    checks = base / "full"
    cat = read(assets.CATALOG)
    for name in ("lego", "nemotron"):
        require((HERE / f"pilots/t28-{name}/resources.json").is_file())
        require(not campaign.reserved_ids([name])[name])
        old = read(base / f"{name}.audit.json")
        controls = checks / f"{name}.controls.json"
        proof = read(controls)
        view = cat["pools"][name]
        require(
            proof["sha256"] == view["sha256"] and old["build"] == cat["sources"][name]
        )
        require(
            all(
                r["files"] == proof["files"] and r["image"] == proof["image"]
                for r in proof["samples"]
            )
        )
        source = BASE / f"benchmarks/{name}/source.json"
        lock = read(source)
        require(proof["image"] == lock["image"])
        if name == "lego":
            setup = read(base / "lego.setup.json")
            require(setup["wrappers"] == digest(DATA / "prepared/lego/wrappers.gz"))
            require(
                setup["adapter"] == digest(BASE / "benchmarks/_terminal/prelude.py")
            )
            require(read(base / "lego.setup-probe.json")["files"] == proof["files"])
            lock.update(bootstrap=setup["adapter"])
        for k, v in proof["files"].items():
            require(digest(BASE / "benchmarks/_terminal" / k) == v)
        freeze(checks / f"{name}.json", read(base / f"{name}.json"))
        audit = checks / f"{name}.audit.json"
        freeze(
            audit,
            dict(
                old,
                controls=digest(controls),
                prior=digest(base / f"{name}.audit.json"),
            ),
        )
        require(
            lock["audit_sha256"] in (digest(base / f"{name}.audit.json"), digest(audit))
        )
        lock.update(verifier_files=proof["files"], audit_sha256=digest(audit))
        write(source, encoded(lock), replace=True)
        view.update(source_sha256=digest(source), audit_sha256=digest(audit))
    write(assets.CATALOG, encoded(cat), replace=True)
    for name in ("lego", "nemotron"):
        ref = assets.binding(name)
        _, _, backend = adapter(name, ref)
        prior = read(base / f"{name}.prepared.json")
        cid = next(
            r["id"]
            for r in map(json.loads, pool.records(name, ref["pool_index"]))
            if sha(r["id"].encode()) == prior["reserve"]
        )
        case = prepare.prepare_one(
            name, None, [cid], backend, solve_timeout_sec=10800, binding=ref
        )[cid]
        require(
            all(
                case["files"][k] == v
                for k, v in prior["case"]["files"].items()
                if k not in ("runner.py", "bundle.gz", "task_spec.json")
            )
        )
        freeze(checks / f"{name}.prepared.json", dict(prior, case=case))
        one(name)
