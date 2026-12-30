"""One pinned question index and experiment configuration, shared across batches."""

from collections import defaultdict
from contextlib import contextmanager
from types import SimpleNamespace
import json, os, re, subprocess
import fcntl

from training import counts as token_counts
from backends import abra
from backends.abra import require
from backends.audit import fixed_transport
from . import (
    allocation,
    assets,
    build,
    decisions,
    inventory,
    ledger,
    prepare,
    trajectories,
    units,
)
from .files import encoded, read, sha, freeze, write
from .prepare import BASE, PRIVATE


def name_ok(name):
    require(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]*", name))
    return name


def private(root):
    return PRIVATE / "campaigns" / name_ok(root.name)


PURPOSES = ("collection", "validation", "native")


def purpose_record(dest, purpose, index_sha256):
    require(purpose in PURPOSES)
    return dict(
        purpose=purpose,
        index_sha256=index_sha256,
        owner_sha256=sha((dest / "owner.json").read_bytes()),
    )


def indexes(purpose="collection", *, exclude=None):
    """Yield only matching ledgers. Unlabelled history keeps its original reservation."""
    require(purpose in PURPOSES)
    for path in sorted((PRIVATE / "campaigns").glob("*/index.json")):
        if path.parent == exclude:
            continue
        marker = path.with_name("purpose.json")
        role = "collection"
        if marker.exists():
            record = read(marker)
            role = record["purpose"]
            require(role in PURPOSES)
            if role != purpose:
                continue
            require(record == purpose_record(path.parent, role, sha(path.read_bytes())))
        if role == purpose:
            yield path


def reserved_ids(names, *, purpose="collection", exclude=None):
    reserved = {name: set() for name in names}
    if reserved:
        for path in indexes(purpose, exclude=exclude):
            for row in read(path)["rows"]:
                if row["dataset"] in reserved:
                    reserved[row["dataset"]].add(row["id"])
    return reserved


@contextmanager
def reservation_lock():
    directory = PRIVATE / "campaigns"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / ".reservations.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def reserve_index(root, cfg, index, raw, *, check_training=None):
    """Check again under a shared lock so a previously generated index cannot double-book."""
    dest = private(root)
    purpose = cfg.get("purpose", "collection")
    require(purpose in PURPOSES)
    if purpose == "native":
        require(re.fullmatch("[a-f0-9]{64}", cfg.get("source_manifest_sha256", "")))
    with reservation_lock():
        path = dest / "index.json"
        marker = dest / "purpose.json"
        if path.exists():
            # Restarting a frozen campaign must not change its purpose or contents.
            require(
                path.read_bytes() == raw
                and read(dest / "owner.json") == dict(path=str(root))
            )
            if marker.exists():
                require(
                    read(marker) == purpose_record(dest, purpose, cfg["index_sha256"])
                )
            else:
                require(purpose == "collection")
            return
        if check_training is not None:
            require(purpose == "collection" and cfg["training"])
            check_training(root, cfg, index)
        elif purpose == "collection" and cfg["training"]:
            training = set(cfg["training"])
            requested = defaultdict(set)
            for r in index["rows"]:
                if r["item"] in training:
                    requested[r["dataset"]].add(r["id"])
            previous = reserved_ids(requested, exclude=dest)
            if any(
                not ids.isdisjoint(previous[name]) for name, ids in requested.items()
            ):
                raise ValueError("training index overlaps a prior collection")
        freeze(dest / "owner.json", dict(path=str(root)))
        freeze(marker, purpose_record(dest, purpose, cfg["index_sha256"]))
        write(path, raw)


def pilot_names(shard):
    pilot = shard.get("pilot")
    return pilot if isinstance(pilot, list) else ([pilot] if pilot else [])


