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

PASS_POLICIES = ("occ_ready", "post_rollout", "hard_gates")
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
    abra.resource_options(cfg)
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
    pass_policy = cfg.get("pass_policy", "occ_ready")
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
    if pass_policy == "occ_ready":
        gate_dir = rdir / "occ-gate"
        require((rdir / "training.json").exists())
        raw = (gate_dir / "decisions.json").read_bytes()
        require(sha(raw) == read(gate_dir / "decisions.sha256"))
        audit = json.loads(raw)
        kept_samples = {z["sample_sha256"] for z in audit if z["action"] == "KEEP"}
    elif pass_policy == "post_rollout":
        folder = rdir / "post-rollout" / post_rollout.VERSION
        require((rdir / "training.json").exists())
        raw = (folder / "decisions.json").read_bytes()
        require(sha(raw) == read(folder / "decisions.sha256"))
        audit = json.loads(raw)
        kept_samples = {z["sample_sha256"] for z in audit if z["action"] == "KEEP"}
        struct_path = rdir / "occ-gate" / "structural.json"
        if struct_path.exists():
            sraw = struct_path.read_bytes()
            require(sha(sraw) == read(rdir / "occ-gate" / "structural.sha256"))
            kept_samples &= {
                z["sample_sha256"] for z in json.loads(sraw) if z["action"] == "KEEP"
            }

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

    round_policy = current_policy(root)
    round_cfg = dict(
        name=rdir.name,
        purpose="native",
        pass_policy=round_policy,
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
        **abra.resource_options(cfg),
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


def prior_round_dir(rdir):
    """Return sibling round-01 directory for a native round >= 2, else None."""
    match = re.fullmatch(r"(.+)-r(\d{2})", rdir.name)
    if not match or int(match[2]) <= 1:
        return None
    r1 = rdir.parent / f"{match[1]}-r01"
    return r1 if (r1 / "experiment.json").is_file() else None


def reuse_prior_bindings(rdir, selected=None):
    """Reuse verified R1 ACR bindings and nested mirror/**/reused.json for R2+ with zero ACR calls."""
    r1 = prior_round_dir(rdir)
    if r1 is None:
        return set()
    r1_images = campaign.private(r1) / "images"
    r1_bindings = r1_images / "bindings"
    if not r1_bindings.is_dir():
        return set()
    cur_images = campaign.private(rdir) / "images"
    before_path = cur_images / "before.json"
    if not before_path.is_file():
        return set()
    before = read(before_path)
    jobs = campaign.job_list(rdir)
    reused = set()
    for job in jobs:
        if selected and job["group"] not in selected:
            continue
        repo = job["repo"]
        repo_info = before["repos"].get(repo)
        if not repo_info:
            continue
        tags = repo_info["tags"]
        rid = repo_info["rid"]
        src_loc = r1_bindings / job["group"] / job["case_sha256"]
        if not (src_loc / "source.json").is_file() or not (src_loc / "bound.json").is_file():
            continue
        r1_source = read(src_loc / "source.json")
        r1_bound = read(src_loc / "bound.json")
        ident = assets.identity(job)
        check_fields = ("group", "repo", "case_sha256", "source_sha256", "recipe")
        if not all(
            r1_source.get(k) == r1_bound.get(k) == ident[k] for k in check_fields
        ):
            continue
        h = r1_source.get("dev", {}).get("manifest", {}).get("sha256", "")
        if not re.fullmatch("[a-f0-9]{64}", h) or r1_source["dev"].get("platform") != "linux/amd64":
            continue
        base_tag = "sha-" + h[:24]
        base_digest = "sha256:" + h
        image = r1_bound["image"]
        expected_tag = (
            "task-" + job["case_sha256"][:24] + "-" + h[:12]
            if job.get("recipe")
            else base_tag
        )
        if (
            image.get("repo") != "spx-sandbox/" + repo
            or image.get("tag") != expected_tag
            or tags.get(base_tag) != base_digest
            or tags.get(expected_tag) != image.get("digest")
        ):
            continue
        if not job.get("recipe") and image["digest"] != base_digest:
            continue
        dst_loc = cur_images / "bindings" / job["group"] / job["case_sha256"]
        new_source = dict(r1_source, manifest_sha256=job["manifest_sha256"])
        new_bound = dict(r1_bound, manifest_sha256=job["manifest_sha256"])
        if not (dst_loc / "source.json").exists():
            freeze(dst_loc / "source.json", new_source)
        if not (dst_loc / "bound.json").exists():
            freeze(dst_loc / "bound.json", new_bound)
        # Write reused.json for base tag and nested wrapped tag (e.g. TMax) so settle/reconcile passes.
        mirror_base = cur_images / "mirror" / repo / base_tag
        if not (mirror_base / "reused.json").exists():
            freeze(
                mirror_base / "reused.json",
                dict(
                    digest=base_digest,
                    repo="spx-sandbox/" + repo,
                    repo_id=rid,
                    tag=base_tag,
                ),
            )
        if expected_tag != base_tag:
            mirror_wrapped = mirror_base / expected_tag
            if not (mirror_wrapped / "reused.json").exists():
                r1_wrapped = (
                    r1_images / "mirror" / repo / base_tag / expected_tag / "reused.json"
                )
                extra = read(r1_wrapped) if r1_wrapped.is_file() else {}
                freeze(
                    mirror_wrapped / "reused.json",
                    dict(
                        extra,
                        digest=image["digest"],
                        repo_id=rid,
                        recipe=job["recipe"],
                    ),
                )
        # Verify final binding matches assets.binding_for strict invariants.
        assets.binding_for(job, cur_images / "bindings", tags)
        reused.add((job["group"], job["case_sha256"]))
    return reused


def deliver(root, *, offline=False, pass_policy=None):
    """Merge first passing attempt per query across rounds, run unified OCC/post-rollout gates, and export."""
    from training import occ_gate, post_rollout, verify_index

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
    gate_folder = root / "occ-gate"
    occ_gate.seed_cache([round_dir(root, n) / "occ-gate" for n in rounds], gate_folder)
    runtime_path = round_dir(root, rounds[0]) / "runtime.json"
    if not offline and runtime_path.is_file():
        analysis_host.configure(read(runtime_path))

    active_policy = pass_policy or current_policy(root)
    require(active_policy in PASS_POLICIES)
    run_quality = active_policy == "occ_ready" or cfg.get("pass_policy", "occ_ready") == "occ_ready"
    occ_struct_report = None
    occ_qual_report = None
    ordered_for_pr, occ_struct_report, staged_map = occ_gate.screen_structural(
        gate_folder, ordered, offline=offline
    )
    kept, report = post_rollout.screen(folder, version, ordered_for_pr, offline=offline)
    if run_quality:
        pr_decisions = read(folder / "decisions.json") if (folder / "decisions.json").is_file() else []
        gaming_votes = {
            z["projection_sha256"]: sorted(z["votes"])
            for z in pr_decisions
            if z["action"] == "KEEP"
        }
        kept, occ_qual_report = occ_gate.screen_quality(
            gate_folder,
            kept,
            staged_map,
            cfg["judge"],
            offline=offline,
            gaming_votes=gaming_votes,
        )
    by_round_kept = Counter(
        str(winner_round[row["sample_sha256"]]) for _, _, row in kept
    )

    path = decisions.delivery(root, kept)
    summary = verify_index(path, sha(path.read_bytes()))
    expected_rows = (
        occ_qual_report["kept"] if occ_qual_report is not None else report["kept"]
    )
    require(
        summary["rows"] == expected_rows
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
    if occ_struct_report is not None:
        summary["occ_structural"] = dict(
            version=occ_struct_report["version"],
            eligible=occ_struct_report["eligible"],
            kept=occ_struct_report["kept"],
            dropped=occ_struct_report["dropped"],
            dropped_tokens=occ_struct_report["dropped_tokens"],
            report_sha256=sha(encoded(occ_struct_report)),
        )
    if occ_qual_report is not None:
        summary["occ_quality"] = dict(
            version=occ_qual_report["version"],
            eligible=occ_qual_report["eligible"],
            flagged=occ_qual_report["flagged"],
            kept=occ_qual_report["kept"],
            dropped=occ_qual_report["dropped"],
            dropped_tokens=occ_qual_report["dropped_tokens"],
            report_sha256=sha(encoded(occ_qual_report)),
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
