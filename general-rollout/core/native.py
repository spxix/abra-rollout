"""Round-chained native trajectory rollout orchestration over teacher query manifests."""

from collections import Counter, defaultdict
import json
import re
from pathlib import Path

from backends import abra, analysis_host
from backends.abra import require
from . import assets, campaign, decisions, ledger, pool
from .files import encoded, freeze, read, sha, write
from .prepare import BASE, PRIVATE

PASS_POLICIES = ("post_rollout", "hard_gates")
VQA_ITEMS = frozenset(("docvqa", "infographicvqa", "chartqa", "textvqa"))


def private(root):
    return PRIVATE / "native" / campaign.name_ok(root.name)


def item_to_dataset(item):
    if item.startswith("dr_tulu2_"):
        return "dr_tulu2"
    if item in VQA_ITEMS:
        return "vqa"
    return item


def build_index(sample_path, dest, *, stats_path=None, order=None):
    """Build a verified campaign index from an OCC mixture sample.jsonl manifest."""
    sample_raw = sample_path.read_bytes()
    source_sha = sha(sample_raw)
    if stats_path is not None:
        stats = read(stats_path)
        require(stats.get("sample_sha256") == source_sha)
    catalog = read(assets.CATALOG)
    grouped = defaultdict(list)
    seen = set()
    for line in sample_raw.splitlines():
        if not line:
            continue
        row = json.loads(line)
        item = row["item"]
        cid = row["question"]
        dataset = item_to_dataset(item)
        key = (dataset, cid)
        require(key not in seen)
        seen.add(key)
        grouped[item].append((dataset, cid))
    require(grouped)
    if order is not None:
        require(len(order) == len(set(order)) and set(order) == set(grouped))
        item_order = list(order)
    else:
        item_order = list(grouped)

    # Resolve material_sha256 per dataset from locked pools or public catalogs.
    by_dataset = defaultdict(set)
    for item in item_order:
        for dataset, cid in grouped[item]:
            by_dataset[dataset].add(cid)

    materials = {}
    sources = {
        "active": catalog["audit_sha256"],
        "blacklist": catalog["blacklist_sha256"],
    }
    for dataset, ids in by_dataset.items():
        if dataset in catalog["sources"]:
            sources[dataset] = catalog["sources"][dataset]
        if dataset in catalog["pools"]:
            ref = assets.binding(dataset)
            for raw in pool.records(dataset, ref["pool_index"], ids):
                rec = json.loads(raw)
                materials[(dataset, rec["id"])] = sha(raw)
        elif dataset in catalog["public"]:
            for cid in ids:
                raw = json.dumps(
                    [sources[dataset], catalog["public"][dataset], cid],
                    sort_keys=True,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                ).encode()
                materials[(dataset, cid)] = sha(raw)
        else:
            raise ValueError(f"unsupported dataset in native index: {dataset}")

    rows = []
    counts = {}
    for item in item_order:
        counts[item] = len(grouped[item])
        for dataset, cid in grouped[item]:
            rows.append(
                dict(
                    dataset=dataset,
                    item=item,
                    id=cid,
                    material_sha256=materials[(dataset, cid)],
                )
            )
    index = dict(sources=sources, rows=rows)
    assets.check_index(index)
    payload = encoded(index)
    write(dest, payload, replace=True)
    return dict(
        rows=len(rows),
        items=len(item_order),
        source_manifest_sha256=source_sha,
        index_sha256=sha(payload),
        counts_by_item=counts,
    )


def load(root):
    spec = read(root / "native.json")
    require(
        sha(encoded(spec)) == read(root / "native.sha256")
        and spec["catalog"] == sha(assets.CATALOG.read_bytes())
        and read(private(root) / "owner.json") == dict(path=str(root))
    )
    return spec


def current_policy(root):
    data = read(root / "policy.json")
    require(data["current"] in PASS_POLICIES)
    return data["current"]


