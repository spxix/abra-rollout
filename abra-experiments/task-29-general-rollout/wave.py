"""Apply first-batch calibration only to unchanged Task-29 collection protocols."""

from prefix import *
from batch import WORK
import subprocess
from core import controller, units
from operate import gate
from subscription import failure

PRIORITY = [
    "dialogue",
    "gym",
    "feature",
    "smith",
    "office",
    "terminal",
    "science",
    "retrieval",
    "contests",
    "code",
    "plain",
    "vision",
    "construct",
]


def configure():
    assets.REPOS.update(REPOS)
    allocation.MAX_CAPACITY.update(
        {k: v for k, v in LIMIT.items() if k != "service_slots"}
    )


def production(r):
    old = root_for(1)
    p = campaign.experiment(old)
    pilots = read(old / "checks/pilots.json")
    checked = scheduler.verify(old, p, pilots)
    require(campaign.source_version() == read(old / "runtime.json")["source_commit"])
    init = read(r / "checks/draw.json")
    cfg = p["config"].copy()
    teacher = cfg["teachers"]["gemini"]["provider"]
    counts = init["counts"]
    batches = []
    grants = {}
    auth = {}
    for tag in PRIORITY:
        original = old / (old.name + "-" + tag)
        sh = p["shards"][original.name]
        keys = [k for k in sh["units"] if k in counts]
        if not keys:
            continue
        if tag == "dialogue":
            keys.sort(key=lambda k: k != "sequor")
        if tag == "office":
            keys.sort(key=lambda k: k != "sheetcopilot")
        b = r.name + "-" + tag
        batches.append(dict(name=b, units=keys))
        grants[b] = dict(cfg["scheduler"]["grants"][original.name])
        path = campaign.pilot_path(old, sh)
        require(original.name in read(path)["scope"])
        for k in keys:
            require(k in sh["units"] and k not in auth)
            proof = read(original / "schedule.json")["validated_units"][k]
            campaign.verify_approval(original, k, proof)
            auth[k] = dict(
                shard=original.name, pilot=path.parent.name, accepted=proof["sha256"]
            )
    require(set(auth) == set(counts))
    cfg.pop("scheduler")
    cfg.update(
        name=r.name,
        order=list(counts),
        training=list(counts),
        index_sha256=init["index_sha256"],
        teachers={"gemini": dict(provider=teacher, batches=batches)},
        limits=LIMIT,
        exclusive_account=False,
        grants=grants,
        image_repositories={k: REPOS[k] for k in counts if k in REPOS},
        reuse=dict(source=old.name, checks=checked, units=auth),
        assignment=sha(Path(__file__).read_bytes()),
    )
    return cfg


def uniform(b):
    c = read(b.parent / "runtime.json")
    cfg = campaign.experiment(b.parent)["config"]
    old = root_for(1)
    original = read(old / "runtime.json")
    # Hashes of the selected rows, repo aliases and grant sizes may differ. All
    # runtime, credential-clearance, teacher, judge and scoring fields must match.
    require(
        {k: v for k, v in c.items() if k != "campaign"}
        == {k: v for k, v in original.items() if k != "campaign"}
    )
    require(cfg["assignment"] == sha(Path(__file__).read_bytes()))
    p = campaign.experiment(old)
    require(sha(encoded(read(old / "checks/pilots.json"))) == cfg["reuse"]["checks"])
    require(
        cfg["teachers"]["gemini"]["provider"]
        == p["config"]["teachers"]["gemini"]["provider"]
    )
    require(
        all(
            cfg[k] == p["config"][k]
            for k in ("judge", "scoring", "solve_timeout_sec", "commit")
        )
    )
    require(
        read(old / "preflight.json")["cleared"]
        == read(b.parent / "preflight.json")["cleared"]
    )
    for k in campaign.experiment(b.parent)["shards"][b.name]["units"]:
        ref = cfg["reuse"]["units"][k]
        path = old / ref["pilot"] / "accepted.json"
        require(
            sha(path.read_bytes()) == ref["accepted"]
            and ref["shard"] in read(path)["scope"]
        )
        require(k in p["shards"][ref["shard"]]["units"])


def prepare(n, part):
    configure()
    pair = draw(n, part)
    if pair is None:
        return
    r, index = pair
    with ledger.locked(r):
        cfg = production(r)
        freeze(r / "checks/config.json", cfg)
        freeze(r / "checks/old-readback.sha256", gate())
        require(
            build.version(HARNESS, "github-tree:" + str(PIN), cfg["commit"])
            == cfg["commit"]
        )
        write(r / "build.json", (T28 / "gateway/history/build.json").read_bytes())
        for role in (cfg["teachers"]["gemini"]["provider"], cfg["judge"]):
            require(not grade.quota(role).paused())
        if not (r / "runtime.json").exists():
            source = campaign.source_version()
            require(
                subprocess.check_output(
                    ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"],
                    cwd=WORK,
                    stderr=subprocess.DEVNULL,
                )
                .decode()
                .split()
                == [source, "refs/heads/main"]
            )
            c = read(WORK / "general-rollout/configs/config.json")
            c.update(revision=abra.cli("profile", "--json")["revision"])
            clear = abra.preflight(c)
            require(c["revision"] == read(root_for(1) / "runtime.json")["revision"])
            require(
                analysis_host.ssh(
                    f"test -r {analysis_host.sessions(c)} && echo ready"
                ).strip()
                == b"ready"
            )
            active = inventory.scan()
            for live in active:
                (receipt,) = list(
                    HERE.glob("t29-b*/*/runs/" + live["runId"] + "/receipt.json")
                )
                rec = read(receipt)
                require(
                    rec["run_id"] == live["runId"]
                    and all(rec[k] == c[k] for k in ("tenant", "owner"))
                    and rec["commit"] == cfg["commit"]
                )
            stamp = dict(
                at=abra.now(),
                active=sorted(x["runId"] for x in active),
                source=source,
                cleared={k: len(v) for k, v in clear.items()},
                mount=True,
                image=build.verified(r, cfg["commit"]),
            )
            freeze(
                r / "checks" / ("account-" + sha(encoded(stamp))[:12] + ".json"), stamp
            )
            campaign.initialize(r, index, r / "checks/config.json")
            campaign.control(r, HARNESS, "github-tree:" + str(PIN))
        require(campaign.experiment(r)["config"] == cfg)
        for b in cfg["grants"]:
            uniform(r / b)
        print(abra.now(), r.name, "preflight passed", len(cfg["grants"]), flush=True)


def reuse(b):
    configure()
    uniform(b)
    prior = units.candidates
    approved = set(campaign.experiment(b.parent)["shards"][b.name]["units"])

    def candidates(
        root, groups, progress, blocked, validated=(), denied=(), *, direct=False
    ):
        require(
            root == b
            and set(groups) == approved
            and not validated
            and not direct
            and not denied
        )
        return prior(root, groups, progress, blocked, approved, denied, direct=False)

    units.candidates = candidates


if __name__ == "__main__":
    os.umask(0o077)
    try:
        prepare(int(sys.argv[1]), sys.argv[2])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
