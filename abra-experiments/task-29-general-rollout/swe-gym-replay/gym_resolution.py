"""Re-score only with the independent replay, then apply the original selection policy."""

from regrade import *
from core import decisions, campaign
from training import post_rollout as post
from batch import root_for
import training, screening
import swe_audit as swe

REPORT = BASE / "checks/resolution.json"
SCREEN = BASE / "post-rollout" / post.VERSION / "interim"
CLAIM = PRIVATE / "swe-gym-replay"


def previous(b):
    items = manifest(b)
    rows = decisions.effective(b, items)
    if rows is None:
        rows = dict(zip(items, read(b / "checks/interim-decisions.json"), strict=True))
    return rows


def root(b):
    return (
        swe.T
        if b.parent.name.startswith("t29-b11")
        else root_for(int(b.parent.name[5:7]))
    )


def reread(item):
    b, s, old = item
    key = sha(s.case.encode())[:16]
    r = OUT / ("t29-gym-replay-" + key)
    z = ledger.Sample("swe_gym", key, 1)
    check = read(r / "settled.json")
    first = read(r / "origin.json")
    require(first["version"] == sha((BASE / "version.json").read_bytes()))
    require(
        check["origin"] == sha(encoded(first))
        and check["cleanup"] == "completed"
        and check["model_calls"] == 0
    )
    require(
        old["archive_verified"]
        and first["answer"] == old["identity"]
        and first["answer_archive"] == old["archive_sha256"]
    )
    require(first["sample_sha256"] == old["sample_sha256"] == sha(encoded(vars(s))))
    require(
        old["evidence"] == decisions.evidence(b, s) and first["prior"] == old["result"]
    )
    runroot = r
    if check.get("attempt") == 2:
        require(check["first_failure"] == sha((r / "initialization.json").read_bytes()))
        runroot = r / "attempts" / (r.name + "-2")
        require(
            read(runroot / "origin.json") == first
            and read(runroot / z.path / "verify-ready.json")
            == read(r / z.path / "verify-ready.json")
        )
    verify = read(runroot / z.path / "verification.json")
    require(
        verify["identity"] == check["identity"]
        and sha(encoded(verify)) == check["verified"]
    )
    rec = read(runroot / "runs" / verify["identity"]["run"] / "receipt.json")
    require(
        sha(encoded(rec)) == check["receipt"]
        and rec["kind"] == "verify"
        and verify["usage"]["calls"] == 0
    )
    require(
        verify["identity"]["run"] != first["first"]["run"]
        and verify["files"]["result.json"] == check["digest"]
    )

    def independent(batch, sample, meta, mod, ref, answer, files):
        require(
            b == batch
            and s == sample
            and sha(files["model.patch"])
            == first["patch"]
            == answer["receipt"]["patch_sha256"]
        )
        data, spec, timeout = adapter.verify_input(
            grade.SOURCES, s.case, ref, answer, files
        )
        require(timeout == 3600)
        archived, logs = grade.original(runroot, z, verify, "verify")
        require(
            archived["receipt"]["verification"] == spec
            and not archived["receipt"]["model_requests"]
        )
        hashes = read(r / z.path / "verify-ready.json")
        require(
            first["effective"] == sha(encoded(hashes))
            and all(hashes[k] == sha(v) for k, v in data.items())
        )
        return adapter.verified(logs, files, archived["receipt"]["verifier_issues"])

    try:
        value = grade.evaluate(b, s, manifest(b)[s], verify=independent)
        require(
            value == check["observed"]
            and value["score"] == check["score"]
            and check["issue"] is None
        )
        review = {}
    except InconclusiveVerifier as exc:
        require(check["score"] is None and exc.tag == check["issue"])
        value = None
        review = dict(issue=exc.tag)
    evidence = dict(old["evidence"])
    evidence.update(
        {
            "independent_replay": sha(encoded(check)),
            "initial_decision": sha(encoded(old)),
            "replay_protocol": first["version"],
        }
    )
    row = dict(
        old,
        result=value,
        score=check["score"],
        replay_verified=value is not None,
        raw=value and value.get("raw_score"),
        state="scored" if value else "audited_pending",
        review=review,
        evidence=evidence,
    )
    row["stages"] = decisions.select(row)
    row["selected"] = all(row["stages"].values())
    freeze(r / "decision.json", row)
    return b, s, row


def effective(b, s, old):
    if s.dataset != "swe_gym" or not old.get("identity"):
        return old
    path = OUT / ("t29-gym-replay-" + sha(s.case.encode())[:16])
    row = read(path / "decision.json")
    require(row["evidence"]["initial_decision"] == sha(encoded(old)))
    require(
        row["evidence"]["independent_replay"]
        == sha((path / "settled.json").read_bytes())
    )
    return row