def initialize(root, index_path, config_path):
    campaign.name_ok(root.name)
    cfg = read(config_path)
    require(
        cfg.get("purpose") == "native"
        and re.fullmatch("[a-f0-9]{64}", cfg.get("source_manifest_sha256", ""))
        and re.fullmatch("[a-f0-9]{40}", cfg.get("commit", ""))
        and cfg.get("direct_dispatch") is True
        and re.fullmatch("[a-f0-9]{64}", cfg.get("reuse_build_sha256", ""))
        and type(cfg.get("max_attempts")) is int
        and cfg["max_attempts"] >= 1
        and len(cfg.get("teachers", {})) == 1
        and cfg.get("control") in cfg.get("teachers", {})
        and not cfg.get("scheduler")
    )
    pass_policy = cfg.get("pass_policy", "post_rollout")
    require(pass_policy in PASS_POLICIES)
    assets.repos_for(cfg.get("image_repositories"))
    raw = index_path.read_bytes()
    require(sha(raw) == cfg["index_sha256"])
    index = json.loads(raw)
    assets.check_index(index)
    rows = index["rows"]
    require(
        list(dict.fromkeys(r["item"] for r in rows)) == cfg["order"]
        and cfg["training"]
        and set(cfg["training"]) <= set(cfg["order"])
    )
    spec = dict(
        config=cfg,
        catalog=sha(assets.CATALOG.read_bytes()),
    )
    dest = private(root)
    if (root / "native.json").exists():
        require(
            load(root) == spec
            and (dest / "index.json").read_bytes() == raw
        )
    else:
        freeze(dest / "owner.json", dict(path=str(root)))
        write(dest / "index.json", raw)
        freeze(root / "native.json", spec)
        freeze(root / "native.sha256", sha(encoded(spec)))
        write(
            root / "policy.json",
            encoded(
                dict(
                    current=pass_policy,
                    history=[
                        dict(
                            at=abra.now(),
                            previous=None,
                            current=pass_policy,
                            reason="initial",
                        )
                    ],
                )
            ),
            replace=True,
        )
    return dict(
        rows=len(rows),
        items=len(cfg["order"]),
        max_attempts=cfg["max_attempts"],
        pass_policy=current_policy(root),
        index_sha256=cfg["index_sha256"],
        source_manifest_sha256=cfg["source_manifest_sha256"],
    )


def set_policy(root, policy, reason):
    load(root)
    require(policy in PASS_POLICIES and isinstance(reason, str) and reason.strip())
    data = read(root / "policy.json")
    previous = data["current"]
    entry = dict(at=abra.now(), previous=previous, current=policy, reason=reason.strip())
    data["current"] = policy
    data["history"].append(entry)
    with (root / "policy-changes.jsonl").open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    write(root / "policy.json", encoded(data), replace=True)
    return entry


def round_dir(root, round_num):
    require(type(round_num) is int and round_num >= 1)
    return root / f"{root.name}-r{round_num:02d}"


def _round_decisions(rdir):
    protocol = campaign.experiment(rdir)
    found = {}
    for name in protocol["shards"]:
        batch = rdir / name
        rows = ledger.manifest(batch, BASE, archived=True)
        eff = decisions.effective(batch, rows)
        require(eff is not None)
        for s, row in eff.items():
            key = (s.dataset, s.case)
            require(key not in found)
            found[key] = (batch, s, row)
    return protocol, found


def round_outcomes(root, round_num):
    """Evaluate one certified round under its frozen pass policy."""
    from training import post_rollout

    rdir = round_dir(root, round_num)
    policy_rec = read(rdir / "pass-policy.json")
    pass_policy = policy_rec["pass_policy"]
    require(pass_policy in PASS_POLICIES)
    _, found = _round_decisions(rdir)

    kept_samples = None
    if pass_policy == "post_rollout":
        folder = rdir / "post-rollout" / post_rollout.VERSION
        require((rdir / "training.json").exists())
        raw = (folder / "decisions.json").read_bytes()
        require(sha(raw) == read(folder / "decisions.sha256"))
        audit = json.loads(raw)
        kept_samples = {z["sample_sha256"] for z in audit if z["action"] == "KEEP"}

    passed = {}
    failed = set()
    by_item = defaultdict(Counter)
    scored = 0
    audited_pending = 0
    selected_hard = 0
    for key, (batch, s, row) in found.items():
        item = row["item"]
        by_item[item]["planned"] += 1
        if row["state"] == "scored":
            scored += 1
            by_item[item]["scored"] += 1
        else:
            audited_pending += 1
            by_item[item]["audited_pending"] += 1
        hard_ok = bool(row.get("selected"))
        if hard_ok:
            selected_hard += 1
            by_item[item]["hard_gates"] += 1
        ok = hard_ok and (
            kept_samples is None or row["sample_sha256"] in kept_samples
        )
        if ok:
            passed[key] = (batch, s, row)
            by_item[item]["passed"] += 1
        else:
            failed.add(key)
            by_item[item]["failed"] += 1
    summary = dict(
        round=round_num,
        dir=rdir.name,
        pass_policy=pass_policy,
        planned=len(found),
        scored=scored,
        audited_pending=audited_pending,
        selected_hard_gates=selected_hard,
        passed=len(passed),
        failed=len(failed),
        by_item={k: dict(v) for k, v in sorted(by_item.items())},
    )
    return passed, failed, summary


