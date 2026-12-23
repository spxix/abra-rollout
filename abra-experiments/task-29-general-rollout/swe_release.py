"""Resolve the 60+80 draw against issued runs and independently read back its supplement."""

from swe_audit import *
from settlement import d, publish, coverage_metrics, DISPLAY, FRAMEWORK
from forecast import DOMAIN
from collections import defaultdict
import training

NAME = "2026-12-23-v1-swe140"


def draw_check():
    amendment = read(CHECKS / "amendment.json")
    original = campaign.private(R) / "original-draw/index.json"
    issued = campaign.private(WORK / amendment["issued_owner"]) / "index.json"
    current = campaign.private(T) / "index.json"
    for key, path in [("initial", original), ("issued", issued), ("second", current)]:
        require(sha(path.read_bytes()) == amendment[key])
        assets.check_index(read(path))
    rows = read(issued)["rows"] + read(current)["rows"]
    require(rows == read(TMP / "combined.json")["rows"] and len(rows) == 140)
    require(Counter(x["dataset"] for x in rows) == Counter(swe_gym=60, smith=80))
    old = [v for n in range(1, 11) for v in settlement.merged(n)]
    keys = {(v["dataset"], v["id"]) for v in old + rows}
    require(
        len(keys) == 10140
        and not {v["material_sha256"] for v in rows}.intersection(
            v["material_sha256"] for v in old
        )
    )
    require(
        len({x["id"] for x in rows}) == len({x["material_sha256"] for x in rows}) == 140
    )
    reserved = campaign.reserved_ids(GROUPS)
    for k in GROUPS:
        require(reserved[k] == {v["id"] for v in old + rows if v["dataset"] == k})
    require(
        not any(B.glob("runs/*")) and read(B / "checks/withdrawn.json") == amendment
    )
    report = dict(
        count=140,
        sources=dict(swe_gym=60, smith=80),
        supplied=sha(encoded(rows)),
        prior=sha(encoded(sorted((v["dataset"], v["id"]) for v in old))),
        combined=sha(encoded(sorted(keys))),
        overlaps=0,
        initial=amendment["initial"],
        released=amendment["withdrawn_count"],
        new_pilots=0,
    )
    freeze(CHECKS / "reservation-audit.json", report)
    return rows


def dispatch():
    rows = draw_check()
    expected = {ledger.Sample(v["dataset"], v["id"], 1) for v in rows}
    recorded = set()
    stats = Counter()
    stamps = []
    for b in LANES:
        samples = ledger.manifest(b, campaign.BASE, archived=True)
        require(not set(samples) & recorded)
        cfg = read(b / "config.json")
        require(
            not any((b / "holds").glob("*")) and not scheduler.snapshot(b)["unknown"]
        )
        for rid, rec in controller.receipts(b).items():
            if rec["kind"] != "answer":
                continue
            require(
                all(
                    rec[k] == cfg[k]
                    for k in ("tenant", "owner", "image", "commit", "revision")
                )
            )
            require(
                len(rec["ids"]) == len(rec["inputs"]) and rec["experiment"] == b.name
            )
            require(
                any(
                    read(p)["accepted"]
                    for p in (b / "runs" / rid).glob("submit-*.json")
                )
            )
            for x in rec["inputs"].values():
                s = ledger.Sample(**x["sample"])
                require(s in samples and s not in recorded and s in expected)
                proof = read(
                    b / "checks/image-admission" / (sha(s.case.encode()) + ".json")
                )
                require(
                    proof["sample"] == sha(encoded(vars(s)))
                    and proof["digest"] == samples[s]["image"]["digest"]
                )
                recorded.add(s)
                stats[s.dataset] += 1
            stamps.append((rec["prepared"], rid))
        require(set(samples) <= recorded)
    require(recorded == expected and stats == Counter(swe_gym=60, smith=80))
    summary = dict(
        count=len(recorded),
        sources=stats,
        first=min(stamps),
        last=max(stamps),
        answer_runs=len(stamps),
        new_pilots=0,
        receipts=sha(encoded(sorted(stamps))),
        ledger=sha((CHECKS / "reservation-audit.json").read_bytes()),
    )
    freeze(CHECKS / "formal-dispatch.json", summary)
    print(abra.now(), "dispatch", summary, flush=True)


