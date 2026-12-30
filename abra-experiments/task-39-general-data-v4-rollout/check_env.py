"""Verify all tool mounts and replay positive, swapped and missing calls without model requests."""

import contextlib, sys, json, os, collections
from pathlib import Path
from sources import ROOT, POOL, read
from core import assets, pool
from core.files import sha
from backends.abra import require
from benchmarks.v4_envfactory import bridge, material
from isolate import file_key

sys.path.insert(0, str(Path(bridge.__file__).parent))
from replay import run, check


def exercise(row):
    ref = dict(row["reference"], scenario=row["scenario"])
    for name, code in row["scenario"]["servers"].items():
        require(
            code
            == (ROOT / ".local/t39-EnvFactory/envs/tools" / (name + ".py")).read_text()
        )
    files, spec, _ = material(row)
    require(
        set(spec["guest"]["mounts"]) == {"scenario.json", "bridge.py"}
        and set(row["scenario"]) == {"initial", "servers"}
    )
    require(
        all(
            len(f["name"]) <= 64
            and not f["name"].endswith(("__load_scenario", "__save_scenario"))
            for f in row["tools"]
        )
    )

    def events(goals):
        state, log = run(ref["scenario"], goals)
        return (
            [
                dict(
                    name=t["name"],
                    args=t["args"],
                    error=False,
                    result=sha(bridge.encode(t["result"]).encode()),
                )
                for t in log
            ],
            state,
            log,
        )

    ev, end, log = events(ref["targets"])
    good = check(ref, ev)
    require(
        good["state_ok"]
        and good["calls_ok"]
        and good["observed"] == ref["reference_calls"]
    )
    require(not check(ref, [])["calls_ok"])
    for j in range(len(ev) - 1):
        if ev[j] == ev[j + 1]:
            continue
        reordered = ev.copy()
        reordered[j], reordered[j + 1] = reordered[j + 1], reordered[j]
        try:
            z = check(ref, reordered)
            if z["state_ok"] and z["calls_ok"]:
                break
        except ValueError:
            pass
    else:
        raise ValueError("independent pair missing")
    return len(files["tools.json"]), len(log), bool(end != ref["scenario"]["initial"])


if __name__ == "__main__":
    count = collections.Counter()
    results = []
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        for raw in pool.records(
            "v4_envfactory", assets.binding("v4_envfactory")["pool_index"]
        ):
            try:
                results.append(exercise(json.loads(raw)))
            except Exception as exc:
                import traceback

                count[
                    (
                        type(exc).__name__,
                        tuple(
                            t.lineno
                            for t in traceback.extract_tb(exc.__traceback__)[-3:]
                        ),
                    )
                ] += 1
    print(len(results), count, flush=True)
    if results:
        print(
            max(r[0] for r in results),
            sum(r[1] for r in results),
            sum(r[2] for r in results),
        )
    require(len(results) == 250)
