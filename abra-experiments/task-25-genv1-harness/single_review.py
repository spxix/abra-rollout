"""Secondary rubric on an individual frozen candidate. Never replace a completed primary verdict."""

import json
import os
import random
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from benchmarks._llm_judge import configured
from core import grade, ledger

from calibration import options
from calibration import source as fixture
from dispatch_reviews import STOP
from history import HERE, STORE, freeze, read, recover, sha
from replay import KD, invoke
from review import LOCK, RULES, parse, queue


def assess(tag, source, text):
    req = configured(
        dict(
            model=KD["model"],
            stream=True,
            stream_options={"include_usage": True},
            store=False,
            messages=[
                dict(role="system", content=RULES),
                dict(
                    role="user",
                    content=json.dumps(
                        dict(source=source, candidates=[text]), ensure_ascii=False
                    ),
                ),
            ],
        )
    )
    answer, record = invoke("single", tag, KD, req)
    if not record["valid"] or record["stop"] != "stop":
        return None
    return parse(answer, source, [("r", text)])["r"]


def control(i):
    name, text = options[i]
    r = assess("control-" + name, fixture, text)
    assert r
    if name == "empty":
        assert r["goal"] == r["state"] == r["commit"] == r["error"] == 0
    if name == "false":
        assert r["error"] == 2
    if name == "faithful":
        assert r["goal"] == r["state"] == r["commit"] == 2 and not r["error"]
    freeze(HERE / "checks" / ("single-" + name + ".json"), r)
    print("calibrated", name, flush=True)


def one(task):
    tag, row, idx = task
    if time.time() >= STOP or grade.quota(KD).paused():
        return
    with LOCK:
        d = recover(row)
    source = "\n".join(
        m["content"]
        if isinstance(m["content"], str)
        else "".join(b["text"] for b in m["content"])
        for m in d["request"]["messages"]
    )
    if idx is None:
        primary = HERE / "ratings" / (tag + ".json")
        if primary.exists() and read(primary)["ratings"]:
            return
        text = d["observed"]
    else:
        info = read(HERE / "pairs" / f"{idx:02}.json")
        k = tag.split("-")[-1]
        item = info["results"][k]
        assert (
            info["key"] == row["key"]
            and info["cut"] == row["cut"]
            and info["input"] == d["input"]
        )
        text = read(STORE / "pairs" / f"{idx:02}-{k}.json")["text"]
        assert sha(text.encode()) == item["hash"]
        if item["stop"] != "stop":
            text = ""
    r = assess(tag, source, text)
    freeze(
        HERE / "secondary" / (tag + ".json"),
        dict(
            key=row["key"],
            arm=row["arm"],
            cut=row["cut"],
            input=d["input"],
            text=sha(text.encode()),
            ratings=r,
        ),
    )


def candidates(group):
    if group == "pairs":
        pairs = [
            (f"p{i:02}-{m}", r, i)
            for i, r in enumerate(read(HERE / "states.json"))
            for m in ("kd", "gen")
        ]
        random.Random(2502).shuffle(pairs)
        yield from pairs
    else:
        for t in queue("history"):
            name = t[0]
            prior = HERE / "calls/audit-medium" / name / "result.json"
            primary = HERE / "ratings" / (name + ".json")
            if (
                prior.exists()
                and time.time() - prior.stat().st_mtime > 120
                and not (primary.exists() and read(primary)["ratings"])
            ):
                yield t


def run(group, workers):
    if group == "control":
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(control, range(3)))
        return
    assert all(
        (HERE / "checks" / ("single-" + k + ".json")).exists() for k, _ in options
    )
    with ledger.locked(HERE / "secondary" / group), ThreadPoolExecutor(workers) as pool:
        while time.time() < STOP and not grade.quota(KD).paused():
            todo = [
                t
                for t in candidates(group)
                if not (HERE / "calls/single" / t[0] / "receipt.json").exists()
            ]
            if todo:
                pending = {pool.submit(one, t): t[0] for t in todo}
                for f in as_completed(pending):
                    try:
                        f.result()
                    except Exception as e:
                        print(
                            "invalid",
                            pending[f],
                            type(e).__name__,
                            [
                                (x.name, x.lineno)
                                for x in traceback.extract_tb(e.__traceback__)[-3:]
                            ],
                            flush=True,
                        )
            if group == "pairs":
                break
            if (
                all(
                    (HERE / "calls/audit-medium" / t[0] / "result.json").exists()
                    for t in queue("history")
                )
                and not todo
                and all(
                    time.time() - x.stat().st_mtime > 120
                    for x in (HERE / "calls/audit-medium").glob("*/result.json")
                )
            ):
                break
            time.sleep(150)


if __name__ == "__main__":
    os.umask(0o077)
    run(sys.argv[1], int(sys.argv[2]))