def plan(cfg, index):
    """Generate disjoint shards in submitted order, independently for each teacher."""
    order = cfg["order"]
    rows = index["rows"]
    require(
        list(dict.fromkeys(x["item"] for x in rows)) == order
        and set(cfg["training"]) <= set(order)
    )
    groups = defaultdict(list)
    for r in rows:
        groups[r["item"]].append(r)
    shards = {}
    teachers = set()
    for teacher, model in cfg["teachers"].items():
        key = (model["provider"]["service"], model["provider"]["model"])
        require(key not in teachers)
        teachers.add(key)
        used = set()
        for spec in model["batches"]:
            name = name_ok(spec["name"])
            require(name not in shards)
            selected = {}
            for unit in spec.get("units", order):
                if unit in spec.get("exclude", []):
                    continue
                require(unit in groups and unit not in selected)
                part = [r for r in groups[unit] if (r["dataset"], r["id"]) not in used][
                    : spec.get("take")
                ]
                if not part:
                    continue
                (dataset,) = {r["dataset"] for r in part}
                selected[unit] = dict(dataset=dataset, ids=[r["id"] for r in part])
                used.update((dataset, r["id"]) for r in part)
            require(selected)
            names = pilot_names(spec)
            if "pilot" in spec:
                require(1 <= len(names) <= 3 and len(set(names)) == len(names))
            for key_name in names:
                pilot = shards[key_name]
                require(pilot["teacher"] == teacher and not pilot.get("pilot"))
                require(1 <= sum(len(v["ids"]) for v in pilot["units"].values()) <= 3)
                if len(names) > 1:
                    first = shards[names[0]]
                    require(
                        pilot["units"].keys() == first["units"].keys()
                        and len(pilot["units"]) == 1
                        and len(next(iter(pilot["units"].values()))["ids"]) == 1
                        and pilot.get("require_tool") == first.get("require_tool")
                    )
            shards[name] = dict(
                teacher=teacher, pilot=spec.get("pilot"), units=selected
            )
            if spec.get("require_thinking"):
                require(not names)
                shards[name]["require_thinking"] = True
            if spec.get("require_tool"):
                require(not names)
                shards[name]["require_tool"] = True
        require(len(used) == len(rows))
    if "scheduler" in cfg:
        from .scheduler import validate

        validate(cfg, shards)
    return shards


def initialize(root, index_path, config, *, check_training=None):
    name_ok(root.name)
    cfg = read(config)
    abra.resource_options(cfg)
    require(re.fullmatch("[a-f0-9]{40}", cfg["commit"]))
    raw = index_path.read_bytes()
    require(sha(raw) == cfg["index_sha256"])
    index = json.loads(raw)
    groups = assets.check_index(index)
    shards = plan(cfg, index)
    dest = private(root)
    repos = assets.repos_for(cfg.get("image_repositories"))
    jobs = [
        j
        for n, ids in groups.items()
        for j in assets.jobs_for(n, ids, cfg["index_sha256"], repos=repos)
    ]
    protocol = dict(
        config=cfg,
        shards=shards,
        jobs_sha256=sha(encoded(jobs)),
        catalog=sha(assets.CATALOG.read_bytes()),
    )
    if cfg["training"]:
        from training import occ_gate, post_rollout

        protocol["post_rollout"] = post_rollout.policy(
            cfg["judge"], cfg.get("training_tokenizer")
        )
        pass_policy = cfg.get("pass_policy", "occ_ready")
        require(pass_policy in occ_gate.PASS_POLICIES)
        protocol["pass_policy"] = pass_policy
    reserve_index(root, cfg, index, raw, check_training=check_training)
    freeze(dest / "images.json", jobs)
    freeze(root / "experiment.json", protocol)
    freeze(root / "experiment.sha256", sha(encoded(protocol)))
    allocation.init(root, shards, cfg["limits"])
    return dict(
        rows=len(index["rows"]),
        shards={
            k: sum(len(x["ids"]) for x in v["units"].values())
            for k, v in shards.items()
        },
        images=len(jobs),
    )


def experiment(root):
    protocol = read(root / "experiment.json")
    cfg = protocol["config"]
    require(
        sha(encoded(protocol)) == read(root / "experiment.sha256")
        and protocol["catalog"] == sha(assets.CATALOG.read_bytes())
        and read(root / "limits.json")
        == dict(batches=list(protocol["shards"]), limits=cfg["limits"])
        and read(private(root) / "owner.json") == dict(path=str(root))
    )
    return protocol


def job_list(root):
    raw = (private(root) / "images.json").read_bytes()
    require(sha(raw) == experiment(root)["jobs_sha256"])
    return json.loads(raw)


def source_version():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=BASE, text=True).strip()

    require(not git("status", "--porcelain", "--", "."))
    return git("rev-parse", "HEAD")


