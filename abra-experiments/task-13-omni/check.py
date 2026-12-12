"""Read-only environment inventory and Task-12 replay. Emit aggregate evidence only."""

import collections, json, os, re, shutil, subprocess, sys, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = ROOT / "general-rollout"
T = D.parent / "task-12-scalable-rollout"
sys.path[:0] = [str(G), str(T)]
from backends import abra, analysis_host
from core import ledger, inventory, grade
from core.files import read, encoded, sha, freeze


def inventory_check():
    c = read(G / "configs/config.json")
    clear = abra.preflight(c)
    active = inventory.scan()
    own = {p.parent.name for p in D.glob("**/runs/*/receipt.json")}
    return dict(
        revision=c["revision"],
        identity_verified=True,
        startup_empty=True,
        cleared_keys={k: len(v) for k, v in clear.items()},
        active=dict(collections.Counter(r["status"] for r in active)),
        active_ids_sha256=sha(encoded(sorted(r["runId"] for r in active))),
        tracked=len(own),
        active_tracked=sum(r["runId"] in own for r in active),
        cli=read(Path(shutil.which("abra")).resolve().parents[1] / "package.json")[
            "version"
        ],
        node=subprocess.check_output(["node", "-v"], text=True).strip(),
        docker=json.loads(
            subprocess.check_output(["docker", "info", "--format", "{{.Images}}"])
        ),
        images_sha256=sha(
            subprocess.check_output(
                ["docker", "image", "ls", "--no-trunc", "--digests"]
            )
        ),
        quota_paused=grade.quota(c).paused(),
        analysis=analysis_host.ssh(
            "~/bin/crane version && df -B1 --output=avail ~ | tail -1", timeout=40
        )
        .decode()
        .split(),
    )


def replay():
    import verify_export as v

    root = T / "task12-formal"
    rows = ledger.manifest(root, G, historical=True)
    v.ledger = type(
        "Frozen",
        (),
        dict(
            manifest=staticmethod(lambda r, g: rows if r == root and g == G else None),
            Sample=ledger.Sample,
        ),
    )
    result = {}
    v.freeze = lambda p, x: result.update(x)
    v.verify(root, read(root / "checks/export.json")["file"], False)
    counts = collections.Counter(s.dataset for s in rows)
    if result["verified"] != sum(counts.values()) or len(counts) != 7:
        raise ValueError()
    return dict(datasets=dict(counts), **result)


def alignment():
    from benchmarks import adapter
    from backends.collect import wire_events
    from backends.audit import audit_wire
    from core import archive, trajectories
    from benchmarks.aa_lcr import rows
    import context_replay as old

    lengths = [
        (len(prompt.decode().encode("utf-16-le")) + 7) // 8
        for _, _, _, prompt, _ in rows(adapter("aa_lcr")[1])
    ]
    abra.require(len(lengths) == 100 and max(lengths) <= 143360)
    root = old.R
    (sample,) = ledger.manifest(root, G, historical=True)
    proof = read(root / sample.path / "answer.json")["artifacts"]
    raw, _ = grade.original(root, sample, proof, "answer")
    src = archive.material(root, sample)
    trace = trajectories.load(src.parents[1], raw["trajectory"])
    (session,) = trace["sessions"]
    cfg = read(root / "config.json")
    journal, events = old.source(cfg, trace, session, raw["layout"])
    entries = list(map(json.loads, journal.splitlines()))
    rid = proof["identity"]["run"]
    rec = read(root / "runs" / rid / "receipt.json")
    (meta,) = rec["inputs"].values()
    (item,) = abra.cli("status", rid, "--json")["result"]
    old.terminal(raw, entries, events, item)
    spec = read(src / "inputs/task_spec.json")
    # Use the hashed runtime model table and the previously validated profile
    # evidence. The platform no longer always serves old templates.
    from configs.service import model_config

    (model,) = model_config(
        cfg["service"], cfg["model"], specs=old.B / "configs/models.json"
    )["providers"][cfg["service"]]["models"]
    model["thinkingLevelMap"] = {"max": model["thinkingLevelMap"]["max"]}
    abra.require(
        sha((src / "inputs/task_spec.json").read_bytes())
        == meta["files"]["task_spec.json"]
    )
    abra.require(raw["users"] == [spec["prompt_sha256"]])
    abra.require(model["contextWindow"] == 1048576 and model["maxTokens"] == 262144)
    wire = wire_events(entries)
    recovered = dict(raw, wire=wire)
    audit_wire(wire, model, raw["receipt"]["active_tools"])
    abra.require(grade.stop(recovered) is None)
    return dict(
        lcr_count=len(lengths),
        estimated_range=[min(lengths), max(lengths)],
        journal_sha256=session["sha256"],
        run=rid,
        ready=raw["ready_matches"],
        requests=sum(k == "abra.request" for k, _ in wire),
        compactions=sum(k == "abra.compaction" for k, _ in wire),
    )


