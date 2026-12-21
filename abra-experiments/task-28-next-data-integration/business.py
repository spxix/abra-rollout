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
)
from filters import reject, sensitive
from probe import verify
import re

DIR = DATA / "apps"


def zip_bytes(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, raw in sorted(files.items()):
            require(not name.startswith("/") and ".." not in name.split("/"))
            z.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def financial_metadata(seed):
    # Disambiguate only bare currency terms in the publisher's simulated Venmo payments.
    accepted = []
    for k, v in seed.items():
        if not k.endswith("/dbs/venmo.jsonl"):
            continue
        text = v.decode()
        matched = [line for line in text.splitlines() if guard.CODE.search(line)]
        if matched and all(
            isinstance(json.loads(line), list)
            and all(
                m.group(0).casefold() == "crypto" for m in guard.CODE.finditer(line)
            )
            and re.search(r"(?i)transaction|payment|dollar|amount|currency", line)
            and re.search(
                r"(?i)buy|sell|bitcoin|invest|NFT|coin|ethereum|trading|purchase|trade|market|rent|profit|stock|loss|wallet|money",
                line,
            )
            for line in matched
        ):
            accepted.append(text)
    return accepted


def setup(supplement=False):
    label = "appworld.payments" if supplement else "appworld"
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
            if reject(question) or guard.CODE.search(question):
                continue
            text = [
                v.decode()
                for k, v in (seed | hidden).items()
                if not k.endswith("api_calls.json")
            ]
            if supplement:
                additions = financial_metadata(seed)
                if not additions:
                    continue
                for addition in additions:
                    text.remove(addition)
            if sensitive(question) or guard.CODE.search("\n".join(text)):
                continue
            families.add(family)
            c["eligible_families"] = len(families)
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
            if supplement:
                candidates[-1]["db_matches"] = additions
    freeze(DATA / "full" / (label + ".json"), candidates)
    freeze(
        HERE / "checks/full" / (label + ".scope.json"),
        dict(
            counts=c,
            panel=len(candidates),
            panel_sha256=digest(DATA / "full" / (label + ".json")),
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


def calibration(key):
    label = "appworld.payments" if key == "payments" else "appworld"
    path = DATA / "full" / (label + ".json")
    require(
        digest(path)
        == read(HERE / "checks/full" / (label + ".scope.json"))["panel_sha256"]
    )
    panel = read(path)
    module = HERE.parents[1] / "general-rollout/benchmarks/appworld/bridge.py"
    if not module.exists():
        module = DATA / "staging/appworld/bridge.py"
    data = {k: (DIR / k).read_bytes() for k in ("engine.zip", "base.zip")}
    runner = RUNNER
    if key in ("train", "payments"):
        # The evaluator reads the on-disk checkpoint. Match the save performed by each tool call.
        runner = RUNNER.replace(
            b'ret["gold"]=bridge.assess(world)',
            b'world.execute("pass")\n            ret["gold"]=bridge.assess(world)',
        )
    runner = runner.replace(
        b"        target=Path",
        b'        import shutil\n        shutil.rmtree("/tmp/world-"+str(i),ignore_errors=True)\n        target=Path',
    )
    data.update(
        {
            "runner.py": runner,
            "bridge.py": module.read_bytes(),
            "cases.json": encoded([{k: x[k] for k in ("seed", "gold")} for x in panel]),
        }
    )
    result = verify(
        "business-" + key, data, timeout=3600, lane=11 if key == "payments" else 0
    )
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
    freeze(HERE / "checks/full" / (label + ".publisher.json"), proof)
    print(
        len(flags),
        sum(flags),
        collections.Counter(x.get("error") for x in result),
        flush=True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    require(sys.argv[1:] in (["train"], ["payments"]))
    setup(sys.argv[1] == "payments")
    calibration(sys.argv[1])
