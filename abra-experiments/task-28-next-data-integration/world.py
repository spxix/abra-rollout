"""Replay every train variation of each allowed task type twice. Gold stays in the control."""

import os, sys, json
from admit import (
    DATA,
    HERE,
    RAW,
    SOURCE,
    read,
    require,
    digest,
    sha,
    freeze,
    encoded,
)
from probe import verify

RUNNER = b"""import json,pathlib,traceback
import bridge
source=pathlib.Path("/tests")
out=pathlib.Path("/logs/verifier/result.json")
out.parent.mkdir(parents=True,exist_ok=True)
ret=dict(candidates=[],errors=[],attempted=0,total=0,train=0)
try:
    part,parts=json.loads((source/"split.json").read_bytes())
    env=bridge.start(source)
    from scienceworld.constants import TASKS
    for item in TASKS:
        topic=item["topic"]
        if topic not in {"Matter","Measurement","Electricity"}:continue
        ret["total"]+=1
        name=item["task_name"]
        try:
            env.load(name,0)
            options=env.get_variations_train()
            ret["train"]+=len(options)
            for j,var in enumerate(options):
                if j%parts!=part:continue
                ret["attempted"]+=1
                try:
                    env.load(name,var,generateGoldPath=True)
                    env.reset()
                    actions=env.get_gold_action_sequence()
                    records=[]
                    for repeat in range(2):
                        state,desc,obs=bridge.reset(env,name,var)
                        empty=json.loads(json.dumps(state))
                        for i in range(0,len(actions),4):
                            bridge.step(env,state,actions[i:i+4])
                            if state["done"]:break
                        records.append(state)
                    if records[0]!=records[1] or not state["done"] or state["score"]!=100 or not state["steps"] or empty["score"]>=100:
                        ret["errors"].append("replay")
                        continue
                    ret["candidates"].append(dict(name=name,variant=var,topic=topic,description=desc,obs=obs,gold=state,nop=empty))
                except Exception as exc:ret["errors"].append(type(exc).__name__)
        except Exception as exc:ret["errors"].append(type(exc).__name__)
    env.close()
except Exception as exc:
    ret["errors"].append(type(exc).__name__)
out.write_text(json.dumps(ret))
"""


def controls(worker=0, ahead=None):
    paths = {
        k + ".zip": next((RAW / "scienceworld").glob(p + "*.whl"))
        for k, p in (
            ("science", "scienceworld"),
            ("runtime", "jdk4py"),
            ("bridge", "py4j"),
        )
    }
    require(
        digest(paths["science.zip"])
        == read(SOURCE / "scienceworld/pypi.json")["sha256"]
    )
    packages = {k: dict(file=v.name, sha256=digest(v)) for k, v in paths.items()}
    freeze(SOURCE / "scienceworld/runtime.json", packages)
    module = HERE.parents[1] / "general-rollout/benchmarks/scienceworld/bridge.py"
    if not module.exists():
        module = DATA / "staging/scienceworld/bridge.py"
    data = {k: v.read_bytes() for k, v in paths.items()} | {
        "runner.py": RUNNER,
        "bridge.py": module.read_bytes(),
    }
    parts = 8
    ret = dict(candidates=[], errors=[], attempted=0)
    for part in range(parts):
        path = DATA / "full" / ("scienceworld-" + str(part) + ".json")
        files = dict(data, **{"split.json": encoded([part, parts])})
        key = "science-all-" + str(part)
        if ahead is not None:
            if part == ahead:
                verify(key, files, timeout=5400, lane=7, submit_only=True)
                return
            continue
        if worker and part % 4 != worker:
            continue
        if not path.exists():
            result = verify(key, files, timeout=5400, lane=(2, 4, 10, 11)[worker])
            freeze(path, result)
        result = read(path)
        receipt = read(HERE / "verification" / ("t28-" + key) / "verified.json")
        require(all(receipt["inputs"][k] == sha(v) for k, v in files.items()))
        require(
            result["total"] == 11
            and result["train"] == 1464
            and len(result["candidates"]) + len(result["errors"]) == result["attempted"]
        )
        ret["attempted"] += result["attempted"]
        for k in ["candidates", "errors"]:
            ret[k].extend(result[k])
        print(
            "scienceworld",
            part,
            result["attempted"],
            len(result["candidates"]),
            flush=True,
        )
    if worker:
        return
    require(
        ret["attempted"] == 1464
        and len({(x["name"], x["variant"]) for x in ret["candidates"]})
        == len(ret["candidates"])
    )
    freeze(DATA / "full/world.json", ret)
    summary = dict(
        bridge=digest(module),
        packages=packages,
        **{k: v for k, v in ret.items() if k != "candidates"},
        accepted=len(ret["candidates"]),
        raw=digest(DATA / "full/world.json"),
    )
    print(summary["accepted"], len(summary["errors"]), flush=True)
    freeze(HERE / "checks/full/scienceworld.publisher.json", summary)


