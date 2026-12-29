"""Read the complete account and recheck nonterminal UUIDs before allocation."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from sources import HERE, OUT, ROOT, save, read
from backends import abra, mirror, platform
from core import inventory
from core.dispatch import TERMINAL
import datetime as dt


def census():
    c = read(ROOT / "general-rollout/configs/config.json")
    c["revision"] = abra.cli("profile", "--json")["revision"]
    cleared = {k: len(v) for k, v in abra.preflight(c).items()}
    head = platform.get("runs")["runs"][0]["runId"]
    active = inventory.scan()
    with ThreadPoolExecutor(4) as pool:
        states = list(
            pool.map(lambda x: platform.get(platform.run_path(x["runId"])), active)
        )
    print("live", len(active))
    for x in states[:1]:
        print(list(x), list((x.get("result") or [{}])[0]))
    summaries = []
    for run, x in zip(active, states, strict=True):
        abra.require(run["runId"] == x["runId"])
        cases = Counter(i.get("state") for i in x.get("result") or [])
        summaries.append(
            dict(
                run=run["runId"],
                start=str(run["startedAt"]),
                status=x["status"],
                cases=cases,
                cleanup=(x.get("cleanup") or {}).get("state"),
                concurrency=x.get("concurrency"),
            )
        )
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    fc = mirror.snapshot([])
    save(
        OUT / ("account-" + stamp + ".json"),
        dict(
            head=head,
            revision=c["revision"],
            cleared=cleared,
            runs=summaries,
            at=stamp,
            fc=len(fc["sandboxes"]),
        ),
    )
    print(
        "snapshot",
        stamp,
        cleared,
        len(fc["sandboxes"]),
        Counter(
            (
                s["start"][:10],
                s["status"],
                str(s["cases"]),
                s["cleanup"],
                s["concurrency"],
            )
            for s in summaries
        ),
    )


if __name__ == "__main__":
    census()
