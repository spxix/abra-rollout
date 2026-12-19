"""Owner-bound Pi history extraction. Only projected entry data crosses a private pipe."""

import os, sys, json, gzip, shlex, subprocess, random
from pathlib import Path
from collections import Counter
from probe import GEN, HERE
from backends import analysis_host
from core.files import read, sha, encoded, freeze

T22 = HERE.parent / "task-22-genv1-compact"
T21 = HERE.parent / "task-21-genv1-regression"
PI = HERE.parents[2] / ".codex/worktrees/task-13-omni/AbraNext"
ARMS = ["genv1", "200k", "380k", "high", "medium"]
STORE = HERE.parents[1] / ".data/processed/task-25-genv1-harness"
HOST = analysis_host.sessions(GEN)


def cases(name):
    rows = [
        r
        for r in read(T22 / "derived" / name / "samples.json")
        if r["unit"] == "deepswe"
    ]
    assert len(rows) == len({r["key"] for r in rows}) == 113
    assert (
        sum(r["compact"] for r in rows) == read(T22 / ("cuts-" + name + ".json"))["n"]
    )
    return rows


def sample():
    rng = random.Random(2501091)
    used = set()
    rows = []
    for later in (True, False):
        for arm in ARMS:
            for score in (0, 1):
                pool = [
                    r
                    for r in cases(arm)
                    if r["key"] not in used
                    and r["compact"] > int(later)
                    and r["score"] == score
                ]
                for r in rng.sample(pool, 2 if later else 3):
                    used.add(r["key"])
                    n = rng.randint(2, r["compact"]) if later else 1
                    rows.append(
                        dict(
                            arm=arm,
                            key=r["key"],
                            case=r["case"],
                            sample=r["sample"],
                            cut=n,
                            score=score,
                            identity=r["identity"],
                            before=r["before"][n - 1],
                            archive=r["archive"],
                        )
                    )
    assert len(used) == len(rows) == 50
    rng.shuffle(rows)
    freeze(HERE / "states.json", rows)
    return rows


def remote(code, data):
    source = (
        'import json,sys,gzip\n__file__="history.py"\n'
        + (T21 / "behavior.py").read_text().split("def run(data):")[0]
        + "\n"
        + "\n"
    )
    source += (
        "def visible(m):"
        + (T21 / "behavior.py")
        .read_text()
        .split("def visible(m):")[1]
        .split("def callspec")[0]
    )
    source += (
        "def load(root, r):"
        + (T21 / "traces.py")
        .read_text()
        .split("def load(root, r):")[1]
        .split("def boxed")[0]
    )
    source += code
    return json.loads(
        gzip.decompress(
            analysis_host.ssh(
                "nice -n 8 python3 -B -c " + shlex.quote(source), encoded([HOST, data])
            )
        )
    )


EXTRACT = """
root,(row,k)=json.load(sys.stdin)
events=load(root,row)[0]
out=[]
for e in events[1:]:
    e=dict(e)
    if e['type']=='custom':e.pop('data',None)
    if e.get('message',{}).get('role')=='toolResult':
        e['message'].pop('details',None)
    out.append(e)
    if e['type']=='compaction':
        k-=1
        if not k:break
need(k==0)
sys.stdout.buffer.write(gzip.compress(json.dumps(dict(entries=out,index=len(out)-1),ensure_ascii=False).encode(),2))
"""


def recover(rec):
    r = next(r for r in cases(rec["arm"]) if r["key"] == rec["key"])
    assert rec["identity"] == r["identity"] and rec["archive"] == r["archive"]
    raw = remote(EXTRACT, [r, rec["cut"]])
    p = subprocess.run(
        ["node", str(HERE / "reconstruct.mjs"), str(PI)],
        input=json.dumps(raw, ensure_ascii=False).encode(),
        capture_output=True,
    )
    if p.returncode:
        import re

        raise ValueError(
            "projection mismatch", re.findall(rb"reconstruct.mjs:(\d+)", p.stderr)
        )
    d = json.loads(p.stdout)
    assert d["request"]["reasoning_effort"] == "max"
    return d


if __name__ == "__main__":
    os.umask(0o077)
    for i, row in enumerate(sample()[:2]):
        d = recover(row)
        print(
            i,
            row["arm"],
            row["cut"],
            list(d["request"]),
            d["input"],
            len(d["observed"]),
        )