def exclusive_account(root, cfg):
    # Before scoped dispatch, frozen preflights always required an idle account.
    previous = root / "preflight.json"
    legacy = previous.exists() and "active" in read(previous)
    exclusive = cfg.get("exclusive_account", legacy)
    require(type(exclusive) is bool)
    return exclusive


def check_inventory(before, jobs, protocol, base, *, exclusive, reuse):
    if not before["sandboxes"]:
        return
    # Shared collections using prebuilt images on DinD/local make no FC mutations.
    # Keep the entire inventory for readback, including unrelated active tenants.
    from benchmarks import adapter

    is_native = (protocol.get("config") or {}).get("purpose") == "native"
    require(reuse and not exclusive and not base.get("backends"))
    shared_collection = (protocol.get("config") or {}).get(
        "purpose", "collection"
    ) == "collection"
    allowed = ("local", "dind") if is_native or shared_collection else ("local",)
    if not is_native:
        require(not jobs)
    for shard in protocol["shards"].values():
        for unit in shard["units"].values():
            require(adapter(unit["dataset"])[2] in allowed)


def control(root, worktree, upstream):
    from backends import mirror
    from .grade import quota
    from backends.analysis_host import configure

    protocol = experiment(root)
    cfg = protocol["config"]
    repo = abra.harness(cfg)
    commit = build.version(worktree, upstream, cfg["commit"], repo)
    source = source_version()
    base = read(BASE / "configs/config.json")
    base.update(abra.resource_options(cfg))
    base.update(
        commit=commit,
        revision=abra.cli("profile", "--json")["revision"],
        source_commit=source,
    )
    if repo == "abralite":
        base.update(
            harness=repo, image=None, lite_defaults=build.lite_defaults(worktree)
        )
    if "training_tokenizer" in cfg:
        base["training_tokenizer"] = cfg["training_tokenizer"]
    c = dict(base, **cfg["teachers"][cfg["control"]]["provider"])
    configure(c)
    clear = abra.preflight(c)
    exclusive = exclusive_account(root, cfg)
    allowed = {p.parent.name for p in root.glob("default/runs/*/receipt.json")}
    if exclusive:
        require(all(r["runId"] in allowed for r in inventory.scan()))
    if not (root / "runtime.json").exists():
        require(
            all(
                p.parent.name in allowed and p.parents[2].name == "default"
                for p in root.glob("*/runs/*/receipt.json")
            )
        )
        require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    require(not quota(c).paused() and not quota(cfg["judge"]).paused())
    jobs = job_list(root)
    folder = private(root) / "images"
    if not (folder / "before.json").exists():
        before = mirror.snapshot(sorted({j["repo"] for j in jobs}))
        check_inventory(
            before,
            jobs,
            protocol,
            base,
            exclusive=exclusive,
            reuse=(root / "build.json").is_file(),
        )
        freeze(
            folder / "before.json", dict(**before, jobs_sha256=protocol["jobs_sha256"])
        )
    freeze(
        root / "preflight.json",
        dict(
            source=source,
            commit=commit,
            revision=c["revision"],
            owner=c["owner"],
            tenant=c["tenant"],
            before=sha((folder / "before.json").read_bytes()),
            cleared={k: len(v) for k, v in clear.items()},
            **({"active": 0} if exclusive else {"scope": "campaign"}),
            quota_paused=False,
        ),
    )
    freeze(root / "default/config.json", c)
    if "reuse_build_sha256" in cfg:
        require(sha((root / "build.json").read_bytes()) == cfg["reuse_build_sha256"])
    if cfg.get("direct_dispatch") is True:
        require(
            sha((root / "build.json").read_bytes()) == cfg["reuse_build_sha256"]
            and (not cfg["training"] or cfg.get("purpose") == "native")
            and not cfg.get("scheduler")
            and all(not shard["pilot"] for shard in protocol["shards"].values())
        )
    elif not (root / "build.json").exists():
        build.default(root, c)
    base.update(
        image=build.verified(root, commit, repo),
        scoring=cfg["scoring"],
        solve_timeout_sec=cfg["solve_timeout_sec"],
        isolation_mode="sample",
        min_batch=1,
        max_batch=4,
        merge_seconds=0,
        share_material=True,
        monitor_inventory=exclusive,
        campaign=read(root / "experiment.sha256"),
        **allocation.ZERO,
    )
    if cfg.get("direct_dispatch") is True:
        base.update(
            direct_dispatch=True,
            independent_tool_runs=cfg.get("independent_tool_runs") is True,
        )
    base["build_sha256"] = sha((root / "build.json").read_bytes())
    freeze(root / "runtime.json", base)
    return read(root / "build.json")


