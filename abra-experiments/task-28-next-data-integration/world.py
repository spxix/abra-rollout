"""Freeze one reproducible train variation per allowed task type. Gold stays in the control."""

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
    build,
)
from probe import verify

RUNNER = b"""import json,pathlib,traceback
import bridge
source=pathlib.Path("/tests")
out=pathlib.Path("/logs/verifier/result.json")
out.parent.mkdir(parents=True,exist_ok=True)
ret=dict(candidates=[],errors=[],total=0,train=0)
try:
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
            var=options[0]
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
    env.close()
except Exception as exc:
    ret["errors"].append(type(exc).__name__)
out.write_text(json.dumps(ret))
"""


def controls():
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
    ret = verify("world-controls", data)
    freeze(DATA / "world.json", ret)
    summary = dict(
        bridge=digest(module),
        packages=packages,
        **{k: v for k, v in ret.items() if k != "candidates"},
        accepted=len(ret["candidates"]),
        raw=digest(DATA / "world.json"),
    )
    print(summary["accepted"], summary["errors"], flush=True)
    freeze(HERE / "checks/scienceworld.publisher.json", summary)


def loader():
    path = DATA / "world.json"
    require(digest(path) == read(HERE / "checks/scienceworld.publisher.json")["raw"])
    for r in read(path)["candidates"]:
        key = r["name"]
        prompt = r["description"] + "\n" + r["obs"]
        initial = r["nop"]["initial"]
        require(sha(prompt.encode()) == initial)
        yield (
            dict(
                origin=[key, r["variant"]],
                family=key,
                stratum=r["topic"],
                prompt=prompt,
                case=dict(name=key, variant=r["variant"], initial=initial),
                reference=dict(initial=initial, start=r["nop"]["score"]),
            ),
            [json.dumps(r["gold"])],
        )


def check():
    from benchmarks.scienceworld import grade

    samples = read(DATA / "world.json")["candidates"]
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
        HERE / "checks/scienceworld.controls.json",
        dict(
            sha256=read(HERE / "checks/scienceworld.json")["sha256"],
            double_replay=len(samples),
            cross_task_blocked=len(samples),
            controls=results,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "prepare":
        controls()
        build("scienceworld", loader, "scienceworld")
    else:
        check()