def loader():
    path = DATA / "full/world.json"
    require(
        digest(path) == read(HERE / "checks/full/scienceworld.publisher.json")["raw"]
    )
    yield from initial_rows(read(path)["candidates"])


def initial_rows(rows):
    for r in rows:
        key = r["name"]
        prompt = r["description"] + "\n" + r["obs"]
        initial = r["nop"]["initial"]
        require(sha(prompt.encode()) == initial)
        yield (
            dict(
                origin=[key, r["variant"]],
                family=key,
                prompt=prompt,
                stratum=r["topic"],
                case=dict(name=key, variant=r["variant"], initial=initial),
                reference=dict(initial=initial, start=r["nop"]["score"]),
            ),
            [json.dumps(r["gold"])] if "gold" in r else [],
        )


def check():
    from benchmarks.scienceworld import grade

    samples = read(DATA / "full/world.json")["candidates"]
    results = []
    for row in samples:
        ref = dict(initial=row["nop"]["initial"], start=row["nop"]["score"])
        for label in ("gold", "nop"):
            state = row[label]
            a = dict(calls=[dict(name="act")] * len(state["history"]))
            resp = grade(ref, a, {"actions.json": encoded(state)}, src=None, lock=None)
            require(resp["score"] == int(label == "gold"))
            results.append(resp)
        try:
            grade(
                dict(ref, initial="other"),
                a,
                {"actions.json": encoded(state)},
                src=None,
                lock=None,
            )
        except ValueError:
            pass
        else:
            raise AssertionError("cross task")
    freeze(
        HERE / "checks/full/scienceworld.replay.json",
        dict(
            sha256=read(HERE / "checks/full/scienceworld.screen.json")["sha256"],
            double_replay=len(samples),
            cross_task_blocked=len(samples),
            controls=results,
        ),
    )


def missing_initial_states(target):
    """Read train starts absent from the original snapshot. Never ask for or play a gold path."""
    from benchmarks.scienceworld import bridge, packages
    from full_pool import screened, CHECK
    from publish import private
    from pathlib import Path
    import io, tempfile, zipfile, contextlib

    private(target)
    if target.exists():
        return read(target)
    existing = {
        (r["case"]["name"], r["case"]["variant"]) for r in screened("scienceworld")
    }
    blobs = packages(read(CHECK / "scienceworld.publisher.json")["packages"])
    out = []
    runtime = HERE.parents[1] / ".local/general-rollout"
    with (
        tempfile.TemporaryDirectory(dir=runtime) as d,
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        path = Path(d)
        for b in blobs.values():
            with zipfile.ZipFile(io.BytesIO(b)) as z:
                z.extractall(path)
        sys.path.insert(0, d)
        java = path / "jdk4py/java-runtime"
        for p in (java / "bin").iterdir():
            p.chmod(0o700)
        os.environ.update(
            JAVA_HOME=str(java),
            PATH=str(java / "bin") + ":" + os.environ["PATH"],
            JAVA_TOOL_OPTIONS="-Xmx512m -XX:ActiveProcessorCount=2",
        )
        import py4j.java_gateway

        jar = next(path.rglob("py4j*.jar"))
        py4j.java_gateway.find_jar_path = lambda: str(jar)
        from scienceworld import ScienceWorldEnv
        from scienceworld.constants import TASKS

        env = ScienceWorldEnv(envStepLimit=100)
        try:
            for task in TASKS:
                if task["topic"] not in {"Matter", "Measurement", "Electricity"}:
                    continue
                key = task["task_name"]
                env.load(key, 0, generateGoldPath=False)
                for v in env.get_variations_train():
                    if (key, v) in existing:
                        continue
                    state, desc, obs = bridge.reset(env, key, v)
                    out.append(
                        dict(
                            name=key,
                            variant=v,
                            topic=task["topic"],
                            description=desc,
                            obs=obs,
                            nop=state,
                        )
                    )
        finally:
            env.close()
    require(
        len(out) + len(existing)
        == read(CHECK / "scienceworld.publisher.json")["attempted"]
    )
    freeze(target, out)
    return out


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "shard":
        controls(int(sys.argv[2]))
    elif sys.argv[1] == "prepare":
        controls()
        from full_pool import screening

        screening("scienceworld")
    else:
        check()