def inventory():
    """Match active UUIDs to local receipts since the verified pre-supplement idle snapshot."""
    from backends import platform
    import urllib.parse
    from datetime import datetime

    prior = read(HERE / "checks/cloud-fbb2526fc52f.json")
    require(prior["active_runs"] == 0)
    start = datetime.fromisoformat(prior["observed"])
    cfg = read(T / "runtime.json")
    abra.preflight(cfg)
    page = "runs"
    seen = {}
    cursors = set()
    started = abra.now()
    while True:
        listing = platform.get(page)
        for x in listing["runs"]:
            rid = x["runId"]
            if rid in seen:
                require(all(x[k] == seen[rid][k] for k in ("startedAt", "commit")))
            seen[rid] = x
        cursor = listing.get("cursor")
        if not cursor or all(
            datetime.fromisoformat(x["startedAt"]) < start for x in listing["runs"]
        ):
            break
        require(cursor not in cursors)
        cursors.add(cursor)
        page = "runs?" + urllib.parse.urlencode({"cursor": cursor})
    groups = {
        "swe": [p for b in LANES for p in b.glob("runs/*/receipt.json")],
        "replay": list(HERE.glob("swe-gym-replay/evidence/**/runs/*/receipt.json")),
        "service": list(
            HERE.glob("t29-b*/t29-*/runs/*/attempts/*/2/*/runs/*/receipt.json")
        ),
        "external": list(HERE.parent.glob("task-*/*/*/runs/*/receipt.json")),
    }
    active = {k: [] for k in groups}
    open_ids = {
        h for h, x in seen.items() if x["status"] not in resource_check.TERMINAL
    }
    owned = set()
    for k, paths in groups.items():
        for p in paths:
            rid = p.parent.name
            if k == "external" and (HERE in p.parents or rid not in open_ids):
                continue
            require(rid not in owned)
            rec = read(p)
            require(rec["run_id"] == rid and rec["experiment"] == p.parents[2].name)
            require(all(rec[t] == cfg[t] for t in ("owner", "tenant")))
            if k != "external":
                require(all(rec[t] == cfg[t] for t in ("commit", "image")))
            if rid in seen:
                require(seen[rid]["commit"] == rec["commit"])
            elif not (p.parent / "settled.json").exists():
                open_ids.add(rid)
            if rid in open_ids:
                active[k].append((rid, sha(p.read_bytes())))
                open_ids.remove(rid)
            owned.add(rid)
    require(not open_ids)
    proof = dict(
        started=started,
        at=abra.now(),
        since=prior["observed"],
        observed=len(seen),
        active={k: len(v) for k, v in active.items()},
        receipts={k: sha(encoded(sorted(v))) for k, v in active.items()},
    )
    freeze(CHECKS / ("account-" + sha(encoded(proof))[:12] + ".json"), proof)
    print(proof["at"], "active", proof["active"], flush=True)
    return proof