def _round_batches(rdir_name, cfg, round_order):
    shard_plan = cfg.get("shard_plan")
    if not shard_plan:
        return [dict(name=f"{rdir_name}-main")]
    active = set(round_order)
    batches = []
    covered = set()
    for spec in shard_plan:
        units = [u for u in spec["units"] if u in active]
        if not units:
            continue
        batches.append(dict(name=f"{rdir_name}-{spec['suffix']}", units=units))
        covered.update(units)
    require(covered == active)
    return batches


def prepare_round(root, round_num, *, build_file=None):
    spec = load(root)
    cfg = spec["config"]
    require(type(round_num) is int and 1 <= round_num <= cfg["max_attempts"])
    dest = private(root)
    full_raw = (dest / "index.json").read_bytes()
    require(sha(full_raw) == cfg["index_sha256"])
    full_index = json.loads(full_raw)

    passed_prior = set()
    for prev in range(1, round_num):
        passed_prev, _, _ = round_outcomes(root, prev)
        passed_prior.update(passed_prev)

    selected_rows = [
        r for r in full_index["rows"] if (r["dataset"], r["id"]) not in passed_prior
    ]
    if not selected_rows:
        return dict(round=round_num, remaining=0, done=True)

    rdir = round_dir(root, round_num)
    round_index = dict(sources=full_index["sources"], rows=selected_rows)
    round_index_raw = encoded(round_index)
    round_index_sha = sha(round_index_raw)
    round_index_path = dest / f"round-{round_num:02d}-index.json"
    if round_index_path.exists():
        require(round_index_path.read_bytes() == round_index_raw)
    else:
        write(round_index_path, round_index_raw)

    round_order = list(dict.fromkeys(r["item"] for r in selected_rows))
    round_training = [u for u in cfg["training"] if u in round_order]
    teacher_name = cfg["control"]
    teacher_provider = cfg["teachers"][teacher_name]["provider"]

    round_cfg = dict(
        name=rdir.name,
        purpose="native",
        source_manifest_sha256=cfg["source_manifest_sha256"],
        commit=cfg["commit"],
        index_sha256=round_index_sha,
        order=round_order,
        training=round_training,
        control=teacher_name,
        teachers={
            teacher_name: dict(
                provider=teacher_provider,
                batches=_round_batches(rdir.name, cfg, round_order),
            )
        },
        judge=cfg["judge"],
        scoring=cfg["scoring"],
        solve_timeout_sec=cfg["solve_timeout_sec"],
        limits=cfg["limits"],
        direct_dispatch=True,
        independent_tool_runs=cfg.get("independent_tool_runs", True),
        reuse_build_sha256=cfg["reuse_build_sha256"],
    )
    if "image_repositories" in cfg:
        round_cfg["image_repositories"] = cfg["image_repositories"]
    if "exclusive_account" in cfg:
        round_cfg["exclusive_account"] = cfg["exclusive_account"]

    rdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    round_cfg_path = rdir / "campaign-config.json"
    freeze(round_cfg_path, round_cfg)
    result = campaign.initialize(rdir, round_index_path, round_cfg_path)

    source_build = Path(build_file) if build_file else (root / "build.json")
    if source_build.is_file():
        braw = source_build.read_bytes()
        require(sha(braw) == cfg["reuse_build_sha256"])
        target_build = rdir / "build.json"
        if target_build.exists():
            require(target_build.read_bytes() == braw)
        else:
            write(target_build, braw)

    policy_path = rdir / "pass-policy.json"
    if not policy_path.exists():
        freeze(
            policy_path,
            dict(round=round_num, pass_policy=current_policy(root)),
        )
    return dict(
        round=round_num,
        dir=rdir.name,
        pass_policy=read(policy_path)["pass_policy"],
        index_sha256=round_index_sha,
        **result,
    )


def _initialized_rounds(root, max_attempts):
    rounds = []
    for n in range(1, max_attempts + 1):
        rdir = round_dir(root, n)
        if (rdir / "experiment.json").exists():
            rounds.append(n)
        else:
            break
    return rounds


