"""Read-only historical controls for this task. Run against the public framework."""

from pathlib import Path
import json, sys, traceback, os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

E = Path(__file__).resolve().parent
sys.path.insert(0, str(E.parents[1] / "general-rollout"))
from core import assets, decisions, prepare
from core.files import sha, encoded, read, freeze
from backends.abra import require
from training import measure, verify_index
from regression import bound, check_one, DATA

OLD = E / "checks/round6"
CURRENT = OLD / "offline/partial-thinking"
OUT = E / "checks/round7/offline"
TRAIN = read(E / "round6.json")["order"][11:]


def capacity():
    from core import allocation, units
    import tempfile

    path = E / "round6-deepseek-main/events.jsonl"
    with path.open() as f:
        x = json.loads(next(x for i, x in enumerate(f, 1) if i == 4603))["snapshot"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        allocation.init(root, ["main", "held", "new"], units.CAPACITY)
        allocation.grant(root, dict(main=x["applied_capacity"], held=dict(slots=1)))
        allocation.acquire(root / "main")
        allocation.acquire(root / "main", x)
        before = allocation.totals(read(root / "allocation.json"))
        extra = units.CAPACITY["slots"] - before["slots"]
        try:
            allocation.grant(root, dict(new=dict(slots=extra + 1)))
        except ValueError:
            pass
        else:
            raise ValueError("overflow")
        full = allocation.grant(root, dict(new=dict(slots=extra)))
        require(full["slots"] == 128 and extra == 13)
    return dict(
        at=x["at"], limit=x["applied_capacity"]["slots"], occupied=before, free=extra
    )


def scale():
    import subprocess

    return [
        json.loads(
            subprocess.check_output(
                [sys.executable, "-B", prepare.BASE / "tests/scale.py", str(n)],
                env=dict(os.environ, PYTHONPATH=str(prepare.BASE)),
            )
        )
        for n in (1000, 10000, 100000)
    ]


def fifth():
    (entry,) = read(E / "data/history.json")["round5"]
    rows = list(
        map(
            json.loads,
            bound(E / "checks" / entry["index"], entry["sha256"]).splitlines(),
        )
    )
    summary = read(OLD / "comparison.json")
    frozen = json.loads(bound(DATA / entry["manifest"], summary["manifest"]))["rows"]
    with ThreadPoolExecutor(6) as pool:
        checked = list(
            pool.map(
                lambda pair: check_one(pair, E / "checks/round5"),
                zip(frozen, rows, strict=True),
            )
        )
    require(
        checked == read(OLD / "historical.json")
        and sha(encoded(checked)) == summary["rows_sha256"]
    )
    historical = [x["sample_sha256"] for x in checked if x["historical"]]
    require(sha(encoded(historical)) == summary["historical_sha256"])
    archived = {}
    for r, x in zip(rows, checked, strict=True):
        if x["item"] in TRAIN and x["state"] != "undispatched":
            (a,) = r["attempts"]
            archived[x["sample_sha256"]] = (read(E / a["proof_path"])["source"], r, x)
    computed = [{}, {}]
    for key, stamp in measure({k: a[0] for k, a in archived.items()}, OUT / "counts"):
        _, r, x = archived[key]
        vote = decisions.select(
            dict(
                **stamp,
                score=x["score"],
                archive_verified=True,
                replay_verified=r.get("replay_verified", False),
                complete=bool(
                    r["termination"] in ("stop", "end_turn")
                    and r["ready_matches"]
                    and not x["incomplete"]
                ),
            )
        )
        for pos, v in enumerate(
            [
                dict(
                    vote, thinking=vote["thinking"] and stamp["trace"]["missing"] == 0
                ),
                vote,
            ]
        ):
            computed[pos][key] = dict(stages=v, selected=all(v.values()))
    result = dict(
        states=Counter(x["state"] for x in checked),
        historical=len(historical),
        archived=len(archived),
        historical_sha256=sha(encoded(historical)),
    )
    for name, location, votes in zip(
        ["prior", "current"], [OLD, CURRENT / "round5"], computed, strict=True
    ):
        old = read(location / "reselection.json")
        ref = read(location / "comparison.json")
        mismatches = Counter(
            k
            for key, v in votes.items()
            for k, y in v["stages"].items()
            if old[key]["stages"][k] != y
        )
        if mismatches:
            print(name, mismatches)
        require(votes == old and list(votes) == list(old))
        ids = [key for key, v in votes.items() if v["selected"]]
        require(sha(encoded(ids)) == ref["current_sha256"])
        changes = set(ids) ^ set(historical)
        require(changes == {r["sample_sha256"] for r in ref["changes"]})
        result[name] = dict(
            count=len(ids), sha256=sha(encoded(ids)), difference=len(changes)
        )
    return result


def materials():
    digest = read(E / "data/round6-deepseek.json")["manifest_sha256"]
    snapshot = read(next(OLD.glob("mirror-*.json")))["source"]
    tags = read(DATA / "cloud" / snapshot.removeprefix("cloud-"))
    index = json.loads(bound(DATA / "round6/deepseek/manifest.json", digest))
    groups = assets.check_index(index)
    archived = {}
    totals = Counter()
    pilots = {}
    for file in sorted(E.glob("round6-*/schedule.json")):
        root = file.parent
        schedule = read(file)
        teacher = root.name.split("-")[1]
        trial = read(E / f"data/round6-{teacher}.json")["manifest_sha256"]
        c = read(root / "config.json")
        for name, b in schedule["bindings"].items():
            require(
                assets.binding(name) == {k: v for k, v in b.items() if k != "cases"}
            )
            totals["pool_refs"] += 1
        for proof in schedule.get("validated_units", {}).values():
            path = (root / proof["path"]).resolve()
            a = json.loads(bound(path, proof["sha256"]))
            require(
                a["accepted"] is True
                and a["manifest_sha256"] == trial
                and a["commit"] == c["commit"]
                and a["export"]["planned"]
                == a["export"]["exported"]
                == a["verified"]
                > 0
            )
            pilots[proof["sha256"]] = a["verified"]
            totals["pilot_refs"] += 1
        if teacher == "deepseek":
            for case in read(root / "manifest.json")["cases"]:
                if case["dataset"] in read(assets.CATALOG)["pools"]:
                    archived.setdefault(case["dataset"], {})[case["case"]] = case[
                        "inputs"
                    ]
    for name, expected in archived.items():
        (backend,) = {x["backend"] for x in expected.values()}
        ids = list(groups[name])
        bind = assets.attached(
            name,
            ids,
            digest,
            E / "runtime/mirror/round6",
            tags.get(assets.REPOS.get(name)),
        )
        rebuilt = prepare.prepare_one(
            name, None, ids, backend, solve_timeout_sec=10800, binding=bind
        )
        if rebuilt != expected:
            print(
                name,
                len(rebuilt),
                len(expected),
                Counter(
                    k
                    for cid, v in rebuilt.items()
                    for k, w in v.items()
                    if expected[cid].get(k) != w
                ),
            )
        require(rebuilt == expected)
        totals["images"] += len(bind.get("cases", {}))
        totals["rebuilt"] += len(rebuilt)
    return dict(
        **totals,
        pools=len(archived),
        units=len({x["item"] for x in index["rows"] if x["dataset"] in archived}),
        pilots=pilots,
    )


def sixth():
    ordered = []
    totals = Counter()
    selections = {}
    for teacher in ("deepseek", "gemini"):
        found = {}
        for path in E.glob(f"round6-{teacher}-*/manifest.json"):
            for s, v in decisions.assess(
                path.parent, OUT, TRAIN, historical=True
            ).items():
                require(v["sample_sha256"] not in found)
                found[v["sample_sha256"]] = (path.parent, s, v)
        (index,) = CURRENT.glob(f"{teacher}-[0-9a-f]*.jsonl")
        (selected,) = CURRENT.glob(f"{teacher}-selected-*.jsonl")

        def load(p):
            return list(map(json.loads, bound(p, p.stem.split("-")[-1]).splitlines()))

        old = load(selected)
        keep = []
        for r in load(index):
            batch, s, v = found.pop(r["sample_sha256"])
            mismatch = [k for k in v.keys() & r.keys() - {"trace"} if v[k] != r[k]]
            if mismatch:
                print(teacher, v["item"], mismatch, v["sample_sha256"][:12])
            require(not mismatch)
            for k in ("turns", "missing", "redacted", "unpaired"):
                require(v["trace"].get(k, 0) == r["trace"].get(k, 0))
            totals[v["state"]] += 1
            totals["regular"] += int("score.json" in v["evidence"])
            totals["independent"] += int("adjudication.json" in v["evidence"])
            totals["binary_partial"] += int(
                v["raw"] is not None and 0 < v["raw"] < 1 and v["score"] == 0
            )
            if v.get("selected"):
                keep.append(r)
                totals["swe_last_tool_error"] += int(
                    v["item"] == "swe_rebench" and v["trace"].get("last_tool_error", 0)
                )
            if v["k3"].get("full_tokens") == 446819 and v["score"] == 1:
                require(not v["stages"]["length"] and not v["selected"])
                totals["long_excluded"] += 1
            ordered.append((batch, s, v))
        require(not found and old == keep)
        selections[teacher] = [r["sample_sha256"] for r in keep]
    path = decisions.delivery(
        OUT,
        ordered,
        destination=prepare.PRIVATE / "experiments" / "round7-history" / "exports",
    )
    unique = set().union(*selections.values())
    print("reading", totals, len(unique), flush=True)
    return dict(
        **totals,
        unique=len(unique),
        selected={k: len(v) for k, v in selections.items()},
        delivery=verify_index(path, sha(path.read_bytes())),
    )


def tests():
    """Only write aggregates. Run the isolated test without a task module on sys.path."""
    import re, shutil, subprocess, tempfile

    base = prepare.BASE
    cloud = Path.home() / ".cache/abra-coding-eval/venv/bin/python"
    other = base.parents[1] / ".codex/worktrees/task-13-omni/AbraNext"

    def run(args, cwd=base, **env):
        result = subprocess.run(
            args, cwd=cwd, env=dict(os.environ, **env), capture_output=True
        )
        if result.returncode:
            raise RuntimeError("acceptance subprocess")
        return result.stdout + result.stderr

    def suite(args, **env):
        text = run(args, **env)
        return int(re.search(rb"Ran (\d+) tests", text)[1])

    summary = dict(
        framework=suite(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"]
        ),
        fc=suite([cloud, "-B", "-m", "unittest", "fc_contracts"], PYTHONPATH=".:tests"),
        experiment=suite([sys.executable, "-B", E / "test_experiment.py"]),
    )
    ts = [
        "acp/config.ts",
        "acp/main.ts",
        "packages/pi/abra-core/general/request-audit.ts",
        "packages/pi/abra-core/general/session.ts",
        "tests/general.test.ts",
    ]
    trace = run(["node", "--experimental-strip-types", "--test", ts[-1]], other)
    summary["outer"] = int(re.search(rb"pass (\d+)", trace)[1])
    run(["npm", "run", "typecheck"], other)
    run(["npx", "--no-install", "eslint", *ts], other)
    summary.update(
        typecheck=True,
        eslint=True,
        outer_files={f: sha((other / f).read_bytes()) for f in ts},
    )
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d) / "framework"
        shutil.copytree(base, folder, ignore=shutil.ignore_patterns("__pycache__"))
        x = run(
            [cloud, "-B", "tests/standalone.py"],
            folder,
            PYTHONPATH="." + os.pathsep + str(prepare.ENVS / "k3-check"),
            K3_WHEELS_DIR=str(base.parent / ".local/omni/tokenizer-wheels"),
        )
        summary["standalone"] = json.loads(x.splitlines()[0])
    return summary


if __name__ == "__main__":
    os.umask(0o077)
    for key in sys.argv[1:] or [
        "tests",
        "materials",
        "fifth",
        "sixth",
        "capacity",
        "scale",
    ]:
        try:
            for p, h in read(OUT / "baseline.json")["sha256"].items():
                bound(E / p, h)
            result = dict(
                tests=tests,
                materials=materials,
                fifth=fifth,
                sixth=sixth,
                capacity=capacity,
                scale=scale,
            )[key]()
            path = OUT / (key + ".json")
            if key == "scale" or (
                key == "tests" and path.exists() and read(path) != result
            ):
                path = OUT / (key + "-" + sha(encoded(result))[:12] + ".json")
            freeze(path, result)
            print(key, result)
        except Exception as exc:
            print(
                key,
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-7:]
                ],
            )
            sys.exit(1)
