"""Replay publisher tests from a fresh, detached project container."""

import json, os, sys
from concurrent.futures import ThreadPoolExecutor
from admit import HERE, DATA, RAW, require, sha, encoded, read, freeze, digest
from probe import verify
from benchmarks import deepcoder
from backends.fc import api


def material(name):
    bind = read(HERE / f"checks/images/{name}.bound.json")
    row = next(
        r
        for r in map(json.loads, (DATA / f"prepared/{name}/rows.bin").open("rb"))
        if sha(r["id"].encode()) == bind["job"]["case_sha256"]
    )
    s = (
        read(HERE / "checks/images/feature.cpu.json")["image"]
        if name == "feature"
        else bind["image"]
    )
    env = deepcoder.verification_env(None, "control", {})
    env.update(image=api.REGISTRY + "/" + s["repo"] + "@" + s["digest"], cwd="/testbed")
    return row, s, env


def check(name):
    row, s, env = material(name)
    code = b"""import os,sys,shutil,subprocess,json,hashlib
from pathlib import Path
def call(cmd):
    r=subprocess.run(cmd,shell=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    return r.returncode,r.stdout.strip()
target=Path('/logs/verifier')
target.mkdir(parents=True,exist_ok=True)
ref=json.loads(Path('/tests/meta.json').read_bytes())
c,h=call('git rev-parse HEAD')
result=dict(py=list(sys.version_info[:3]),git=c,root=os.getuid(),base=h.decode()==ref["base"],clean=call("git status --porcelain --untracked-files=no")== (0,b""),conda=Path("/opt/miniconda3/bin/activate").exists(),pytest=bool(shutil.which("pytest")),venv=Path("/testbed/.venv/bin/python").exists(),tracked=bool(call("git ls-files | head -1")[1]),checks={})
for name in ["fault","test"]:
    if not Path("/tests/"+name+".patch").read_bytes():continue
    result["checks"][name]=[call("git apply --check "+flag+" /tests/"+name+".patch")[0] for flag in ["","--reverse"]]
result["testbed"]=call("bash -c 'source /opt/miniconda3/bin/activate testbed && python -c \\"import pytest\\"'")[0]
(target/'result.json').write_text(json.dumps(result))
"""
    ref = row["reference"]
    data = {
        "runner.py": code,
        "meta.json": encoded({"base": ref["base_commit"]}),
        "fault.patch": ref["patch"].encode(),
        "test.patch": (ref.get("test_patch") or "").encode(),
    }
    result = verify(
        "software-"
        + name.replace("_", "-")
        + "-"
        + sha(code + (encoded(s) if name == "feature" else b""))[:10],
        data,
        env=env,
        lane=4 + ["smith", "swe_gym", "feature"].index(name),
    )
    print(name, result, flush=True)
    freeze(HERE / f"checks/images/{name}.runtime.json", dict(results=result, image=s))


def official(name):
    from structure import codefile
    from core.files import write
    import ast

    paths = {
        "swe_gym": "taskaudit/harness/grader.py",
        "smith": "swesmith/harness/grading.py",
        "feature": "featurebench/harness/grading.py",
    }
    functions = {
        "swe_gym": ["harness_error", "verdict"],
        "smith": ["test_passed", "test_failed", "get_eval_tests_report"],
        "feature": ["test_passed", "test_failed", "get_eval_report"],
    }
    code = codefile(name, paths[name]).decode()
    selected = [
        ast.get_source_segment(code, n)
        for n in ast.parse(code).body
        if isinstance(n, ast.FunctionDef) and n.name in functions[name]
    ]
    require(len(selected) == len(functions[name]))
    raw = ("from __future__ import annotations\n" + "\n".join(selected) + "\n").encode()
    write(DATA / f"prepared/{name}/official.py", raw)
    return raw