def synchronized(root, selected):
    from backends import mirror
    from . import native

    cfg = experiment(root)["config"]
    c = read(root / "runtime.json")
    require(build.verified(root, c["commit"], abra.harness(c)) == c["image"])
    abra.preflight(c)
    folder = private(root) / "images"
    require(
        sha((folder / "before.json").read_bytes())
        == read(root / "preflight.json")["before"]
    )
    jobs = job_list(root)
    reused = set()
    if cfg.get("purpose") == "native":
        reused = native.reuse_prior_bindings(root, selected or set(assets.REPOS))
    remaining = [
        j
        for j in jobs
        if (not selected or j["group"] in selected)
        and (j["group"], j["case_sha256"]) not in reused
    ]
    if remaining:
        mirror.synchronize(
            folder,
            jobs,
            {j["group"] for j in remaining},
            allow_shared_fc=cfg.get("purpose") == "native"
            and not exclusive_account(root, cfg)
            and not c.get("backends"),
        )
    return dict(
        bound=sum(not selected or j["group"] in selected for j in jobs),
        reused=len(reused),
    )


def binding(root, n, ids):
    cfg = experiment(root)["config"]
    repos = assets.repos_for(cfg.get("image_repositories"))
    if n not in repos:
        return assets.binding(n)
    from backends.fc import api

    acr = api.ACR()
    repo = repos[n]
    folder = private(root) / "images"
    rid = acr.repository("spx-sandbox/" + repo)
    require(
        sha((folder / "before.json").read_bytes())
        == read(root / "preflight.json")["before"]
        and read(folder / "before.json")["repos"][repo]["rid"] == rid
    )
    return assets.attached(
        n,
        ids,
        cfg["index_sha256"],
        folder / "bindings",
        api.tags(acr, rid),
        repos=repos,
    )


def config_for(root, shard):
    cfg = experiment(root)["config"]
    runtime = read(root / "runtime.json")
    require(
        abra.resource_options(runtime) == abra.resource_options(cfg)
        and runtime["monitor_inventory"] is exclusive_account(root, cfg)
        and runtime["campaign"] == read(root / "experiment.sha256")
        and runtime["commit"] == cfg["commit"]
        and runtime.get("direct_dispatch", False) is cfg.get("direct_dispatch", False)
        and (
            not runtime.get("direct_dispatch")
            or runtime["build_sha256"] == cfg["reuse_build_sha256"]
        )
        and runtime["image"] == build.verified(root, cfg["commit"], abra.harness(cfg))
        and runtime["build_sha256"] == sha((root / "build.json").read_bytes())
    )
    provider = cfg["teachers"][shard["teacher"]]["provider"]
    require(
        set(provider)
        <= set(
            (
                "model",
                "service",
                "quota",
                "thinking_level",
                "model_profile",
                "sampling_params",
                "thinking_map",
                "thinking_format",
                "single_turn_context_window",
                "single_turn_max_tokens",
                "compact_threshold",
                "lite_settings",
            )
        )
    )
    return dict(runtime, **provider)


def schedule_for(root, shard):
    ids = defaultdict(list)
    for spec in shard["units"].values():
        ids[spec["dataset"]].extend(spec["ids"])
    return dict(
        **({"require_thinking": True} if shard.get("require_thinking") else {}),
        order=list(ids),
        ids=dict(ids),
        units=shard["units"],
        unit_order=list(shard["units"]),
        judge=experiment(root)["config"]["judge"],
        bindings={n: v for n, cids in ids.items() if (v := binding(root, n, cids))},
    )


