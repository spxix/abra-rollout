"""Run model-free diagnostics and frozen controls through eval-pre verification mode."""

import json
import fcntl
import os
from pathlib import Path

from backends import abra, analysis_host, platform
from benchmarks import deepcoder
from core import archive, controller, build, grade, ledger
from core.dispatch import TERMINAL
from core.files import encoded, read, freeze, sha, write
from gateway import HERE, CHECK, COMMIT, SCHEDULE, require


def verify(key, data, timeout=600, env=None, *, lane=0, submit_only=False):
    s = ledger.Sample("deepcoder", "control", 1)
    root = HERE / "verification" / ("t28-" + key)
    require(0 <= lane < 12)
    slot = HERE / "verification"
    if lane:
        slot = slot / ("offline" if lane == 1 else f"offline-{lane}")
    with ledger.locked(slot):
        c = read(CHECK / "t28-affinity-tool/config.json")
        require(build.verified(CHECK, COMMIT) == c["image"])
        analysis_host.configure(c)
        clear = abra.preflight(c)
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", SCHEDULE)
        inputs = archive.inputs(root, s, "verify", "dind")
        prompt = b"Run the isolated environment checks."
        v = dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(b)) for k, b in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        )
        spec = env or deepcoder.verification_env(None, s.case, {})
        require(not spec["allow_internet"])
        spec.update(
            instance_id=s.case,
            mode="verify",
            tools=[],
            timeout_sec=timeout,
            verification=v,
            prompt_sha256=sha(prompt),
        )
        files = data | {"instruction.md": prompt, "task_spec.json": encoded(spec)}
        for k, b in files.items():
            require(k == Path(k).name)
            write(inputs / k, b)
        freeze(
            root / s.path / "verify-ready.json", {k: sha(b) for k, b in files.items()}
        )
        with (HERE / "verification" / ".submit.lock").open("a") as guard:
            fcntl.flock(guard.fileno(), fcntl.LOCK_EX)
            if not controller.receipts(root):
                require(not grade.quota(c).paused())
                current = [
                    x["runId"]
                    for x in platform.get("runs")["runs"]
                    if x["status"] not in TERMINAL
                ]
                known = [
                    f
                    for rid in current
                    for f in HERE.glob("**/runs/" + rid + "/receipt.json")
                ]
                require(
                    len(known) < 12
                    and all(read(f)["kind"] in ("answer", "verify") for f in known)
                )
                require(
                    sum(
                        max(
                            1,
                            len(
                                abra.cli("status", rid, "--json")
                                .get("progress", {})
                                .get("cases", [])
                            ),
                        )
                        for rid in current
                    )
                    < 60
                )
                freeze(
                    root / "preflight.json",
                    dict(
                        at=abra.now(),
                        active=len(current),
                        cleared={k: len(v) for k, v in clear.items()},
                        image=spec["image"],
                    ),
                )
            meta, payload = controller.request(
                root, {s: {"backend": "dind"}}, [s], "verify", c, SCHEDULE, clear
            )
            if not controller.receipts(root):
                rec = abra.reserve(root, c, "verify", meta, payload)
                print(root.name, rec["run_id"], flush=True)
                require(abra.send(root, rec, payload, grade.quota(c)))
        if submit_only:
            return
        rec, item, profile = build.run(root, c, "verify", meta, payload)
        proof = archive.capture(root, rec, item)
        archive.validate(root, rec, item, proof)
        a, answer = grade.original(root, s, proof, "verify")
        require(not a["receipt"]["verifier_issues"] and set(answer) == {"result.json"})
        freeze(
            root / "verified.json",
            dict(
                identity=proof["identity"],
                model_calls=0,
                inputs=meta[next(iter(meta))]["files"],
                result=sha(answer["result.json"]),
            ),
        )
        return json.loads(answer["result.json"])


if __name__ == "__main__":
    os.umask(0o077)
    code = b"""import sys,shutil,importlib.util,json,pathlib,platform,os
checks={k:bool(shutil.which(k)) for k in "python3 pytest java javac gcc g++ cmake libreoffice soffice wine excel docker podman apptainer uv git unzip pip".split()}
modules={k:bool(importlib.util.find_spec(k)) for k in "pytest numpy scipy pandas sympy matplotlib sklearn seaborn lxml openpyxl docx pptx win32com py4j scienceworld appworld nltk dill symengine".split()}
result=dict(tools=checks,modules=modules,arch=platform.machine(),system=platform.system(),python=platform.python_version(),free_gib=shutil.disk_usage("/tmp").free//1024**3)
pathlib.Path("/logs/verifier").mkdir(parents=True,exist_ok=True)
pathlib.Path("/logs/verifier/result.json").write_text(json.dumps(result))
"""
    report = verify("environment", {"runner.py": code})
    freeze(HERE / "checks/environment.json", report)
    print(report)