def screen(items):
    p = campaign.experiment(root_for(1))
    version = post.policy(p["config"]["judge"])
    reuse = {}
    for stage in sorted({root(b) for b, _, _ in items}):
        require(campaign.experiment(stage)["post_rollout"] == version)
        folder = stage / "post-rollout" / post.VERSION / "interim"
        for x in (
            read(folder / "decisions.json")
            if (folder / "decisions.json").is_file()
            else []
        ):
            if x["item"] == "swe_gym":
                reuse[x["sample_sha256"]] = x
        if stage == swe.T:
            for path in swe.ACTIVE.glob("sealed/*/decisions.json"):
                for x in read(path):
                    if x["item"] == "swe_gym":
                        reuse[x["sample_sha256"]] = x
        for f in (folder / "cache").glob("*.json"):
            if read(f)["key"]["sample"] in reuse:
                write(SCREEN / "cache" / f.name, f.read_bytes())
    sealed = {}
    for path in SCREEN.parent.glob("sealed/*/decisions.json"):
        require(
            sha(path.read_bytes())
            == read(path.parent / "report.json")["decisions_sha256"]
        )
        for x in read(path):
            h = x["sample_sha256"]
            require(h not in sealed and h not in reuse)
            sealed[h] = x
        for f in (path.parent / "cache").glob("*.json"):
            write(SCREEN / "cache" / f.name, f.read_bytes())
    freeze(
        SCREEN / "review-workers.json",
        read(root_for(1) / "post-rollout" / post.VERSION / "review-workers.json"),
    )
    with ledger.locked(swe.TMP / "review"):
        require(not grade.quota(version["judge"]).paused())
        chosen, report = screening.screen(
            SCREEN, version, items, offline=(SCREEN / "report.json").is_file()
        )
    current = read(SCREEN / "decisions.json")
    require(
        sha(encoded(current))
        == report["decisions_sha256"]
        == read(SCREEN / "decisions.sha256")
    )
    by_id = {v["sample_sha256"]: v for v in current}
    require(all(by_id[h] == reuse[h] for h in by_id.keys() & reuse.keys()))
    require(all(by_id[h] == value for h, value in sealed.items()))
    index = decisions.delivery(BASE, chosen, destination=CLAIM / "exports")
    verified = training.verify_index(index, sha(index.read_bytes()))
    require(verified["rows"] == report["kept"] == len(chosen))
    return reuse, by_id, report, verified


def validate_controls():
    control = read(DIAG / "comparison.json")
    stats = Counter()
    for key, x in control["cases"].items():
        scope = read(DIAG / "evidence/scope.json")[key]
        r = OUT / ("t29-gym-replay-" + key)
        old = read(r / "origin.json")
        require(
            old["patch"] == scope["model_patch"]
            and old["image"] == scope["image"]
            and old["first"] == x["source"]
        )
        current = read(r / "settled.json")
        obs = current["observed"]
        stats["covered"] += 1
        if current["score"] is None:
            stats["unresolved"] += 1
            continue
        require(not obs["f2p"]["missing"] and not obs["p2p"]["missing"])
        if x["issue"] == "test_target_mismatch":
            ref = x["arms"]["model"]["diagnostics"]
            stats["target"] += 1
            baseline = x["arms"]["model"]["result"]
            for kind in ("f2p", "p2p"):
                require(
                    all(obs[kind][m] == baseline[kind][m] for m in ("fail", "total"))
                )
                stats[kind + "_failures"] += obs[kind]["fail"]
            stats["same_failures_and_totals"] += 1
            stats["prior_missing"] += baseline["p2p"]["missing"]
            stats["matching_membership"] += int(
                obs["groups"]["membership"].get("p2p") == ref["matching_sets"]
            )
            for name in ("aliases", "one_to_many", "members", "mixed"):
                stats[name] += obs["groups"].get(name, 0)
        else:
            require(x["arms"]["model"]["result"].get("error") == "test_patch")
            stats["patch"] += 1
        stats["full" if current["score"] else "loss"] += 1
    return stats


