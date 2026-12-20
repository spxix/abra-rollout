"""Bind each observed Pi handoff and project pre/post actions using Task-21 definitions."""

import json
import subprocess
import sys
from study import OUT, PEER, MODELS, cohort, freeze, read, require, sha
from backends import analysis_host
import after
import history
import continuation


def reconstruct(row, cut):
    events = history.remote(history.EXTRACT, [row, cut["seq"]])
    p = subprocess.run(
        ["node", str(OUT.parent / "reconstruct.mjs"), str(history.PI)],
        input=json.dumps(events, ensure_ascii=False).encode(),
        capture_output=True,
    )
    require(p.returncode == 0)
    x = json.loads(p.stdout)
    require(
        sha(x["observed"].strip().encode()) == cut["hash"]
        and x["before"] == cut["before"]
        and x["input"] == cut["input"]
    )
    require(x["request"]["max_completion_tokens"] == (8192 if x["split"] else 13107))
    require(x["request"]["reasoning_effort"] == "max")
    return x


def scan(data):
    out = []
    for i in range(0, len(data), 5):
        part = data[i : i + 5]
        for row, v in zip(part, after.inspect(part), strict=True):
            require(row["archive"] == v["archive"] and len(v["cuts"]) == row["compact"])
            for cut in v["cuts"]:
                x = reconstruct(row, cut)
                cut["message_hash"] = sha(
                    json.dumps(
                        x["request"]["messages"],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode()
                )
                cut["split_request"] = x["split"]
                cut["limit"] = x["request"]["max_completion_tokens"]
            out.append(dict(row, **v))
    return out


def run(test):
    analysis_host.configure(MODELS["bio"])
    after.MAIN = PEER if test else cohort("pi-bio")[0]
    if test:
        one = next(
            v for v in after.input_rows() if v["unit"] == "deepswe" and v["compact"]
        )
        print("Task-23 calibration", len(scan([one])[0]["cuts"]))
        return
    partial = "--partial" in sys.argv
    available = {}
    inputs = {}
    for folder, c in [cohort("pi-bio"), continuation.cohort("pi-bio")]:
        if not (folder / "manifest.sha256").is_file():
            continue
        after.MAIN = folder
        for row in after.input_rows():
            require(row["archive"] not in inputs)
            inputs[row["archive"]] = row
        for p in c.glob("audited/*.json"):
            item = read(p)
            require(item["archive"] not in available)
            available[item["archive"]] = item
    if partial:
        rows = list(available.values())
    else:
        rows = read(OUT / "results/pi-bio.json")
        require(len(inputs) == len(rows) == len(available) == 113)
        require(all(available[row["archive"]] == row for row in rows))
    todo = [inputs[r["archive"]] for r in rows]
    out = []
    for r, d in zip(rows, todo, strict=True):
        require(
            r["identity"] == d["identity"]
            and r["archive"] == d["archive"]
            and r["compact"] == d["compact"]
        )
        d.update({k: r[k] for k in ("key", "case", "sample", "score", "term", "label")})
        f = OUT / "checks/pi" / f"{r['archive']}.json"
        if not f.is_file():
            freeze(f, scan([d])[0])
        v = read(f)
        require(v["identity"] == d["identity"] and v["sources"] == d["sources"])
        out.append(v)
    if not partial:
        freeze(OUT / "results/pi-checkpoints.json", out)
    print("certified", len(out), sum(len(r["cuts"]) for r in out))


if __name__ == "__main__":
    run("--test" in sys.argv)
