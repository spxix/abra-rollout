"""Apply the approved fixed judge protocol to the original answers under a separate ledger."""

import concurrent.futures, datetime, fcntl, json, os, subprocess, sys
from compare import D, P, read, require, digest

ROOT = D.parents[1]
sys.path[:0] = [str(ROOT / "general-eval"), str(ROOT / "examples/deepseek")]
from benchmarks import knowledge
from math_cases import freeze, encoded, sha
from scoring import verdict
from quota import Quota, exhausted
import service

B = "hle_diamond"
OUT = D / "hle-fixed"
j = read(D / "schedule.json")["judge"]
provider = service.model_config(j["service"], j["model"], specs=D / "models.json")[
    "providers"
][j["service"]]
quota = Quota(P.parent / "evaluation-quota", read(D / "config.json")["quota"], provider)


def args(cid):
    f = P / "answers" / (cid + ".json")
    require(digest(f) == f.with_suffix(".sha256").read_text())
    ref = P / "references" / f.name
    require(digest(ref) == manifest[cid]["reference"])
    return read(f), read(ref)


def review():
    changed = {}
    unchanged = 0
    for folder in sorted((P / "judge").glob("hle-diamond-*")):
        cid = folder.name
        record, ref = args(cid)
        body = knowledge.judge_payload(B, ref, record["archive"]["answer"], j["model"])
        require(body["max_completion_tokens"] == 4096)
        small = sha(encoded(body))
        large = sha(encoded(dict(body, max_completion_tokens=32768)))
        budgets = []
        for i in range(len(list(folder.glob("*.request")))):
            key = (folder / f"{i}.request").read_text()
            require(key in (small, large))
            budgets.append(4096 if key == small else 32768)
        first = read(folder / "0.json")
        require(first["model"] == j["model"] and budgets[0] == 4096)
        score = D / "scores" / (cid + ".json")
        if 32768 not in budgets:
            require(
                budgets == [4096]
                and verdict(B, first["content"])["label"] == read(score)["reason"]
            )
            unchanged += 1
            continue
        require(
            first["finish"] == "length" and budgets[1:] == [32768] * (len(budgets) - 1)
        )
        target = P / "hle-fixed" / cid
        for n in ("0.request", "0.json"):
            freeze(target / n, (folder / n).read_bytes())
        changed[cid] = dict(
            old_budgets=budgets,
            first_request=small,
            first_result=digest(folder / "0.json"),
            old=read(score)["reason"] if score.exists() else "unresolved",
        )
    require(unchanged == 973 and len(changed) == 23)
    freeze(
        OUT / "ledger.json", encoded(dict(reused_verdicts=unchanged, affected=changed))
    )
    return changed


def process(cid):
    path = OUT / "scores" / (cid + ".json")
    if path.exists():
        return
    record, ref = args(cid)
    identity = record["identity"]
    old = D / "scores" / path.name
    if old.exists():
        base = read(old)
    else:
        status = json.loads(
            subprocess.check_output(
                ["abra", "status", identity["run_id"], "--json"],
                stderr=subprocess.DEVNULL,
                timeout=90,
            )
        )
        (row,) = [x for x in status["result"] if x["id"] == cid]
        require(
            row["sessionId"] == identity["session_id"]
            and row["taskId"] == identity["task_id"]
        )
        stats = row["stats"]["model"]
        a = record["archive"]
        base = dict(
            **identity,
            sha256=digest(P / "answers" / path.name),
            input_tokens=stats["inputTokens"],
            output_tokens=stats["outputTokens"],
            stop=a["stop"],
            requests=a["requests"],
            replay_checks=a["replay_checks"],
            images=a["images"],
        )
    require(all(base[k] == v for k, v in identity.items()))
    folder = P / "hle-fixed" / cid

    def stop(message):
        if exhausted(message):
            quota.stop(identity["run_id"], "judge")

    result = knowledge.judge(
        folder,
        B,
        ref,
        record["archive"]["answer"],
        j["model"],
        provider,
        quota.paused,
        stop,
    )
    attempts = []
    for i in range(len(list(folder.glob("*.request")))):
        require((folder / f"{i}.request").read_text() == ledger[cid]["first_request"])
        f = folder / f"{i}.json"
        v = read(f)
        attempts.append(
            dict(
                sha256=digest(f),
                finish=v.get("finish"),
                http=v.get("http"),
                reused=i == 0,
            )
        )
    require(1 <= len(attempts) <= 3)
    freeze(
        path,
        encoded(
            dict(
                base,
                score=result["score"],
                reason=result["label"],
                judge_attempts=attempts,
                graded=datetime.datetime.now(datetime.UTC).isoformat(),
            )
        ),
    )
    print(cid, result["label"], len(attempts), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    manifest = read(P / (B + ".json"))
    with (D / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = review()
        process(next(iter(ledger)))
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            jobs = {cid: pool.submit(process, cid) for cid in ledger}
            for cid, job in jobs.items():
                if job.exception():
                    print(cid, type(job.exception()).__name__)
        require(all((OUT / "scores" / (i + ".json")).exists() for i in ledger))
        freeze(
            OUT / "complete.json",
            encoded(
                dict(
                    ledger=digest(OUT / "ledger.json"),
                    scores={i: digest(OUT / "scores" / (i + ".json")) for i in ledger},
                )
            ),
        )