def pilot_path(root, shard):
    """Only an ordered, preassigned pilot for this shard may authorize dispatch."""
    for name in pilot_names(shard):
        batch = root / name
        path = batch / "accepted.json"
        if path.exists():
            return path
        # An unresolved singleton may advance only after a recorded isolation.
        rows = ledger.manifest(batch, BASE, archived=True)
        (s,) = rows
        result = decisions.effective(batch, rows)
        if result is None:
            incident = read(batch / "quarantine" / s.path / "incident.json")
            require(incident["sample"] == vars(s))
        else:
            require(not ready_for_approval(experiment(root)["shards"][name], result[s]))
    raise ValueError("no approved pilot")


def ready_for_approval(shard, row):
    t = row["trace"]
    if (
        row.get("harness", "abranext") == "abranext"
        and row.get("teacher", {}).get("model") == "google/gemini-4-carbon"
    ):
        settings = row.get("transport", [])
        require(settings and all(fixed_transport(value) for value in settings))
    return bool(
        row["complete"]
        and row["result"]
        and row["identity"]
        and row["http"]["answer"]
        and row["archive_verified"]
        and row["replay_verified"]
        and token_counts(row).get("full_tokens", 0) > 0
        and t["unpaired"] == 0
        and not t.get("thinking_mismatch")
        and (
            not shard.get("require_thinking")
            or (
                row.get("reasoning_responses", 0) > 0
                and decisions.select(row)["thinking"]
            )
        )
        and (
            not shard.get("require_tool") or (t.get("calls", 0) > 0 and t["turns"] >= 2)
        )
    )


def prepare_batch(batch):
    root = batch.parent
    shard = experiment(root)["shards"][batch.name]
    c = config_for(root, shard)
    require(c["source_commit"] == source_version())
    schedule = schedule_for(root, shard)
    if shard["pilot"]:
        path = pilot_path(root, shard)
        require(read(path) == accepted(path.parent))
        schedule["validated_units"] = {
            u: dict(path=os.path.relpath(path, batch), sha256=sha(path.read_bytes()))
            for u in shard["units"]
        }
    units.partition(schedule)
    for n in schedule["order"]:
        abra.entry(c, schedule, n, tools=False)
    if any(batch.name in pilot_names(s) for s in experiment(root)["shards"].values()):
        require(shard["pilot"] is None)
    freeze(batch / "config.json", c)
    freeze(batch / "schedule.json", schedule)
    if (batch / "manifest.json").exists():
        ledger.manifest(batch, BASE)
    ledger.check(
        batch, BASE, prepare.dependencies(schedule["order"]), prepare.prepare(batch)
    )
    return dict(
        rows=len(ledger.manifest(batch, BASE)), manifest=read(batch / "manifest.sha256")
    )


def verify_batch(batch, c, schedule):
    root = batch.parent
    shard = experiment(root)["shards"][batch.name]
    require(c == config_for(root, shard))
    require(
        {k: v for k, v in schedule.items() if k != "validated_units"}
        == schedule_for(root, shard)
    )
    require(
        set(schedule.get("validated_units", {}))
        == (set(shard["units"]) if shard["pilot"] else set())
    )


def accepted(batch):
    root = batch.parent
    p = experiment(root)
    shard = p["shards"][batch.name]
    cfg = config_for(root, shard)
    require(shard["pilot"] is None and cfg == read(batch / "config.json"))
    rows = ledger.manifest(batch, BASE, archived=True)
    result = decisions.effective(batch, rows)
    checks = []
    for s, row in result.items():
        unit = row["item"]
        path = batch / s.path / "pilot.json"
        rec = read(path)
        require(
            ready_for_approval(shard, row)
            and not rec["advance"]
            and row["replay_verified"]
            and row["archive_verified"]
            and rec == units.decision(batch, unit, s, rec["evidence"], False)
        )
        checks.append(sha(path.read_bytes()))
    require(1 <= len(checks) <= 3)
    export = read(batch / "evaluation.json")
    require(trajectories.verify_index(batch, rows, export) == len(checks))
    return dict(
        accepted=True,
        campaign=cfg["campaign"],
        teacher=shard["teacher"],
        index=p["config"]["index_sha256"],
        runtime=sha(encoded(cfg)),
        checks=checks,
        manifest=read(batch / "manifest.sha256"),
        export=export,
        scope=[k for k, s in p["shards"].items() if batch.name in pilot_names(s)],
    )


