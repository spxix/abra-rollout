"""Seal the per-sample replay evidence, including original decisions with unchanged submissions."""

from delta import *
import redeliver as rd
from collections import Counter


def main(*, publish=True):
    setup()
    start = time.time()

    def ready():
        for k in ALL:
            for n in range(1, 11):
                p = BASE / "screen" / k / post.VERSION / str(n) / "export.json"
                if not p.is_file() or (
                    read(p)["rows"]
                    and not (BASE / "measured" / f"{k}-{n}.parquet.json").is_file()
                ):
                    return False
        return True

    while not ready():
        if time.time() - start > 1800:
            raise TimeoutError()
        time.sleep(2)
    result = []
    calls = Counter()
    usage = Counter()
    for n, b, s, old, meta in records("orbit"):
        h = old["sample_sha256"]
        row = read(BASE / "decisions/orbit" / (h + ".json"))
        require(
            row["evidence"]["prior"] == sha(encoded(old))
            and row["archive_sha256"] == old["archive_sha256"]
        )
        result.append(
            dict(
                batch=n,
                sample_sha256=h,
                prior=old["result"],
                result=row["result"],
                selected=row["selected"],
                sha256=sha(encoded(row)),
                evidence=row["evidence"],
            )
        )
        if "judge" not in row["evidence"]:
            require(row["evidence"]["unchanged"] and old["result"] == row["result"])
            continue
        folder = BASE / "judge" / h
        for f in folder.glob("*.json"):
            x = read(f)
            calls[x.get("finish", "error")] += 1
            for key in ("completion_tokens", "prompt_tokens"):
                usage[key] += x.get("usage", {}).get(key, 0)
    require(len(result) == 255 and sum("judge" in x["evidence"] for x in result) == 254)
    freeze(OUT / "orbit-scores.json", result)
    reviews = Counter()
    for f in (BASE / "screen").glob("**/attempts/*.end"):
        x = read(f)
        reviews[str(x["status"])] += 1
        for key in ("completion_tokens", "prompt_tokens"):
            reviews[key] += x.get(key, 0)
    from training.review import metrics

    records_ = [
        (a / 1e9, b / 1e9, "ok")
        for i, archived, a, b in map(
            json.loads, (BASE / "judge-slots/usage.jsonl").read_bytes().splitlines()
        )
        if archived and 0 <= i < 128 and 0 < a < b
    ]
    require(len(records_) == 254)
    freeze(
        OUT / "usage.json",
        dict(
            teacher=0,
            orbit=254,
            judgments=calls,
            judge_tokens=usage,
            review=reviews,
            slots=metrics(records_),
            model=rd.MODEL,
            source=rd.REV,
        ),
    )
    print("all incremental decisions sealed", calls, reviews, flush=True)
    if publish:
        rd.main()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        failure(e)
        sys.exit(1)