def _seed_screen_cache(root, rounds, folder):
    from training import post_rollout

    target_cache = folder / "cache"
    for n in rounds:
        src_cache = (
            round_dir(root, n) / "post-rollout" / post_rollout.VERSION / "cache"
        )
        if not src_cache.is_dir():
            continue
        for p in sorted(src_cache.glob("*.json")):
            dest = target_cache / p.name
            if dest.exists():
                continue
            item = read(p)
            require(sha(encoded(item["key"])) + ".json" == p.name)
            freeze(dest, item)


def deliver(root, *, offline=False):
    """Merge first passing attempt per query across rounds, run unified post-rollout, and export."""
    from training import post_rollout, verify_index

    spec = load(root)
    cfg = spec["config"]
    rounds = _initialized_rounds(root, cfg["max_attempts"])
    require(rounds)
    full_raw = (private(root) / "index.json").read_bytes()
    require(sha(full_raw) == cfg["index_sha256"])
    full_index = json.loads(full_raw)

    per_round_passed = {}
    round_summaries = []
    for n in rounds:
        passed, _, summary = round_outcomes(root, n)
        per_round_passed[n] = passed
        round_summaries.append(summary)

    ordered = []
    winner_round = {}
    by_round_selected = Counter()
    for r in full_index["rows"]:
        key = (r["dataset"], r["id"])
        for n in rounds:
            if key in per_round_passed[n]:
                entry = per_round_passed[n][key]
                ordered.append(entry)
                winner_round[entry[2]["sample_sha256"]] = n
                by_round_selected[str(n)] += 1
                break

    version = post_rollout.policy(cfg["judge"])
    folder = root / "post-rollout" / post_rollout.VERSION
    _seed_screen_cache(root, rounds, folder)
    runtime_path = round_dir(root, rounds[0]) / "runtime.json"
    if not offline and runtime_path.is_file():
        analysis_host.configure(read(runtime_path))

    kept, report = post_rollout.screen(folder, version, ordered, offline=offline)
    by_round_kept = Counter(
        str(winner_round[row["sample_sha256"]]) for _, _, row in kept
    )

    path = decisions.delivery(root, kept)
    summary = verify_index(path, sha(path.read_bytes()))
    require(
        summary["rows"] == report["kept"]
        and summary["supervision_tokens"]
        == sum(r["k3"]["supervision_tokens"] for _, _, r in kept)
    )
    summary["native"] = dict(
        source_manifest_sha256=cfg["source_manifest_sha256"],
        total_queries=len(full_index["rows"]),
        max_attempts=cfg["max_attempts"],
        rounds_executed=rounds,
        by_round_selected=dict(by_round_selected),
        by_round_kept=dict(by_round_kept),
        rounds=round_summaries,
    )
    summary["post_rollout"] = dict(
        version=version["version"],
        eligible=report["eligible"],
        dropped=report["dropped"],
        report_sha256=sha(encoded(report)),
    )
    freeze(root / "training.json", dict(file=path.name, **summary))
    return summary


def status(root):
    spec = load(root)
    cfg = spec["config"]
    full_raw = (private(root) / "index.json").read_bytes()
    require(sha(full_raw) == cfg["index_sha256"])
    total = len(json.loads(full_raw)["rows"])
    rounds = _initialized_rounds(root, cfg["max_attempts"])
    cumulative = set()
    details = []
    for n in rounds:
        rdir = round_dir(root, n)
        policy_rec = read(rdir / "pass-policy.json")
        certified = all(
            (rdir / name / "decisions.json").exists()
            for name in campaign.experiment(rdir)["shards"]
        )
        screened = (rdir / "training.json").exists()
        ready = certified and (
            policy_rec["pass_policy"] == "hard_gates" or screened
        )
        if ready:
            passed, _, summary = round_outcomes(root, n)
            cumulative.update(passed)
            details.append(
                dict(
                    **summary,
                    certified=True,
                    screened=screened,
                    cumulative_passed=len(cumulative),
                    remaining=total - len(cumulative),
                )
            )
        else:
            planned = sum(
                len(u["ids"])
                for shard in campaign.experiment(rdir)["shards"].values()
                for u in shard["units"].values()
            )
            details.append(
                dict(
                    round=n,
                    dir=rdir.name,
                    pass_policy=policy_rec["pass_policy"],
                    planned=planned,
                    certified=certified,
                    screened=screened,
                )
            )
    return dict(
        total_queries=total,
        max_attempts=cfg["max_attempts"],
        current_policy=current_policy(root),
        source_manifest_sha256=cfg["source_manifest_sha256"],
        rounds=details,
    )