def terminal():
    """Bind every offline Run, including creation failures, to a single cohort."""
    existing = set()
    totals = {}
    evidence = {}

    def add(tag, ids):
        require(len(ids) == len(set(ids)) and existing.isdisjoint(ids))
        existing.update(ids)
        totals[tag] = len(ids)
        evidence[tag] = sha(encoded(sorted(ids)))

    original = []
    check = read(D / "checks/terminal-audit.json")
    for n in range(1, 11):
        b = root_for(n)
        proof = read(b / "checks/terminal-runs.json")
        require(sha(encoded(proof)) == check["terminal_batches"][b.name])
        original.extend(proof["runs"])
    require(sha(encoded(sorted(original))) == check["uuids"])
    add("initial", original)
    for tag, folder in [
        ("supplement", swe.CHECKS),
        ("service", D / "checks/service-retry"),
    ]:
        runs = read(folder / "terminal-runs.json")["runs"]
        require(
            all(
                v["cleanup"] == "completed" and v["state"] in TERMINAL
                for v in runs.values()
            )
        )
        add(tag, list(runs))
    control = read(DIAG / "comparison.json")["cases"]
    add(
        "diagnosis",
        [
            row["identity"]["run"]
            for item in control.values()
            for row in item["arms"].values()
        ],
    )
    verified = []
    failed = []
    signatures = {}
    for p in sorted(OUT.glob("*/**/runs/*/receipt.json")):
        r = p.parents[2]
        rid = p.parent.name
        receipt = read(p)
        require(
            receipt["run_id"] == rid
            and receipt["experiment"] == r.name
            and receipt["kind"] == "verify"
        )
        require(
            all(receipt[k] == CFG[k] for k in ("owner", "tenant", "commit", "image"))
        )
        (cid,) = receipt["ids"]
        if (r / "initialization.json").exists():
            record = read(r / "initialization.json")
            require(record["failure"] == "sandbox_create" and record["run"] == rid)
            require(read(r / "settled.json")["first_failure"] == sha(encoded(record)))
            failed.append(rid)
        else:
            record = read(r / "settled.json")
            require(record["identity"]["run"] == rid)
            require(
                record["verified"]
                == sha((p.parent / (cid + ".validated.json")).read_bytes())
            )
            verified.append(rid)
        require(record["cleanup"] == "completed" and not record["model_calls"])
        require(record["receipt"] == sha(p.read_bytes()))
        signatures[rid] = sha(encoded(record))
    add("replay", verified)
    add("creation_failed", failed)
    require(len(verified) == len(list(OUT.glob("*/settled.json"))))
    require(len(failed) == len(list(OUT.glob("*/attempts/*/settled.json"))))
    audit = dict(
        counts=totals,
        distinct_runs=len(existing),
        identities=evidence,
        model_calls_in_replay=0,
        cleanup_completed=len(signatures),
        evidence=signatures,
    )
    freeze(BASE / "checks/terminal.json", audit)
    return sha(encoded(audit))


def resolve():
    configure()
    analysis_host.configure(CFG)
    verify_source()
    require(
        (swe.CHECKS / "terminal-runs.json").is_file()
        and all((b / "checks/supplement-screen.json").is_file() for b in swe.LANES)
    )
    cases = list(locate())
    require(len(cases) == len(list(OUT.glob("*/settled.json"))) == 131)
    original = {b: previous(b) for b in sorted({b for b, _ in cases})}
    items = [(b, s, original[b][s]) for b, s in cases]
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(reread, items))
    control = validate_controls()
    print(abra.now(), "comparison", control, flush=True)
    reuse, by_id, report, verified = screen(rows)
    counts = {k: Counter() for k in ("original", "supplement")}
    index = []
    seen = set()
    for (b, s, old), (_, _, v) in zip(items, rows, strict=True):
        h = v["sample_sha256"]
        require(
            h not in seen
            and v["selected"] == (h in by_id)
            and old["selected"] == (h in reuse)
        )
        seen.add(h)
        before = old["score"]
        score = v["score"]
        now = by_id.get(h, {}).get("action") == "KEEP"
        then = reuse.get(h, {}).get("action") == "KEEP"
        group = "supplement" if root(b) == swe.T else "original"
        c = counts[group]
        c.update(
            total=1,
            previous_scored=int(before is not None),
            previous_full=int(before == 1),
            previous_kept=int(then),
            previous_pending=int(before is None),
            scored=int(score is not None),
            full=int(score == 1),
            loss=int(score == 0),
            kept=int(now),
            pending=int(score is None),
            changed_prior=int(before is not None and score != before),
            restored=int(before is None and score is not None),
            restored_full=int(before is None and score == 1),
            restored_loss=int(before is None and score == 0),
            added_tracks=int(now and not then),
            removed_tracks=int(then and not now),
        )
        r = OUT / ("t29-gym-replay-" + sha(s.case.encode())[:16])
        data = read(r / "settled.json")
        index.append(
            dict(
                group=group,
                batch=root(b).name,
                shard=b.name,
                case_sha256=v["case_sha256"],
                sample_sha256=h,
                answer=v["identity"],
                first=read(r / "origin.json")["first"],
                replay=data["identity"],
                patch=read(r / "origin.json")["patch"],
                prior=before,
                prior_issue=(old.get("review") or {}).get("issue"),
                score=score,
                issue=data["issue"],
                prior_retained=then,
                retained=now,
                decision=sha(encoded(v)),
                settled=sha(encoded(data)),
                ledger=str(r.relative_to(D)),
            )
        )
    require(
        len({q["replay"]["run"] for q in index})
        == len({q["replay"]["session"] for q in index})
        == len(index)
    )
    totals = sum(counts.values(), Counter())
    require(
        totals["kept"] == verified["rows"]
        and counts["original"]["total"] == 71
        and counts["supplement"]["total"] == 60
    )
    freeze(
        REPORT,
        dict(
            version=sha((BASE / "version.json").read_bytes()),
            counts=counts,
            totals=totals,
            controls=control,
            terminal=terminal(),
            training=verified,
            screening=sha(encoded(report)),
            model_calls=0,
            cleanup_completed=len(index),
            items=index,
        ),
    )
    print(abra.now(), "reviewed", counts, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with ledger.locked(CLAIM):
            resolve()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
