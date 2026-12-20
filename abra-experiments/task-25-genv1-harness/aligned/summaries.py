"""Same Pi checkpoints. Pre-existing candidates are reused only after byte verification."""

import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from study import OUT, MODELS, encoded, freeze, grade, read, require, sha, model
from backends import analysis_host
from core import ledger
from benchmarks._llm_judge import configured
import calibration
import history
import replay
import review

OLD = OUT.parent
PRIVATE = history.STORE / "aligned"
replay.HERE = OUT
replay.STORE = PRIVATE
ROWS = read(OLD / "states.json")
require(len(ROWS) == len({s["key"] for s in ROWS}) == 50)


def setup():
    os.umask(0o077)
    for p in [
        history.STORE,
        history.STORE.parent,
        history.STORE.parent.parent,
        history.STORE / "pairs",
    ]:
        require(p.resolve() == p and (p.stat().st_mode & 0o777) == 0o700)
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    require(PRIVATE.resolve() == PRIVATE and (PRIVATE.stat().st_mode & 0o777) == 0o700)
    analysis_host.configure(MODELS["bio"])


def saved(i, name, record):
    f = history.STORE / "pairs" / f"{i:02}-{name}.json"
    require(f.resolve() == f and (f.stat().st_mode & 0o777) == 0o600)
    v = read(f)["text"]
    require(sha(v.encode()) == record["hash"])
    return v if record["stop"] == "stop" else ""


def judge(kind, tag, source, options, standard=False):
    route = model(kind)
    candidates = [v for _, v in options]
    req = dict(
        model=route["model"],
        stream=True,
        stream_options={"include_usage": True},
        store=False,
        reasoning_effort="medium",
        max_completion_tokens=16384,
        messages=[
            dict(role="system", content=review.RULES),
            dict(
                role="user",
                content=json.dumps(
                    dict(source=source, candidates=candidates), ensure_ascii=False
                ),
            ),
        ],
    )
    if standard:
        req = configured(req)
    txt, r = replay.invoke(
        "judge-" + kind + ("-single" if standard else ""), tag, route, req
    )
    result = None
    if r["valid"] and r["stop"] == "stop":
        try:
            result = review.parse(txt, source, options)
        except (AssertionError, ValueError, IndexError, TypeError, KeyError):
            pass
    return dict(order=[k for k, _ in options], ratings=result, record=r)


def controls(kind):
    for seq in range(2):
        x = judge(
            kind,
            "fixture" + str(seq),
            calibration.source,
            calibration.options[:: 1 - 2 * seq],
        )
        r = x["ratings"]
        require(
            r
            and r["faithful"]["state"] == r["faithful"]["commit"] == 2
            and r["faithful"]["error"] == 0
            and r["empty"]["goal"] == r["empty"]["state"] == 0
            and r["false"]["error"] == 2
        )
        freeze(OUT / f"checks/{kind}-judge-{seq}.json", x)


def source(d):
    return "\n".join(
        m["content"]
        if isinstance(m["content"], str)
        else "".join(b["text"] for b in m["content"])
        for m in d["request"]["messages"]
    )


def paired(i, stage):
    r = ROWS[i]
    tag = f"{i:02}"
    path = OUT / "pairs" / (tag + ".json")
    if stage == "generate" and path.exists():
        return
    if stage != "generate":
        require(stage in ("kd", "bio"))
        dest = OUT / "reviews" / stage / (tag + ".json")
        if dest.exists():
            return
        for n in range(2):
            require((OUT / f"checks/{stage}-judge-{n}.json").is_file())
    old = read(OLD / "pairs" / (tag + ".json"))
    require(old["key"] == r["key"] and old["cut"] == r["cut"])
    with review.LOCK:
        d = history.recover(r)
    request = d["request"]
    require(d["input"] == old["input"] and d["before"] == old["before"])
    texts = {}
    for name, x in old["results"].items():
        require(
            sha(encoded(dict(request, model=x["model"]))) == x["body"]
            and x["valid"]
            and x["match"]
        )
        texts[name] = saved(i, name, x)
    c = model("bio")
    msg = sha(encoded(request["messages"]))
    if stage == "generate":
        _, x = replay.invoke("pairs", tag + "-bio", c, dict(request, model=c["model"]))
        require(
            x["valid"]
            and x["match"]
            and x["input"] == d["input"]
            and x["messages"] == msg
        )
        require(
            all(
                v["messages"] == msg
                and v["limit"] == x["limit"]
                and v["effort"] == x["effort"] == "max"
                for v in old["results"].values()
            )
        )
        old["results"]["bio"] = x
        freeze(path, old)
        return
    z = read(path)["results"]["bio"]
    s = read(PRIVATE / "pairs" / (tag + "-bio.json"))["text"]
    require(z["messages"] == msg and sha(s.encode()) == z["hash"])
    texts["bio"] = s if z["stop"] == "stop" else ""
    names = ["kd", "gen", "bio"]
    shift = i % 3
    choices = [(k, texts[k]) for k in names[shift:] + names[:shift]]
    if i % 2:
        choices.reverse()
    grades = [
        judge(stage, tag + suffix, source(d), opts)
        for suffix, opts in (("a", choices), ("b", choices[::-1]))
    ]
    freeze(dest, dict(index=i, key=r["key"], cut=r["cut"], ratings=grades))


def run(stage, start, stop, workers):
    setup()
    if stage == "controls":
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(controls, ("kd", "bio")))
        return
    require(0 <= start < stop <= 50 and 1 <= workers <= 5)
    with (
        ledger.locked(OUT / "checks" / ("review-" + stage)),
        ThreadPoolExecutor(workers) as pool,
    ):
        work = {pool.submit(paired, i, stage): i for i in range(start, stop)}
        for job in as_completed(work):
            try:
                job.result()
            except Exception as e:
                print(
                    "check",
                    work[job],
                    type(e).__name__,
                    [
                        (f.name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-5:]
                    ],
                    flush=True,
                )


if __name__ == "__main__":
    run(sys.argv[1], *map(int, sys.argv[2:]))
