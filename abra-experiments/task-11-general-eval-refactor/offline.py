"""Re-run offline contracts and check full historical coverage before the first live control."""

import json, os, subprocess, sys
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = ROOT / "general-rollout"
W = ROOT.parent / ".codex/worktrees" / D.name / "AbraNext"
sys.path.insert(0, str(G))
from core.files import read, freeze, sha
from backends.abra import require


def counts(p, entry):
    files = [p / entry] + [
        f
        for f in p.rglob("*.py")
        if "tests" not in f.parts and not f.name.startswith("test_")
    ]
    return dict(
        files=len(files),
        lines=sum(len(f.read_text().splitlines()) for f in files),
        entry_lines=len((p / entry).read_text().splitlines()),
    )


def tests():
    env = dict(os.environ, PYTHONPATH=".:tests", PYTHONDONTWRITEBYTECODE="1")
    for python, args in [
        (sys.executable, ["discover", "-s", "tests"]),
        (Path.home() / ".cache/abra-coding-eval/venv/bin/python", ["fc_contracts"]),
    ]:
        subprocess.run(
            [python, "-B", "-m", "unittest", *args], env=env, cwd=G, check=True
        )
    require(not subprocess.check_output(["git", "diff", "HEAD", "--name-only"], cwd=W))
    rev = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=W, text=True
    ).strip()
    for script in ("typecheck", "lint", "test"):
        proc = subprocess.run(
            ["npm", "run", script], cwd=W, capture_output=True, timeout=300
        )
        require(proc.returncode == 0)
    import re

    passed = int(re.search(rb"pass (\d+)", proc.stdout)[1])
    require(passed and re.search(rb"fail 0\b", proc.stdout))
    snapshot = dict(
        commit=rev,
        abra_tests=passed,
        typecheck=True,
        lint=True,
        controller_tests=True,
        fc_tests=True,
        old=counts(ROOT / "general-eval", "evaluate"),
        new=counts(G, "rollout"),
    )
    freeze(
        D / "gates" / ("offline-" + sha(json.dumps(snapshot).encode())[:12] + ".json"),
        snapshot,
    )
    print(snapshot)


def history():
    expected = read(ROOT / "abra-ops/state.json")["tasks"][D.name]["fixed_denominators"]
    totals = {}
    for b, n in expected.items():
        d = read(D / "history" / (b + ".json"))
        require(not d["errors"] and d["planned"] == n)
        for label, r in d["batches"].items():
            require(
                r["matched"] == r["inputs"] == n
                and sum(v for k, v in r.items() if k.startswith("label_")) == n
            )
            totals[label] = totals.get(label, 0) + n
        if b == "automation":
            require(
                [d["batches"][k]["sum"] for k in ("first", "official")] == [332, 335]
            )
        if b == "deepswe":
            require(sum(r["label_tests_timeout"] for r in d["batches"].values()) == 3)
    require(totals == dict(task8=2309, official=846, first=600))
    require(read(D / "history/gpqa_diamond.json")["matched"] == 198)
    pi = read(D / "history/automation-pi.json")
    require(
        pi["decoded_equal"]
        and sum(pi["old_rejected_new_accepted"].values()) == 1437
        and pi["adapter_sha256"]
        == sha((W / "packages/pi/abra-core/general/automation.ts").read_bytes())
    )
    f = read(D / "history/automation-fixtures.json")
    require(f["same_response"] and f["same_world"] and len(f["cases"]) == 4)
    freeze(
        D / "gates/history.json",
        dict(
            totals=totals,
            gpqa=198,
            files={
                p.name: sha(p.read_bytes())
                for p in sorted((D / "history").glob("*.json"))
            },
        ),
    )


def contracts():
    import collections, tempfile
    from replay import historical, P
    from core.prepare import PRIVATE, prepare_one
    from core.files import encoded
    from benchmarks import adapter

    counts = collections.Counter()
    changes = collections.defaultdict(collections.Counter)
    digests = set()
    with tempfile.TemporaryDirectory(dir=PRIVATE) as temp:
        paths = []
        for b in read(G / "configs/schedule.json")["order"]:
            mod, _, backend = adapter(b)
            args = [b, temp, None, backend]
            if getattr(mod, "interpreter", None):
                proc = subprocess.run(
                    [PRIVATE / mod.interpreter, "-B", "-m", "core.prepare"],
                    cwd=G,
                    input=encoded(args),
                    capture_output=True,
                )
                require(proc.returncode == 0)
                cases = json.loads(proc.stdout)
            else:
                cases = prepare_one(b, Path(temp), None, backend)
            for cid, m in cases.items():
                folder = Path(temp) / b / cid / "inputs"
                paths.append(str(folder))
                spec = read(folder / "task_spec.json")
                require(spec["instance_id"] == cid)
                counts["images"] += len(spec.get("images", []))
                if "image" in m:
                    digests.add(m["image"]["digest"])
        for source in ("task8", "official"):
            for old, r in historical(source):
                b = r["benchmark"]
                cid = str(int(r["id"].split("-")[-1])) if b == "apex" else r["id"]
                before = read(P / old.name / "inputs" / r["id"] / "task_spec.json")
                after = read(Path(temp) / b / cid / "inputs/task_spec.json")
                diff = {
                    k
                    for k in before.keys() | after.keys()
                    if before.get(k) != after.get(k)
                }
                expected = {"instance_id"} if b == "apex" else set()
                if b == "office":
                    expected.add("precondition")
                if source == "task8" and after["execution_env"] == "dind":
                    expected.update(("execution_env", "image", "limits", "template_id"))
                if diff != expected:
                    raise ValueError((source, b, sorted(diff)))
                changes[source].update(diff)
                counts[source] += 1
        require(
            len(paths) == counts["task8"] == 2309
            and counts["official"] == 846
            and counts["images"] == 272
            and len(digests) == 108
        )
        from experiments import parse_inputs

        parse_inputs(W, paths)
    result = dict(
        counts=counts, changed_fields=changes, digests=len(digests), parsed=len(paths)
    )
    freeze(D / "gates/contracts.json", result)
    print(result)


if __name__ == "__main__":
    os.umask(0o077)
    {"tests": tests, "history": history, "contracts": contracts}[sys.argv[1]]()