def verify_approval(batch, unit, proof):
    root = batch.parent
    shard = experiment(root)["shards"][batch.name]
    path = (batch / proof["path"]).resolve()
    pilot = path.parent
    require(
        pilot.parent == root
        and pilot.name in pilot_names(shard)
        and path == pilot / "accepted.json"
        and sha(path.read_bytes()) == proof["sha256"]
    )
    a = read(path)
    require(
        a.get("accepted") is True
        and unit in shard["units"]
        and batch.name in a["scope"]
        and a["runtime"] == sha(encoded(read(batch / "config.json")))
        and a == accepted(pilot)
    )


def certify(batch):
    cfg = experiment(batch.parent)["config"]
    rows = decisions.assess(batch, batch / "checks", cfg["training"])
    args = SimpleNamespace(
        quarantine=False,
        dataset=None,
        clean=False,
        min_variance=None,
        min_score=-float("inf"),
        max_score=float("inf"),
    )
    exported = trajectories.export(batch, rows, {}, args)
    require(
        trajectories.verify_index(batch, rows, exported)
        == sum(r["score"] is not None for r in rows.values())
    )
    freeze(batch / "evaluation.json", exported)
    if any(
        batch.name in pilot_names(s)
        for s in experiment(batch.parent)["shards"].values()
    ):
        shard = experiment(batch.parent)["shards"][batch.name]
        if not all(ready_for_approval(shard, row) for row in rows.values()):
            return exported
        for s, row in rows.items():
            evidence = batch / s.path / "acceptance.json"
            freeze(
                evidence,
                dict(
                    sample=vars(s),
                    identity=row["identity"],
                    request_ok=bool(row["http"]["answer"]),
                    termination_ok=row["complete"],
                    artifact_ok=row["archive_verified"],
                    score_ok=row["replay_verified"],
                    trajectory_ok=not row["trace"]["unpaired"]
                    and token_counts(row)["full_tokens"] > 0,
                ),
            )
            units.approve(batch, row["item"], s.case, evidence)
        freeze(batch / "accepted.json", accepted(batch))
    return exported


def validate_review_reader(root, shards, frozen, active):
    """Allow only the audited Flash fix for unmeasurable failed assistant turns."""
    from copy import deepcopy

    old = "42d95f5fbfa5a75f9d7a23c235f9d6f68a700e445710b255ee11148bfe3a44ab"
    new = "feb1d5a4bb672603c36c0d3dc4ef8893092ec238c5f9e2ce2041411c36b373df"
    expected = deepcopy(frozen)
    hashes = expected["reader"]["code"]
    require(hashes["flash.py"] == old)
    hashes["flash.py"] = new
    require(expected == active and shards)
    changes = {}
    for name in shards:
        batch = root / name_ok(name)
        manifest = read(batch / "manifest.json")
        update = read(batch / "recovery-update.json")
        require(
            sha((batch / "manifest.json").read_bytes())
            == read(batch / "manifest.sha256")
            == update["manifest"]
            and manifest["versions"]["training/flash.py"] == old
            and update["versions"]["training/flash.py"] == new
        )
        changes[name] = sha(encoded(update))
    return dict(before=sha(encoded(frozen)), after=sha(encoded(active)), updates=changes)


