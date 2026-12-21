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
            HERE / f"checks/{name}.controls.json",
            dict(
                samples=items,
                image=items[0]["image"],
                files=items[0]["files"],
                sha256=read(HERE / f"checks/{name}.json")["sha256"],
            ),
        )


if __name__ == "__main__":
    main()