def representative_audit(ids, comparison):
    """Join the immutable third-round denominator to actual materials and judge results."""
    from benchmarks import adapter
    from core.archive import material
    from preflight import inspect_inputs, SOLVE_TIMEOUT_SEC

    source = D / "checks/round3/representatives-2026-12-10T16-23-08.425188+00-00.json"
    rows = read(source)["samples"]
    judgments = {
        (r["batch"], ledger.Sample(**r["sample"])): r
        for r in comparison
        if r["group"] == "representative"
    }
    abra.require(
        len(judgments) == sum(r["group"] == "representative" for r in comparison) == 10
    )
    manifests, counts, protocols = {}, collections.Counter(), {}
    expected = collections.defaultdict(dict)
    current = collections.defaultdict(dict)
    seen = set()
    for row in rows:
        b = row["dataset"]
        sample = ledger.Sample(b, row["case"], row["index"])
        root = D / row["batch"]
        key = (root.name, sample)
        abra.require(key not in seen)
        seen.add(key)
        if root not in manifests:
            manifests[root] = ledger.manifest(root, G, historical=True)
        meta = manifests[root][sample]
        folder = material(root, sample)
        inputs = folder / "inputs"
        abra.require(sha((folder / "reference.json").read_bytes()) == meta["reference"])
        for name, digest in meta["files"].items():
            abra.require(sha((inputs / name).read_bytes()) == digest)
        mod, lock, _ = adapter(b)
        verdict = judgments.pop(key, None)
        abra.require(bool(verdict) == hasattr(mod, "judge_payload"))
        if verdict:
            proof = read(root / sample.path / "answer.json")["artifacts"]
            abra.require(
                row["identity"] == verdict["identity"] == proof["identity"]
                and verdict["reference_sha256"] == meta["reference"]
                and verdict["archive_sha256"] == proof["archive_sha256"]
            )
        if b == "dr_tulu2" and not mod.enabled(
            read(folder / "reference.json")["split"]
        ):
            counts["suspended"] += 1
            continue
        if b in ids:
            abra.require(sample.case in ids[b])
        expected[b][sample.case] = meta
        score = (verdict or row)["result"]["score"]
        abra.require(score is not None and score == row["result"]["score"])
        counts["training" if b in ids else "public"] += 1
        spec = read(inputs / "task_spec.json")
        # The only permitted difference from the frozen inputs is the solve budget.
        old_limit = spec.get("timeout_sec", 10800)
        abra.require(old_limit == {"swe_rebench": 3000, "tmax": 600}.get(b, 10800))
        updated = dict(spec, timeout_sec=SOLVE_TIMEOUT_SEC)
        new_meta = dict(meta, files=dict(meta["files"]))
        new_meta["files"]["task_spec.json"] = sha(encoded(updated))
        if old_limit < SOLVE_TIMEOUT_SEC:
            new_meta["previous_timeout_sec"] = old_limit
        current[b][sample.case] = new_meta
        tools = inputs / "tools.json"
        summary = dict(
            backend=meta["backend"],
            timeout_sec=spec.get("timeout_sec", 10800),
            max_steps=spec.get("max_steps"),
            internet=spec.get("allow_internet"),
            post_verify_sec=spec.get("post_verify", {}).get("timeout_sec"),
            tool_count=len(read(tools) if tools.exists() else spec.get("tools", [])),
            commit=read(root / "config.json")["commit"],
            judge=bool(verdict),
            score=score,
        )
        item = protocols.setdefault(b, dict(lock_sha256=sha(encoded(lock)), samples=[]))
        item["samples"].append(summary)
        if "cases" in lock:
            item["mapped_non_control"] = sum(
                not v.get("control_only") for v in lock["cases"].values()
            )
    abra.require(not judgments and counts == dict(public=12, training=23, suspended=1))
    abra.require(
        len(protocols.keys() - ids.keys()) == 11 and ids.keys() <= protocols.keys()
    )
    mother = read(D / "data/blacklist.json")
    for b in protocols.keys() - ids.keys():
        entry = mother[b]
        public = protocols[b]
        public["mother"] = public["denominator"] = entry["count"]
        if "sample" in entry:
            sample = entry["sample"]
            path = ROOT / ".private/task-13-omni/data/samples" / (b + ".json")
            abra.require(sha(path.read_bytes()) == sample["sha256"])
            selected = read(path)
            abra.require(len(selected) == len(set(selected)) == sample["count"])
            abra.require(all(r["case"] in selected for r in rows if r["dataset"] == b))
            public["denominator"] = len(selected)
    selection = {b: list(cases) for b, cases in expected.items()}
    rebuilt = inspect_inputs(selection, expected, solve_timeout_sec=None)
    current_inputs = inspect_inputs(selection, current)
    return dict(
        source=str(source.relative_to(D)),
        counts=counts,
        datasets=protocols,
        rebuilt=rebuilt,
        current_solve_timeout_sec=SOLVE_TIMEOUT_SEC,
        current_inputs=current_inputs,
    )


