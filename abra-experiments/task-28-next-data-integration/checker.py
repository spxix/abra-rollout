"""CodeContests+ HQ. Use the same complete tests and special judge for controls and pilots."""

import gzip, json, os
from admit import HERE, RAW, DATA, sha, encoded, read, require, freeze, write
from probe import verify
from benchmarks import deepcoder
from backends.fc import api
from contests import extract


def control():
    row = json.loads(
        next(
            i
            for n, i in enumerate((DATA / "prepared/contests/rows.bin").open("rb"))
            if n == 1
        )
    )
    ref = row["reference"]
    key = sha(encoded(ref))
    path = DATA / "prepared/contests/control" / (key + ".gz")
    if not path.exists():
        path = extract(row, True)
    d = json.loads(gzip.decompress(path.read_bytes()))
    require(sha(d["checker"].encode()) == ref["checker_sha256"])
    positive = d.pop("correct_submissions")
    negative = d.pop("incorrect_submissions")
    blob = gzip.compress(
        json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0
    )
    target = DATA / "prepared/contests/tests" / (key + ".gz")
    write(target, blob)
    freeze(
        target.with_suffix(".json"),
        dict(shard=ref["shard"], row=ref["row"], sha256=sha(blob)),
    )
    s = read(HERE / "checks/images/contests.bound.json")["image"]
    env = deepcoder.verification_env(None, "control", {})
    env.update(image=api.REGISTRY + "/" + s["repo"] + "@" + s["digest"], cwd="/tmp")
    files = {
        "runner.py": (
            HERE.parents[1] / "general-rollout/benchmarks/contests/runner.py"
        ).read_bytes(),
        "testlib.h": (RAW / "contests/testlib.h").read_bytes(),
    }
    hashes = {k: sha(v) for k, v in files.items()}
    require(
        hashes["testlib.h"] == read(HERE / "sources/contests/testlib.json")["sha256"]
    )
    d["programs"] = [positive, negative, "int main(){return 0;}", "", "invalid cpp"]
    files["input.gz"] = gzip.compress(encoded(d), mtime=0)
    tag = "checker-" + sha(encoded({k: sha(v) for k, v in files.items()}))[:12]
    result = verify(tag, files, env=env, lane=3)
    print(result, flush=True)
    require(
        [x["score"] for x in result] == [1, 0, 0, 0, 0]
        and result[0]["passed"] == len(d["test_cases"])
        and result[2]["label"] == "wrong"
    )
    freeze(
        HERE / "checks/contests.controls.json",
        dict(
            sha256=read(HERE / "checks/contests.json")["sha256"],
            image=s,
            files=hashes,
            controls=result,
            probe=tag,
            case=sha(row["id"].encode()),
            fixture=sha(blob),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    control()