def deliver(root, *, rescreen=False, offline=False, pass_policy=None):
    from training import occ_gate, post_rollout, verify_index
    from backends import analysis_host

    p = experiment(root)
    reader_update = None
    version = p.get("post_rollout")
    folder = root / "post-rollout" / post_rollout.VERSION
    if rescreen or version or (folder / "protocol.json").exists():
        require(p["config"]["training"])
        active = post_rollout.policy(
            p["config"]["judge"], p["config"].get("training_tokenizer")
        )
        if version is not None and version != active:
            reader_update = validate_review_reader(root, p["shards"], version, active)
        version = active
    require(not offline or version)
    active_policy = (
        pass_policy or p.get("pass_policy") or p["config"].get("pass_policy")
    )
    if active_policy is None and (root / "pass-policy.json").is_file():
        active_policy = read(root / "pass-policy.json")["pass_policy"]
    if active_policy is not None:
        require(active_policy in occ_gate.PASS_POLICIES)
    data = (private(root) / "index.json").read_bytes()
    require(sha(data) == p["config"]["index_sha256"])
    found = {}
    for name, shard in p["shards"].items():
        batch = root / name
        rows = ledger.manifest(batch, BASE, archived=True)
        decisions_map = decisions.effective(batch, rows)
        trajectories.verify_index(batch, rows, read(batch / "evaluation.json"))
        for s, row in decisions_map.items():
            key = (shard["teacher"], s)
            require(key not in found)
            found[key] = batch, s, row
    ordered = [
        found.pop((teacher, ledger.Sample(r["dataset"], r["id"], 1)))
        for teacher in p["config"]["teachers"]
        for r in json.loads(data)["rows"]
    ]
    require(not found)
    if reader_update is not None:
        require(all(not row.get("selected") or row["version"] == version["reader"]
                    for _, _, row in ordered))
        freeze(folder / "reader-update.json", reader_update)
    output = root
    occ_struct_report = None
    occ_qual_report = None
    if version:
        if not offline and (root / "runtime.json").is_file():
            analysis_host.configure(read(root / "runtime.json"))
        gate_folder = root / "occ-gate"
        run_structural = active_policy in ("occ_ready", "post_rollout") or (
            active_policy is None and p["config"].get("occ_gate", False)
        )
        staged_map = {}
        if run_structural:
            ordered_for_pr, occ_struct_report, staged_map = occ_gate.screen_structural(
                gate_folder, ordered, offline=offline
            )
        else:
            ordered_for_pr = ordered
        ordered, report = post_rollout.screen(
            folder, version, ordered_for_pr, offline=offline
        )
        if active_policy == "occ_ready":
            pr_decisions = read(folder / "decisions.json")
            gaming_votes = {
                z["projection_sha256"]: sorted(z["votes"])
                for z in pr_decisions
                if z["action"] == "KEEP"
            }
            ordered, occ_qual_report = occ_gate.screen_quality(
                gate_folder,
                ordered,
                staged_map,
                p["config"]["judge"],
                offline=offline,
                gaming_votes=gaming_votes,
            )
        # Never replace the manifest of a campaign frozen before screening existed.
        if "post_rollout" not in p:
            output = folder
    path = decisions.delivery(root, ordered)
    summary = verify_index(path, sha(path.read_bytes()))
    if version:
        expected_rows = (
            occ_qual_report["kept"] if occ_qual_report is not None else report["kept"]
        )
        require(
            summary["rows"] == expected_rows
            and summary["supervision_tokens"]
            == sum(token_counts(r)["supervision_tokens"] for _, _, r in ordered)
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
    freeze(output / "training.json", dict(file=path.name, **summary))
    return summary


def settle(root):
    from backends import mirror
    from .dispatch import TERMINAL

    p = experiment(root)
    require(
        all((root / k / "retirement.json").exists() for k in p["shards"])
        and allocation.totals(read(root / "allocation.json")) == allocation.ZERO
    )
    abra.preflight(read(root / "runtime.json"))
    runs = abra.cli("list", "--all")
    states = {r["runId"]: r["status"] for r in runs}
    owned = {r.parent.name for r in root.glob("*/runs/*/receipt.json")}
    owned.add(read(root / "build.json")["run"])
    require(len(states) == len(runs) and all(states.get(k) in TERMINAL for k in owned))
    outside = sum(v not in TERMINAL for v in states.values())
    if outside:
        for name in p["shards"]:
            rec = read(root / name / "retirement.json")
            require(rec.get("readback") is True and rec.get("cloud_delete_calls") == 0)
    platform = dict(at=abra.now(), terminal=len(owned), outside_active=outside)
    folder = private(root) / "images"
    if (root / "resources.json").exists():
        return read(root / "resources.json")
    before = read(folder / "before.json")
    require(sha(encoded(before)) == read(root / "preflight.json")["before"])
    current = mirror.snapshot(before["repos"])
    report = mirror.reconcile(folder, job_list(root), current)
    freeze(folder / ("after-" + sha(encoded(current)) + ".json"), current)
    freeze(
        root / "resources.json",
        dict(
            **report,
            platform=platform,
            at=current["at"],
            after=sha(encoded(current)),
            before=sha(encoded(before)),
        ),
    )
    return report
