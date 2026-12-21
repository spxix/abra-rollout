"""Test the pinned ScienceWorld JVM in the current Java search guest, offline."""

import os
from admit import RAW, HERE, require, digest, read, sha, freeze
from probe import verify
from benchmarks.deepcoder import verification_env

RUNNER = b"""import json,sys,zipfile,pathlib,os,shutil,traceback
target=pathlib.Path("/logs/verifier/result.json")
target.parent.mkdir(exist_ok=True,parents=True)
result={"java":bool(shutil.which("java")),"classes":0,"train":0,"replayed":0,"full":0,"initial_full":0,"errors":{}}
def error(exc):
    label=type(exc).__name__
    result["errors"][label]=result["errors"].get(label,0)+1
try:
    base=pathlib.Path("/tmp/sw-experiment")
    base.mkdir()
    for item in ("science.zip","bridge.zip"):
        with zipfile.ZipFile("/tests/"+item) as z:z.extractall(base)
    sys.path.insert(0,str(base))
    if pathlib.Path("/tests/runtime.zip").exists():
        with zipfile.ZipFile("/tests/runtime.zip") as z:z.extractall(base)
        java=base/"jdk4py/java-runtime"
        for f in (java/"bin").iterdir():f.chmod(0o755)
        os.environ["JAVA_HOME"]=str(java)
        os.environ["PATH"]=str(java/"bin")+":"+os.environ["PATH"]
        result["java"]=bool(shutil.which("java"))
        import py4j.java_gateway
        jar=next(base.rglob("py4j*.jar"))
        py4j.java_gateway.find_jar_path=lambda:str(jar)
    os.environ["JAVA_TOOL_OPTIONS"]="-Xmx1024m"
    from scienceworld import ScienceWorldEnv
    from scienceworld.constants import TASKS
    env=ScienceWorldEnv(envStepLimit=100)
    for item in TASKS:
        if item["topic"] not in {"Matter","Measurement","Electricity"}:continue
        try:
            name=item["task_name"]
            env.load(name,0)
            variants=env.get_variations_train()
            result["train"]+=len(variants)
            result["classes"]+=1
            env.load(name,variants[0],generateGoldPath=True)
            initial,info=env.reset()
            result["initial_full"]+=int(info["score"]>=100)
            actions=env.get_gold_action_sequence()
            if not actions or not isinstance(actions,list):continue
            env.load(name,variants[0],generateGoldPath=False)
            _,info=env.reset()
            for action in actions:
                obs,_,done,info=env.step(action)
                if done:break
            result["replayed"]+=1
            result["full"]+=int(info["score"]==100 and done)
        except Exception as exc:error(exc)
    env.close()
except Exception as exc:
    error(exc)
    result["failure_lines"]=[(pathlib.Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)][-4:]
target.write_text(json.dumps(result))
"""

if __name__ == "__main__":
    os.umask(0o077)
    env = verification_env(None, None, None)
    img = read(
        HERE.parents[1] / "general-rollout/benchmarks/science_python/source.json"
    )["image"]
    env.update(
        image=env["image"].split("/")[0] + "/" + img["repo"] + "@" + img["digest"],
        limits=dict(cpu=2, memory_mib=4096),
    )
    sw = next((RAW / "scienceworld").glob("scienceworld*.whl"))
    bridge = next((RAW / "scienceworld").glob("py4j*.whl"))
    require(digest(sw) == read(HERE / "sources/scienceworld/pypi.json")["sha256"])
    out = verify(
        "scienceworld-jre17",
        {
            "runtime.zip": next(
                (RAW / "scienceworld").glob("jdk4py*.whl")
            ).read_bytes(),
            "science.zip": sw.read_bytes(),
            "bridge.zip": bridge.read_bytes(),
            "runner.py": RUNNER,
        },
        env=env,
    )
    print(out)
    freeze(
        HERE / "checks/scienceworld.jre17.json",
        dict(probe=out, image=img, py4j=digest(bridge)),
    )
