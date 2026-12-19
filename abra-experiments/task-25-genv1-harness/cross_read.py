"""Cross-check a potential self-preference with the other solver as blind reader."""

import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from core import grade, ledger
from core.files import encoded, freeze, read, sha

from calibration import options
from calibration import source as synthetic
from dispatch_reviews import STOP
from history import HERE, STORE, recover
from replay import GEN, invoke
from review import RULES, parse, queue


def rate(tag, source, choices):
    req = {
        "model": GEN["model"],
        "stream": True,
        "stream_options": {"include_usage": True},
        "store": False,
        "reasoning_effort": "medium",
        "max_completion_tokens": 16384,
        "messages": [
            {"role": "system", "content": RULES},
            {
                "role": "user",
                "content": json.dumps(
                    {"source": source, "candidates": [x for _, x in choices]},
                    ensure_ascii=False,
                ),
            },
        ],
    }
    before = HERE / "calls/audit-medium" / tag / "receipt.json"
    if sha(encoded(req["messages"])) != read(before)["messages"]:
        raise RuntimeError("check reader input")
    text, r = invoke("cross", tag, GEN, req)
    if not r["valid"] or r["stop"] != "stop":
        return None
    return parse(text, source, choices)


def calibrate(i):
    name = f"fixture{i}"
    r = rate(name, synthetic, options if not i else options[::-1])
    assert r["faithful"]["commit"] == r["faithful"]["state"] == 2
    assert not r["faithful"]["error"] and r["false"]["error"] == 2
    assert not r["empty"]["goal"] and not r["empty"]["state"]
    freeze(HERE / "checks" / f"cross-{i}.json", r)


def one(t):
    tag, row, idx = t
    if time.time() >= STOP or grade.quota(GEN).paused():
        return
    state = recover(row)
    source = "\n".join(
        m["content"]
        if isinstance(m["content"], str)
        else "".join(b["text"] for b in m["content"])
        for m in state["request"]["messages"]
    )
    pair = read(HERE / "pairs" / f"{idx:02}.json")
    assert (pair["key"], pair["cut"], pair["input"]) == (
        row["key"],
        row["cut"],
        state["input"],
    )
    candidates = []
    for m in ("kd", "gen"):
        rec = pair["results"][m]
        text = read(STORE / "pairs" / f"{idx:02}-{m}.json")["text"]
        assert sha(text.encode()) == rec["hash"]
        candidates.append((m, text if rec["stop"] == "stop" else ""))
    if bool(idx % 2) != tag.endswith("b"):
        candidates.reverse()
    result = rate(tag, source, candidates)
    freeze(
        HERE / "cross" / (tag + ".json"),
        {
            "key": row["key"],
            "cut": row["cut"],
            "input": state["input"],
            "order": [k for k, _ in candidates],
            "ratings": result,
        },
    )


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(HERE / "cross"), ThreadPoolExecutor(2) as pool:
        if "control" in sys.argv:
            list(pool.map(calibrate, (0, 1)))
            sys.exit(0)
        assert all((HERE / "checks" / f"cross-{i}.json").exists() for i in (0, 1))
        while time.time() < STOP and not grade.quota(GEN).paused():
            todo = [
                t
                for t in queue("pairs")
                if not (HERE / "calls/cross" / t[0] / "receipt.json").exists()
            ]
            if not todo:
                break
            pending = {
                pool.submit(one, t): t[0]
                for t in todo
                if (HERE / "calls/audit-medium" / t[0] / "receipt.json").exists()
            }
            if not pending:
                time.sleep(60)
            for f in as_completed(pending):
                try:
                    f.result()
                except Exception as e:
                    print(
                        pending[f],
                        type(e).__name__,
                        [
                            (x.name, x.lineno)
                            for x in traceback.extract_tb(e.__traceback__)[-3:]
                        ],
                        flush=True,
                    )
            if any(
                f.exception()
                and not (HERE / "calls/cross" / name / "result.json").exists()
                for f, name in pending.items()
            ):
                raise RuntimeError("check input or verdict")