def scope():
    """Check the active pools and reuse the frozen judge evidence without inference."""
    from benchmarks import adapter
    from benchmarks._llm_judge import configured
    from data.active import inventory as verify
    from live import check_scope
    from select_cases import choose

    verify()
    active = D / "data/active.json"
    pools = read(active)["pools"]
    ids, selection = choose(pools)
    check_scope(ids)
    mod, lock, _ = adapter("dr_tulu2")
    domains = collections.Counter(
        json.loads(ref)["split"]
        for _, (_, _, ref) in mod.prepare(None, lock, ids["dr_tulu2"])
    )
    abra.require(domains == {"finance": 1, "web": 1})
    cfg = configured(read(G / "configs/schedule.json")["judge"])
    path = D / "checks/rejudge" / sha(encoded(cfg)) / "comparison.json"
    prior = read(path)
    abra.require(prior["config"] == cfg)
    retained = [
        r
        for r in prior["rows"]
        if r["sample"]["dataset"] != "dr_tulu2" or mod.enabled(r["split"])
    ]
    abra.require(
        len(retained) == 18 and all(r["result"]["score"] is not None for r in retained)
    )
    return dict(
        active_sha256=sha(active.read_bytes()),
        selection=selection,
        prepared_domains=domains,
        judge=cfg,
        comparison_sha256=sha(path.read_bytes()),
        representatives=representative_audit(ids, prior["rows"]),
        historical_rejudged=len(prior["rows"]),
        active_valid=len(retained),
        new_answers=0,
        new_judgments=0,
    )


def regression():
    private = ROOT / ".private/task-13-omni"
    env = dict(
        os.environ, PYTHONPATH=os.pathsep.join(map(str, (G, private / "main-extra")))
    )
    files = sorted(
        p
        for p in G.rglob("*")
        if p.is_file()
        and not any(
            x in p.parts for x in ("__pycache__", ".ruff_cache", ".pytest_cache")
        )
    )
    tree = ledger.snapshot(G, files)
    suites = {}
    skipped = {}
    for name, args in {
        "framework": [
            sys.executable,
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            G / "tests",
        ],
        "quota_and_dispatch": [sys.executable, "-B", D / "test_gates.py"],
        "data": [private / "data/venv/bin/python", "-B", D / "data/test_data.py"],
    }.items():
        proc = subprocess.run(args, cwd=ROOT, env=env, capture_output=True)
        match = re.search(rb"Ran (\d+) tests?", proc.stderr)
        abra.require(proc.returncode == 0 and match and b"OK" in proc.stderr)
        suites[name] = int(match[1])
        skip = re.search(rb"skipped=(\d+)", proc.stderr)
        skipped[name] = int(skip[1]) if skip else 0
    previous = read(sorted((D / "checks").glob("replay-*.json"))[-1])
    for name, count in previous["datasets"].items():
        result = read(D / "checks" / ("rescore-" + name + ".json"))
        abra.require(
            result["matched"] == count
            and result["manifest"] == read(T / "task12-formal/manifest.sha256")
        )
    abra.require(tree == ledger.snapshot(G, files))
    return dict(
        tests=suites,
        skipped=skipped,
        historical=previous["datasets"],
        tree_sha256=sha(encoded(tree)),
        files=tree,
    )


if __name__ == "__main__":
    os.umask(0o077)
    action = sys.argv[1]
    try:
        result = {"started": abra.now()}
        result.update(
            dict(
                inventory=inventory_check,
                replay=replay,
                regression=regression,
                scope=scope,
                alignment=alignment,
            )[action]()
        )
        result["finished"] = abra.now()
        freeze(
            D
            / "checks"
            / (action + "-" + result["finished"][:19].replace(":", "") + ".json"),
            result,
        )
        print(json.dumps(result))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
