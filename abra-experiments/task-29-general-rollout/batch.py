"""Prepare only the current collection batch, reusing the approved Task-28 selector."""

import os, sys, traceback
from pathlib import Path
from collections import Counter

import available
from backends.abra import require
from core import campaign, assets, ledger
from core.files import read, freeze, sha, encoded

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
PRIVATE = WORK / ".data/processed" / HERE.name
T28 = available.HERE
T16 = HERE.with_name("task-16-general-rollout")
PIN = T28 / "gateway/history.json"
HARNESS = WORK.parent / ".codex/worktrees" / T28.name / "AbraNext"
FIRST = dict(
    sand_math=38,
    mathconstruct=118,
    geometry=104,
    mechanics=78,
    phys=51,
    scienceworld=51,
    finqa=49,
    tatqa=48,
    hotpot=35,
    orbit=28,
    contests=30,
    bigcode=35,
    kodcode=35,
    collie=74,
    multi_if=41,
    sequor=5,
    swe_gym=14,
    smith=16,
    feature=10,
    lego=34,
    nemotron=34,
    openthoughts=22,
    appworld=9,
    office_rl=23,
    sheetcopilot=18,
)
PILOTS = dict(text="collie", vision="geometry", tool="finqa", dialogue="multi_if")


def root_for(n):
    require(1 <= n <= 10)
    return HERE / f"t29-b{n:02}"


def config(root, draw):
    old = read(T16 / "t16-b05/checks/config.json")
    teacher = old["teachers"]["gemini"]["provider"]
    judge = read(T28 / "pilots/t28-collie/pilot.json")["judge"]
    judge["shared_workers"] = 16
    require(
        teacher["quota"] == "gemini-4-carbon-infron"
        and judge["service"] == "ds_flash_1214_gateway"
    )
    counts = draw["counts"].copy()
    groups, grants, shards = {}, {}, []

    def add(tag, units, weight=1, verification=0, judges=0, **kwargs):
        key = root.name + "-" + tag
        grants[key] = dict(
            weight=weight, verification_slots=verification, judge_workers=judges
        )
        shards.append(dict(name=key, units=units, **kwargs))
        return key

    for group, k in PILOTS.items():
        require(counts[k] > 3)
        groups[group] = [
            add(
                f"{group}-{i}",
                [k],
                take=1,
                require_tool=group == "tool",
                require_thinking=True,
            )
            for i in range(1, 4)
        ]
        counts[k] -= 3
    for tag, gate, units, weight, v, j in [
        ("plain", "text", "sand_math collie", 3, 0, 0),
        ("construct", "text", "mathconstruct", 5, 5, 0),
        ("code", "text", "bigcode kodcode", 3, 2, 0),
        ("contests", "text", "contests", 2, 1, 0),
        ("vision", "vision", "geometry phys", 5, 0, 8),
        ("dialogue", "dialogue", "multi_if sequor", 2, 0, 3),
        ("retrieval", "tool", "finqa tatqa hotpot orbit", 6, 0, 5),
        ("science", "tool", "mechanics scienceworld", 6, 0, 0),
        ("terminal", "tool", "lego nemotron openthoughts", 7, 0, 0),
        ("office", "tool", "appworld office_rl sheetcopilot", 4, 2, 0),
        ("gym", "tool", "swe_gym", 3, 2, 0),
        ("smith", "tool", "smith", 3, 2, 0),
        ("feature", "tool", "feature", 3, 2, 0),
    ]:
        active = [u for u in units.split() if counts.get(u)]
        if active:
            add(tag, active, weight, v, j, pilot=groups[gate])
    cfg = dict(
        purpose="collection",
        name=root.name,
        commit=read(PIN)["commit"],
        index_sha256=draw["index_sha256"],
        order=list(counts),
        training=list(counts),
        teachers=dict(gemini=dict(provider=teacher, batches=shards)),
        control="gemini",
        judge=judge,
        limits={k: v for k, v in old["limits"].items() if k != "tool_slots"},
        scoring=dict(require_complete=True),
        solve_timeout_sec=10800,
        scheduler=dict(calibration=groups, grants=grants, steps=[16, 32, 64, 96, 128]),
    )
    return cfg


def draw_batch(n, take):
    root = root_for(n)
    require(
        sum(take.values()) == 1000
        and set(take) == set(FIRST)
        and all(v >= 0 for v in take.values())
    )
    path = PRIVATE / root.name / "index.json"
    proof = root / "checks/draw.json"
    with ledger.locked(PRIVATE / root.name):
        if not proof.exists():
            available.ready(
                [f"{k}={take[k]}" for k in FIRST if take[k]], output=(path, proof)
            )
        index, draw = read(path), read(proof)
        require(
            path.stat().st_mode & 0o777 == 0o600
            and path.parent.stat().st_mode & 0o777 == 0o700
        )
        require(draw["index_sha256"] == sha(encoded(index)) == sha(path.read_bytes()))
        require(
            Counter(r["item"] for r in index["rows"])
            == draw["counts"]
            == {k: v for k, v in take.items() if v}
        )
        require(sum(draw["formal_reservations"].values()) == (n - 1) * 1000)
        assets.check_index(index)
        cfg = config(root, draw)
        shards = campaign.plan(cfg, index)
        require(
            sum(len(u["ids"]) for sh in shards.values() for u in sh["units"].values())
            == 1000
        )
        freeze(root / "checks/config.json", cfg)
        print(
            root.name,
            len(draw["counts"]),
            draw["total"],
            len(shards),
            draw["index_sha256"],
            flush=True,
        )
    return root, path


def fixtures(index):
    from benchmarks import contests

    wanted = {r["id"] for r in read(index)["rows"] if r["item"] == "contests"}
    if not wanted:
        return
    from benchmarks import adapter

    _, lock, _ = adapter("contests", assets.binding("contests"))
    count = 0
    for _ in contests.prepare(None, lock, wanted):
        count += 1
        print("fixtures", count, len(wanted), flush=True)
    require(count == len(wanted))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root, path = draw_batch(1, FIRST)
        if "fixtures" in sys.argv:
            fixtures(path)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        sys.exit(1)
