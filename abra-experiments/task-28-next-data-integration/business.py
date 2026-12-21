"""AppWorld single-task initial states, injected evaluation archive and oracle comparison."""

import io, os, zipfile, json, sys, collections, base64
from apps import assemble
from structure import distribution
from admit import (
    guard,
    DATA,
    HERE,
    read,
    digest,
    freeze,
    write,
    sha,
    encoded,
    archive,
    require,
    build,
    filter_rows,
    pack,
)
from filters import reject, sensitive
from probe import verify

DIR = DATA / "apps"


def zip_bytes(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, raw in sorted(files.items()):
            require(not name.startswith("/") and ".." not in name.split("/"))
            z.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def setup():
    DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    engine = assemble()["env.zip"]
    require(sha(engine) == read(HERE / "sources/appworld/compatible.json")["sha256"])
    with zipfile.ZipFile(io.BytesIO(engine)) as z:
        engine_files = {
            n: z.read(n)
            for n in z.namelist()
            if not n.endswith("tests.bundle") and "/tests/" not in n
        }
    with archive("appworld") as t:
        engine_files["appworld/pyproject.toml"] = t.extractfile(
            next(x for x in t if x.name.split("/", 1)[-1] == "pyproject.toml")
        ).read()
    write(DIR / "engine.zip", zip_bytes(engine_files))
    del engine_files
    reader, args = distribution()
    from pathlib import Path

    stream = io.BytesIO(reader["decrypt_bytes"](Path(args[0]).read_bytes(), *args[1:]))
    candidates = []
    c = collections.Counter()
    families = set()
    with zipfile.ZipFile(stream) as z:
        common = {
            k: z.read(k)
            for k in z.namelist()
            if k.startswith(("data/base_dbs/", "data/api_docs/"))
            or k == "data/version.txt"
        }
        require(not any("ground_truth" in k or "/tasks/" in k for k in common))
        write(DIR / "base.zip", zip_bytes(common))
        for name in z.read("data/datasets/train.txt").decode().splitlines():
            c["total"] += 1
            family = name.split("_")[0]
            prefix = "data/tasks/" + name + "/"
            spec = json.loads(z.read(prefix + "specs.json"))
            question = spec["instruction"]
            seed = {
                n: z.read(n)
                for n in z.namelist()
                if n.startswith(prefix + "dbs/") or n == prefix + "specs.json"
            }
            hidden = {
                n: z.read(n)
                for n in z.namelist()
                if n.startswith(prefix + "ground_truth/")
            }
            require(len(seed) > 1 and hidden)
            if family in families or reject(question) or guard.CODE.search(question):
                continue
            text = [
                v.decode()
                for k, v in (seed | hidden).items()
                if not k.endswith("api_calls.json")
            ]
            if sensitive(question) or guard.CODE.search("\n".join(text)):
                continue
            families.add(family)
            c["eligible_families"] += 1
            if len(candidates) >= 7:
                continue
            base = zip_bytes(seed)
            tests = zip_bytes(hidden)
            prompt = (
                question
                + "\n\nSupervisor profile (simulated): "
                + json.dumps(spec["supervisor"], ensure_ascii=False)
            )
            candidates.append(
                dict(
                    origin=name,
                    family=family,
                    prompt=prompt,
                    seed=base64.b64encode(base).decode(),
                    gold=base64.b64encode(tests).decode(),
                    stratum="application",
                    extra=text,
                )
            )
    freeze(DIR / "panel.json", candidates)
    freeze(
        HERE / "checks/appworld.scope.json",
        dict(
            counts=c,
            panel=len(candidates),
            panel_sha256=digest(DIR / "panel.json"),
            assets={k: digest(DIR / k) for k in ("engine.zip", "base.zip")},
        ),
    )
    print(c, len(candidates), flush=True)


RUNNER = b"""import bridge,json,os,sys,io,base64,inspect,traceback,subprocess,pathlib
from pathlib import Path
src=Path("/tests")
if len(sys.argv)==1:
    out=Path("/logs/verifier/result.json")
    out.parent.mkdir(exist_ok=True,parents=True)
    rows=[]
    for i,item in enumerate(json.loads((src/"cases.json").read_bytes())):
        proc=subprocess.run([sys.executable,__file__,str(i)],input=json.dumps(item).encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180)
        target=Path("/tmp/control-"+str(i)+".json")
        rows.append(json.loads(target.read_bytes()) if target.exists() else dict(error="process",code=proc.returncode))
    out.write_text(json.dumps(rows))
else:
    i=sys.argv[1]
    ret={}
    try:
        bridge.root=Path("/tmp/world-"+i)
        item=json.load(sys.stdin)
        engine=bridge.runtime(src)
        with bridge.open_task(engine,io.BytesIO(base64.b64decode(item["seed"])),"noop") as world:
            ret["interactive"]=world.execute("print(2+3)").strip()=="5"
            ret["isolated"]=world.task.ground_truth is None
            bridge.attach(world,io.BytesIO(base64.b64decode(item["gold"])))
            ret["nop"]=bridge.assess(world)
            name=world.task_id
        with engine(task_id=name,experiment_name="positive",ground_truth_mode="full") as world:
            fn=world.task.ground_truth.compiled_solution_module().solution
            kwargs={"apis":world.apis,"requester":world.requester,"supervisor":world.task.supervisor,"main_user":world.task.supervisor}
            params={k for k,v in inspect.signature(fn).parameters.items() if v.default is inspect.Parameter.empty}
            fn(**{k:kwargs[k] for k in params})
            ret["gold"]=bridge.assess(world)
    except Exception as exc:
        ret.update(error=type(exc).__name__,lines=[(Path(f.filename).name,f.lineno)for f in traceback.extract_tb(exc.__traceback__)][-4:])
    Path("/tmp/control-"+i+".json").write_text(json.dumps(ret))
"""


def loader(source="publisher"):
    result = read(HERE / f"checks/appworld.{source}.json")
    for row, ok, case in zip(
        read(DIR / "panel.json"), result["valid"], result["controls"], strict=True
    ):
        if not ok:
            yield "oracle_or_reset"
            continue
        extra = row.pop("extra")
        row["reference"] = dict(tests=case["gold"]["tests"])
        yield row, extra


def calibration(key):
    panel = read(DIR / "panel.json")
    module = HERE.parents[1] / "general-rollout/benchmarks/appworld/bridge.py"
    if not module.exists():
        module = DATA / "staging/appworld/bridge.py"
    data = {k: (DIR / k).read_bytes() for k in ("engine.zip", "base.zip")}
    runner = RUNNER
    if key == "persist":
        # The evaluator reads the on-disk checkpoint. Match the save performed by each tool call.
        runner = RUNNER.replace(
            b'ret["gold"]=bridge.assess(world)',
            b'world.execute("pass")\n            ret["gold"]=bridge.assess(world)',
        )
    data.update(
        {
            "runner.py": runner,
            "bridge.py": module.read_bytes(),
            "cases.json": encoded([{k: x[k] for k in ("seed", "gold")} for x in panel]),
        }
    )
    result = verify("business-" + key, data, timeout=1600)
    flags = [
        bool(
            not x.get("error")
            and x["interactive"]
            and x["isolated"]
            and not x["nop"]["success"]
            and x["gold"]["success"]
            and x["gold"]["tests"] == x["nop"]["tests"]
            and x["gold"]["tests"] >= 2
        )
        for x in result
    ]
    proof = dict(
        valid=flags,
        controls=result,
        bridge=digest(module),
        files={k: sha(b) for k, b in data.items()},
    )
    freeze(HERE / ("checks/appworld." + key + ".json"), proof)
    print(
        len(flags),
        sum(flags),
        collections.Counter(x.get("error") for x in result),
        flush=True,
    )
    if key == "persist":
        return
    if any(flags):
        freeze(HERE / "checks/appworld.publisher.json", proof)
        build("appworld", loader, "appworld")
        freeze(
            HERE / "checks/appworld.controls.json",
            dict(
                sha256=read(HERE / "checks/appworld.json")["sha256"],
                publisher=digest(HERE / "checks/appworld.publisher.json"),
            ),
        )


def recover():
    # Keep all previously published bytes and offsets so old campaigns can replay.
    guard.init()
    prior = HERE / "checks/appworld.json"
    tested = HERE / "checks/appworld.persist.json"
    meta = read(prior)
    old = read(HERE / "checks/appworld.publisher.json")
    new = read(tested)
    require(new["bridge"] == old["bridge"] and all(new["valid"]))
    for k, v in new["files"].items():
        if k != "runner.py":
            require(old["files"][k] == v)
    original = DATA / "prepared/appworld/rows.bin"
    require(digest(original) == meta["sha256"])
    prefix = [json.loads(line) for line in original.read_bytes().splitlines()]

    def ordered():
        rows, checks = filter_rows("appworld", loader("persist"))
        for row in prefix:
            rows.remove(row)
        return prefix + rows, checks

    rows, checks = ordered()
    data, index = pack(rows)
    again, proof = ordered()
    require(
        proof == checks and pack(again) == (data, index) and len(rows) > len(prefix)
    )
    require(
        data.startswith(original.read_bytes())
        and index.startswith(original.with_name("index.idx").read_bytes())
    )
    out = HERE / "checks/expanded"
    store = DATA / "prepared/expanded/appworld"
    write(store / "rows.bin", data)
    write(store / "index.idx", index)
    meta.update(checks)
    meta.update(
        prefix=digest(prior),
        bytes=len(data),
        sha256=sha(data),
        index_sha256=sha(index),
        strata=dict(application=len(rows)),
    )
    freeze(out / "appworld.json", meta)
    freeze(
        out / "appworld.controls.json",
        dict(
            sha256=sha(data),
            publisher=digest(tested),
            previous=len(prefix),
            recovered=len(rows) - len(prefix),
        ),
    )
    print(len(prefix), len(rows), checks)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "recover":
        recover()
    elif sys.argv[1] == "prepare":
        setup()
    else:
        calibration(sys.argv[1])
