"""Exercise only publisher initialization, a benign read, reset and released tests in cloud."""

import sys, os, zipfile, io
from admit import DATA, HERE, RAW, archive, read, digest, freeze, require, sha
from probe import verify

RUNNER = b"""from pathlib import Path
import os,sys,zipfile,json,traceback,inspect
out=Path("/logs/verifier/result.json")
out.parent.mkdir(exist_ok=True,parents=True)
result={"phase":"runtime"}
try:
    root=Path("/tmp/business")
    root.mkdir()
    os.chdir(root)
    sys.path.insert(0,str(root))
    with zipfile.ZipFile("/tests/env.zip") as z:z.extractall(root)
    if Path("/tests/project.toml").exists():
        (root/"appworld/pyproject.toml").write_bytes(Path("/tests/project.toml").read_bytes())
    import appworld
    from appworld.install import install_package
    appworld.update_root(str(root))
    install_package()
    result["phase"]="data"
    from appworld.common.crypto import unpack_bundle
    from appworld.common.constants import PASSWORD,SALT
    unpack_bundle("/tests/data.bundle",str(root),PASSWORD,SALT)
    from appworld import AppWorld,load_task_ids
    ids=load_task_ids("train")
    result["train"]=len(ids)
    result["phase"]="world"
    with AppWorld(task_id=ids[0],experiment_name="nop",ground_truth_mode="full") as world:
        result["read"]=world.execute("print(3+4)").strip()=="7"
        tracker=world.evaluate()
        result.update(nop=bool(tracker.success),assertions=tracker.num_tests,passed=tracker.pass_count)
    result["phase"]="standard"
    with AppWorld(task_id=ids[0],experiment_name="gold",ground_truth_mode="full") as world:
        fn=world.task.ground_truth.compiled_solution_module().solution
        kwargs={"apis":world.apis,"requester":world.requester,"supervisor":world.task.supervisor,"main_user":world.task.supervisor}
        params={k for k,v in inspect.signature(fn).parameters.items() if v.default is inspect.Parameter.empty}
        result["unknown"]=len(set(params)-set(kwargs))
        if not result["unknown"]:
            ans=fn(**{k:kwargs[k] for k in params})
            tracker=world.evaluate()
            result.update(oracle=bool(tracker.success),oracle_tests=tracker.num_tests,oracle_passed=tracker.pass_count)
    result["phase"]="done"
except Exception as exc:
    result.update(error=type(exc).__name__,lines=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__) ][-24:])
    if isinstance(exc,ModuleNotFoundError):result["missing"]=str(exc.name)[:64]
out.write_text(json.dumps(result))
"""


def assemble():
    base = RAW / "appworld"
    files = {}
    wheels = sorted((base / "wheels").glob("*.whl"))
    pinned = len(sys.argv) > 1 and sys.argv[1] != "baseline"
    if pinned:
        subset = sorted((base / "constraints").glob("*.whl"))
        pins = {w.name.split("-")[0] for w in subset}
        require(len(pins) == 7)
        wheels = sorted(
            [w for w in wheels if w.name.split("-")[0] not in pins] + subset
        )
    require(len(wheels) == 80)
    for w in wheels:
        with zipfile.ZipFile(w) as z:
            for name in z.namelist():
                if not name.endswith("/"):
                    files[name] = z.read(name)
    with archive("appworld") as t:
        for entry in t:
            if entry.isfile() and "/src/appworld/" in entry.name:
                name = entry.name.split("/src/")[1]
                files[name] = t.extractfile(entry).read()
    for item in ("apps.bundle", "tests.bundle"):
        require(
            digest(base / item)
            == read(HERE / "checks/appworld.engine.json")[item]["sha256"]
        )
        files["appworld/.source/" + item] = (base / item).read_bytes()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for key, data in sorted(files.items()):
            require(not key.startswith("/") and ".." not in key.split("/"))
            z.writestr(zipfile.ZipInfo(key), data, compress_type=zipfile.ZIP_DEFLATED)
    require(
        digest(base / "data-0.2.0.bundle")
        == read(HERE / "sources/appworld/bundle.json")["sha256"]
    )
    freeze(
        HERE
        / (
            "sources/appworld/compatible.json"
            if pinned
            else "sources/appworld/wheels.json"
        ),
        dict(
            wheels={w.name: digest(w) for w in wheels},
            index="https://pypi.org/simple",
            sha256=sha(stream.getvalue()),
        ),
    )
    return {
        "env.zip": stream.getvalue(),
        "data.bundle": (base / "data-0.2.0.bundle").read_bytes(),
        "runner.py": RUNNER,
    }


if __name__ == "__main__":
    os.umask(0o077)
    data = assemble()
    if len(sys.argv) > 1:
        if sys.argv[1] not in ("baseline", "compatible"):
            with archive("appworld") as obj:
                data["project.toml"] = obj.extractfile(
                    next(x for x in obj if x.name.split("/", 1)[-1] == "pyproject.toml")
                ).read()
        result = verify("business-" + sys.argv[1], data, timeout=900)
        label = "publisher" if sys.argv[1] == "sealed" else sys.argv[1]
        freeze(
            HERE / ("checks/appworld." + label + ".json"),
            dict(outcome=result, files={k: sha(v) for k, v in data.items()}),
        )