def cloud():
    obs = inventory()
    require(not any(v for k, v in obs["active"].items() if k != "external"))
    info = resource_check.inventory(10, observation=obs)
    require(not any(info[k] for k in ["tasks", "pending", "cloud_delete_calls"]))
    require(info["owned_rules"] == 4 and info["other_rules"] == 1)
    snapshot = read(PRIVATE / "terminal-audit" / ("cloud-" + info["after"] + ".json"))
    require(sha(encoded(snapshot)) == info["after"])
    first = campaign.private(R) / "images"
    audit = m.reconcile(first, campaign.job_list(R), snapshot)
    require(not audit["cloud_delete_calls"] and audit["templates_unchanged"])
    second = campaign.private(T) / "images"
    jobs = campaign.job_list(T)
    before = read(second / "before.json")
    require(
        sha(encoded(before)) == read(T / "preflight.json")["before"]
        and before["jobs_sha256"] == sha(encoded(jobs))
    )
    require(before["templates"] == snapshot["templates"])
    groups = defaultdict(set)
    for j in jobs:
        name = j["repo"]
        repo = snapshot["repos"][name]
        initial = before["repos"][name]
        require(
            repo["rid"] == initial["rid"]
            and initial["tags"].items() <= repo["tags"].items()
        )
        proof = assets.binding_for(j, second / "bindings", repo["tags"])
        tag = proof["image"]["tag"]
        h = repo["tags"][tag]
        own = second / "mirror" / name / tag
        if tag in initial["tags"]:
            data = read(own / "reused.json")
            require(
                data["digest"] == h
                and data["repo_id"] == repo["rid"]
                and not (own / "receipt.json").exists()
            )
            groups["existing"].add(tag)
        elif (own / "receipt.json").exists():
            rec = read(own / "receipt.json")
            start = read(own / "publishing.json")
            pub = read(own / "published.json")
            require(
                rec["batch"] == j["manifest_sha256"]
                and rec["tag"] == tag
                and rec["manifest"] == pub["digest"] == h
            )
            require(
                rec["tags_sha256"] == sha(encoded(rec["tags_before"]))
                and tag not in rec["tags_before"]
            )
            require(
                start["uuid"] == rec["uuid"]
                and start["repo_id"] == pub["repo_id"] == initial["rid"]
            )
            groups["created"].add(tag)
        else:
            ref = read(
                second / "bindings" / j["group"] / j["case_sha256"] / "publisher.json"
            )
            donor = first / "mirror" / name / tag
            require(
                ref["owner"] == R.name
                and ref["receipt"] == sha((donor / "receipt.json").read_bytes())
            )
            require(
                ref["source"] == sha((donor / "published.json").read_bytes())
                and read(donor / "published.json")["digest"] == h
            )
            groups["cross_phase"].add(tag)
    counts = {k: len(v) for k, v in groups.items()}
    require(sum(counts.values()) == 37 and counts["created"] == 35)
    summary = dict(
        at=info["at"],
        observed=info["observed"],
        snapshot=info["after"],
        first=audit,
        second=counts,
        bindings_issued=140,
        prepared_unissued=117,
        active_runs=0,
        pending=0,
        tasks=0,
        account=sha(encoded(obs)),
        external_runs=obs["active"]["external"],
        account_sandboxes=info["sandboxes"],
        owned_rules=info["owned_rules"],
        protected_rules=info["other_rules"],
        cloud_delete_calls=0,
    )
    freeze(CHECKS / ("cloud-" + info["after"][:12] + ".json"), summary)
    print(abra.now(), "cloud", counts, flush=True)


def unique(rows):
    sets = defaultdict(set)

    def include(row):
        ref = d.source(row)
        for k in (
            "id",
            "session_id",
            "task_id",
            "agenticfs_path",
            "sample_sha256",
            "token_sha256",
        ):
            value = row[k] if k in ("sample_sha256", "token_sha256") else ref[k]
            require(value not in sets[k])
            sets[k].add(value)

    for n in range(1, 11):
        r = root_for(n)
        info = read(r / "checks/interim.json")["training"]
        path = (
            FRAMEWORK
            / "experiments"
            / r.name
            / "exports"
            / ("training-" + info["sha256"] + ".jsonl")
        )
        d.protected(path, 0o600)
        require(sha(path.read_bytes()) == info["sha256"])
        for line in path.read_bytes().splitlines():
            include(json.loads(line))
    require(len(sets["id"]) == 5642)
    for row in rows:
        include(row)


