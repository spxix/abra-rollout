"""Check paired requests and accept one planned pilot before expanding the same ledger."""

import os
import time

from backends import analysis_host
from budget import (
    AFTER,
    BASE,
    BEFORE,
    CHECKS,
    MAIN,
    ORIGINAL,
    ROOT,
    abra,
    align,
    freeze,
    ledger,
    read,
    require,
    sha,
    wire,
)
from core import allocation, inventory, replay


def paired_request(s):
    old, new = [read(folder / s.path / "answer.json") for folder in (BASE, MAIN)]
    require(old["sample"] == new["sample"] == vars(s))
    before, after = old["identity"], new["identity"]
    require(all(before[k] != after[k] for k in ("session", "run", "task")))
    a0, q0, r0 = wire(
        BASE, s, before["run"], old["artifacts"]["archive_sha256"], BEFORE
    )
    a1, q1, r1 = wire(MAIN, s, after["run"], new["artifacts"]["archive_sha256"], AFTER)
    require(a0["users"] == a1["users"] and a0["images"] == a1["images"])
    require(
        q0["context"] == q1["context"] and r0["prompt_tokens"] == r1["prompt_tokens"]
    )
    require(r0["finish_reason"] == "length" and r0["completion_tokens"] == BEFORE)
    require(
        q1
        == dict(
            q0,
            output_limit=AFTER,
            params=dict(
                q0["params"],
                max_completion_tokens=q1["params"]["max_completion_tokens"],
            ),
        )
    )
    finish = r1["finish_reason"]
    require(
        finish
        == a1["receipt"]["stop_reason"]
        == a1["assistants"][0]["stopReason"]
        == new["termination"]
    )
    require(
        finish in ("length", "stop")
        and (finish != "length" or r1["completion_tokens"] == AFTER)
    )
    require(new["artifacts"]["source"]["verified"] and not a1["ready_conflict"])
    return dict(
        case=sha(s.case.encode()),
        sample=s.index,
        original=before,
        identity=after,
        input=r1["prompt_tokens"],
        request=AFTER,
        output=r1["completion_tokens"],
        finish=finish,
        http=a1["http_attempts"][-1]["status"],
        ready=a1["ready_matches"],
        context_sha256=q1["context"],
        archive_sha256=new["artifacts"]["archive_sha256"],
    )


def pilot():
    from core import campaign

    c = read(MAIN / "config.json")
    analysis_host.configure(c)
    rows = ledger.manifest(MAIN, campaign.BASE)
    require(len(rows) == 543 and not (CHECKS / "pilot.json").exists())
    while True:
        status = read(MAIN / "status.json")
        require(
            not any(
                status[k]
                for k in ("quota_paused", "judge_paused", "holds", "quarantined")
            )
        )
        n = status["scored"]
        if (
            n
            and not status["reserved_runs"]
            and not status["reserved"]
            and not status["unknown"]
        ):
            break
        time.sleep(10)
    require(0 < n <= 3 and len(list(MAIN.glob("runs/*/receipt.json"))) == n)
    checks = []
    for s in list(rows)[:n]:
        p = paired_request(s)
        record = read(MAIN / s.path / "score.json")
        result = replay.recorded_score(MAIN, s, rows[s])
        require(record["sample"] == vars(s) and record["result"] == result)
        require(
            record["answer_sha256"] == sha((MAIN / s.path / "answer.json").read_bytes())
        )
        require((result.get("label") == "length") == (p["finish"] == "length"))
        folder = MAIN / "runs" / p["identity"]["run"]
        receipt = read(folder / "receipt.json")
        require(
            (folder / "settled.json").exists()
            and receipt["endpoint_sha256"] == read(BASE / "answer-endpoint.sha256")
        )
        require(len(receipt["ids"]) == 1)
        checks.append(dict(**p, score=result["score"], replayed=True))
    if not any(v["finish"] == "length" and v["output"] == AFTER for v in checks):
        print(
            "Normal end before cap. Keep the recorded score and check the next scheduled case.",
            flush=True,
        )
        return
    align()
    clear = abra.preflight(c)
    require(
        {k: len(v) for k, v in clear.items()}
        == read(ROOT / "preflight.json")["cleared"]
    )
    require(not inventory.scan())
    require(not (MAIN / "pause-controller").exists())
    require(read(ROOT / "allocation.json")[MAIN.name]["target"]["slots"] == 0)
    freeze(
        CHECKS / "pilot.json",
        dict(
            accepted=abra.now(),
            samples=checks,
            matched_request_except_limit=True,
            endpoint_sha256=read(MAIN / "answer-endpoint.sha256"),
            outside_active=0,
            limits=ORIGINAL["limits"],
        ),
    )
    allocation.grant(ROOT, {MAIN.name: ORIGINAL["limits"]})
    print(abra.now(), "pilot accepted, full capacity granted", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(CHECKS / "pilot"):
        pilot()