def replay(name):
    row, image, env = material(name)
    runner = HERE / "runtime/repair/runner.py"
    if not runner.is_file():
        runner = HERE.parents[1] / "general-rollout/benchmarks/_repair/runner.py"
    ref = row["reference"].copy()
    if name == "swe_gym":
        require(not ref["mounts"])
    from benchmarks._repair import driver

    files = {
        "runner.py": driver(name),
        "official.py": official(name),
        "fixture.json": encoded(dict(ref, kind=name, control=True)),
    }
    hashes = {k: sha(v) for k, v in files.items()}
    key = (
        "repair-"
        + name.replace("_", "-")
        + "-"
        + sha(encoded([hashes, image] if name == "feature" else hashes))[:10]
    )
    result = verify(
        key,
        files,
        timeout=3000,
        env=env,
        lane=7 + ["smith", "swe_gym", "feature"].index(name),
    )
    print(name, result, flush=True)
    freeze(HERE / f"verification/t28-{key}/diagnostic.json", result)
    require(
        [result[mode]["score"] for mode in ("oracle", "nop", "tamper")] == [1, 0, 0]
        and all(result[m]["f2p"]["fail"] > 0 for m in ("nop", "tamper"))
    )
    require(all(not result[m][k]["missing"] for m in result for k in ["f2p", "p2p"]))
    freeze(
        HERE / f"checks/{name}.controls.json",
        dict(
            sha256=read(HERE / f"checks/{name}.json")["sha256"],
            image=image,
            case=sha(row["id"].encode()),
            probe=key,
            controls=result,
            files={k: v for k, v in hashes.items() if k != "fixture.json"},
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    with ThreadPoolExecutor() as ex:
        list(ex.map({"runtime": check, "controls": replay}[sys.argv[1]], sys.argv[2:]))


def baseline():
    """Replay the actual pre-solve script before exposing the masked checkout to a model."""
    from gateway import HARNESS
    from benchmarks.feature.environment import hidden, mask
    import shlex

    row, image, env = material("feature")
    ref = row["reference"]
    script = (HARNESS / "packages/pi/abra-core/general/reseed.sh").read_bytes()
    files = hidden(ref)
    setup = (
        "set -eu\ngit reset --hard HEAD\ngit add -u -- .\ngit rm -f -- "
        + shlex.join(files)
        + "\ngit -c user.name=Evaluator -c user.email=evaluator@localhost commit -qm hidden\n"
    )
    checker = b"""import os,json,subprocess
from pathlib import Path
os.chdir("/testbed")
def run(cmd,raw=None):
 return subprocess.run(cmd,input=raw,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
paths=json.loads(Path('/tests/files.json').read_bytes())
baseline=run(['git','reset','--hard','HEAD'])
dirty=run(['git','diff','--raw','HEAD']).stdout.splitlines()
details=[(r[:14].decode(),r[15:22]==r[23:30]) for r in dirty if r.startswith(b':') and all(c in b'01234567 ' for c in r[1:14])]
setup=run(['bash','/tests/setup.sh'])
reseed=run(['bash','/tests/reseed.sh'],Path('/tests/initial.patch').read_bytes())
result=dict(dirty=len(dirty),details=details,setup=setup.returncode,reseed=reseed.returncode,
 counts=[len(run(['git',*args]).stdout.splitlines()) for args in (['diff','--name-only'],['diff','--cached','--name-only'],['ls-files','--others','--exclude-standard'])],
 errors={text:(setup.stdout+reseed.stdout).count(text.encode()) for text in ['fatal:', 'error:', 'patch failed', 'patch does not apply', 'does not match index','does not exist in index', 'unable to write', 'exists in working directory', 'invalid path','permission denied','already exists', 'cannot add', 'pathspec', 'not match any', 'unable to stat','submodule','index file', 'overlaps', 'ignored by one', 'unsupported', 'detected dubious', 'adding files failed','filter','lfs','failed to','unlink','symlink','unable to','encoding','UTF-','cannot','permission','missing','external','filename','not found','clean','smudge','CRLF','already','convert'] if text.encode() in setup.stdout+reseed.stdout},
 single=run(['git','rev-list','--count','--all']).stdout.strip()==b'1',
 clean=run(['git','diff','--quiet','HEAD']).returncode==0,
 hidden=all(not Path(f).exists() for f in paths),
 backup=Path('/root/my_repo').exists(), flags=[x for x in ('error:', 'No such','not found','failed','Permission denied','not a git') if x.encode() in setup.stdout+reseed.stdout])
p=Path("/logs/verifier");p.mkdir(parents=True,exist_ok=True)
(p/'result.json').write_text(json.dumps(result))
"""
    data = {
        "reseed.sh": script,
        "setup.sh": setup.encode(),
        "initial.patch": mask(ref).encode(),
        "files.json": encoded(files),
        "runner.py": checker,
    }
    hashes = {k: sha(v) for k, v in data.items()}
    tag = "feature-baseline-" + sha(encoded(hashes))[:10]
    result = verify(tag, data, env=env, lane=17)
    print(result, flush=True)
    freeze(HERE / f"verification/t28-{tag}/diagnostic.json", result)
    require(
        not result["setup"]
        and not result["reseed"]
        and result["single"]
        and result["clean"]
        and result["hidden"]
        and not result["backup"]
    )
    freeze(
        HERE / "checks/feature.baseline.json",
        dict(probe=tag, observed=result, files=hashes, case=sha(row["id"].encode())),
    )