def deliver():
    sys.path.insert(0, str(HERE / "swe-gym-replay"))
    import gym_resolution as gym

    version = protocol()
    repaired = read(gym.REPORT)
    require(repaired["version"] == sha((gym.BASE / "version.json").read_bytes()))
    gym_ids = {
        x["sample_sha256"] for x in repaired["items"] if x["group"] == "supplement"
    }
    require(len(gym_ids) == 60)
    dispatch()
    require(
        all(
            allocation.totals(read(p / "allocation.json")) == allocation.ZERO
            for p in (R, T)
        )
    )
    require(
        (CHECKS / "terminal-runs.json").exists() and not inventory()["active"]["swe"]
    )
    runs = read(CHECKS / "terminal-runs.json")["runs"]
    require(
        set(runs)
        == {p.parent.name for b in LANES for p in b.glob("runs/*/receipt.json")}
    )
    require(
        all(
            x["cleanup"] == "completed" and x["state"] in resource_check.TERMINAL
            for x in runs.values()
        )
    )
    registry = {}
    sealed = {}
    for b in LANES:
        rec = read(b / "checks/supplement-screen.json")
        if rec["sealed"]:
            folder = ACTIVE / "sealed" / rec["sealed"]
            require(sha((folder / "report.json").read_bytes()) == rec["report"])
            for v in read(folder / "decisions.json"):
                require(v["sample_sha256"] not in sealed)
                sealed[v["sample_sha256"]] = v
        for _, s, row in results(b):
            require(s not in registry and sha(encoded(vars(s))) == row["sample_sha256"])
            registry[s] = (b, s, gym.effective(b, s, row))
    prior = {k: v for k, v in sealed.items() if k in gym_ids}
    sealed = {k: v for k, v in sealed.items() if k not in gym_ids}
    for v in read(gym.SCREEN / "decisions.json"):
        h = v["sample_sha256"]
        if h in gym_ids:
            if h in prior:
                require(v == prior[h])
            sealed[h] = v
    for p in (gym.SCREEN / "cache").glob("*.json"):
        if read(p)["key"]["sample"] in gym_ids:
            write(ACTIVE / "interim/cache" / p.name, p.read_bytes())
    order = [
        registry.pop(ledger.Sample(x["dataset"], x["id"], 1))
        for x in read(TMP / "combined.json")["rows"]
    ]
    require(not registry and len(order) == 140)
    folder = ACTIVE / "interim"
    freeze(folder / "review-workers.json", read(ACTIVE / "review-workers.json"))
    chosen, report = screening.screen(
        folder, version, order, offline=(folder / "report.json").exists()
    )
    verdicts = read(folder / "decisions.json")
    require(
        sha(encoded(verdicts))
        == report["decisions_sha256"]
        == read(folder / "decisions.sha256")
    )
    require(
        len(verdicts) == len(sealed) == report["eligible"]
        and all(sealed[x["sample_sha256"]] == x for x in verdicts)
    )
    for f in (folder / "cache").glob("*.json"):
        write(ACTIVE / "cache" / f.name, f.read_bytes())
    output = decisions.delivery(T, chosen)
    d.protected(output, 0o600)
    summary = training.verify_index(output, sha(output.read_bytes()))
    rows = list(map(json.loads, output.read_bytes().splitlines()))
    require(len(rows) == len(chosen) == report["kept"] == summary["rows"])
    unique(rows)
    selected = iter(rows)
    counts = defaultdict(Counter)
    unresolved = Counter()
    examples = {}
    budgets = defaultdict(Counter)
    sessions = set()
    manifests = {b: ledger.manifest(b, campaign.BASE, archived=True) for b in LANES}
    for b, s, x in order:
        key = x["sample_sha256"]
        c = counts[s.dataset]
        c.update(
            reserved=1,
            dispatched=1,
            scored=int(x["score"] is not None),
            full_score=int(x["score"] == 1),
            eligible=int(x["selected"]),
        )
        if (b / s.path / "answer.json").exists():
            require(read(b / s.path / "answer.json")["identity"] == x["identity"])
            c["archived"] += 1
            budgets[s.dataset].update(settlement.budget(b, s, x, manifests[b][s]))
        if x.get("identity"):
            who = x["identity"]
        else:
            who = settlement.outstanding(b)[s]
        ids = {k: who[k] for k in ("session", "task", "run")}
        require(ids["session"] not in sessions)
        sessions.add(ids["session"])
        if x["score"] is None:
            stage = "pending"
            unresolved[x["review"]["issue"]] += 1
        elif x["score"] != 1:
            stage = "loss"
        elif not x["selected"]:
            stage = "base_excluded"
        else:
            v = sealed[key]
            require(
                v["projection_sha256"] == x["projection_sha256"]
                and v["tokens"] == x["k3"]["supervision_tokens"]
            )
            if v["action"] == "KEEP":
                row = next(selected)
                require(
                    all(
                        row[k] == x[k]
                        for k in (
                            "sample_sha256",
                            "source_sha256",
                            "projection_sha256",
                            "identity",
                            "k3",
                            "spans",
                        )
                    )
                )
                require(
                    all(decisions.select(row).values())
                    and row["version"] == training.version()
                    and sha(encoded(row["source"])) == row["source_sha256"]
                )
                c["supervision_tokens"] += row["k3"]["supervision_tokens"]
                stage = "retained"
            else:
                require(v["action"] == "DROP")
                c["review_pending"] += int("REVIEW_UNRESOLVED" in v["reasons"])
                stage = "screen_excluded"
        c[stage] += 1
        examples.setdefault(
            s.dataset + "/" + stage,
            dict(
                case_sha256=sha(s.case.encode()),
                sample=s.index,
                identity=ids,
                score=x["score"],
                evidence=key,
            ),
        )
    require(next(selected, None) is None and len(sessions) == 140)
    lock = d.protect()
    try:
        with ThreadPoolExecutor(2) as pool:
            pending = pool.submit(coverage_metrics.summarize, d, rows)
            proof = d.run({"part-00000.parquet": rows}, NAME)
            coverage = pending.result()
        require(proof["totals"]["supervision_tokens"] == summary["supervision_tokens"])
        freeze(CHECKS / "coverage.json", coverage)
        for k, c in counts.items():
            v = proof["sources"].get(k, {})
            require(
                c["retained"]
                == v.get("tracks", 0)
                == coverage["sources"].get(k, {}).get("tracks", 0)
            )
            require(c["supervision_tokens"] == v.get("supervision_tokens", 0))
            require(
                c["reserved"] == c["scored"] + c["pending"]
                and c["full_score"] == c["eligible"] + c["base_excluded"]
            )
            require(
                c["scored"] == c["full_score"] + c["loss"]
                and c["eligible"] == c["retained"] + c["screen_excluded"]
            )
            c.update(
                {
                    k: v.get(k, 0)
                    for k in (
                        "turns",
                        "segments",
                        "full_tokens",
                        "original_tokens",
                        "images",
                    )
                }
            )
        doc = publish.doc(
            proof,
            DOMAIN,
            DISPLAY,
            "本受限增补包单独收录 Task-29 的 SWE-Gym 60 题与 SWE-smith 80 题中的入选示范。教师为 Gemini 4 Carbon。按原版环境独立测试，保留首次有效结果。仅收录满分、完整、可回放并通过整轨筛选的示范。通过判分的增补题用于替换十批中启动失败的原题，分母仍为 10,000。本包仅供分项核对，请勿与替换后的合并包叠加。",
        )
        output_folder = PRIVATE / NAME
        write(output_folder / "README.md", doc)
        expected = dict(proof["hashes"], **{"README.md": sha(doc)})
        publish.check(output_folder, expected)
        verify = subprocess.check_output(
            [sys.executable, "-B", "-c", publish.EXAMPLE],
            cwd=output_folder,
            stderr=subprocess.DEVNULL,
        )
        require(
            verify.decode().strip() == str(proof["totals"]["segments"]) + " 段"
            and len(expected) == 4
        )
    finally:
        lock.close()
    totals = sum(counts.values(), Counter())
    require(
        totals["reserved"] == 140
        and totals["eligible"] == report["eligible"]
        and totals["retained"] == report["kept"]
    )
    freeze(
        CHECKS / "collection.json",
        dict(
            name=NAME,
            totals=totals,
            sources=counts,
            unresolved=unresolved,
            gym=sha(encoded(repaired)),
            screening=sha(encoded(report)),
            reasons=report["reasons"],
            training=summary,
            examples=examples,
            budgets=budgets,
            usage=settlement.release.model_usage(
                [(b, s, x) for b, s, x in order if x.get("identity")]
            ),
            original=read(R / "checks/draw.json")["original"],
            readback=sha(encoded(proof)),
            verified=expected,
            runs=sha((CHECKS / "terminal-runs.json").read_bytes()),
            overlap=0,
            training_started=False,
        ),
    )
    print(abra.now(), totals, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        configure()
        with ledger.locked(TMP / ("check-" + sys.argv[1])):
            {
                "inventory": inventory,
                "reservation": draw_check,
                "dispatch": dispatch,
                "cloud": cloud,
                "deliver": deliver,
            }[sys.argv[1]]()
    except Exception as e:
        failure(e)
        sys.exit(1)
