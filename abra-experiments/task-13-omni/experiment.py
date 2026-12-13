"""Prepare immutable experiment bindings and delegate execution to general-rollout."""

import json
import os
import sys
from pathlib import Path
from collections import defaultdict

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = ROOT / "general-rollout"
sys.path.insert(0, str(G))
from core.files import read, freeze, sha, encoded
from core import ledger
from core.pool import DATA
from backends.abra import require

HOME = DATA / "processed/omni"


def binding(name, ids, images=None):
    if name == "browsecomp":
        return dict(
            source_sha256=sha((G / "benchmarks" / name / "source.json").read_bytes()),
            corpus=dict(
                path="omni/data/browsecomp.jsonl",
                sha256=read(D / "data/blacklist.json")[name]["decrypted_sha256"],
            ),
        )
    indices = read(D / "data/indices.json")
    if name not in indices:
        return None
    pool = indices[name]
    approved = read(D / "data/active.json")["pools"][name]
    require(
        pool["sha256"] == approved["sha256"]
        and pool["count"] == approved["accepted"]
        and approved["rescan_hits"] == 0
    )
    result = dict(
        source_sha256=sha((G / "benchmarks" / name / "source.json").read_bytes()),
        pool_index=dict(
            pool,
            pool=name,
            rescan_hits=approved["rescan_hits"],
            audit_sha256=sha((D / "data/active.json").read_bytes()),
        ),
    )
    if name in ("swe_rebench", "tmax"):
        keys = [sha(cid.encode()) for cid in ids]
        result["cases"] = {key: images[name][key] for key in keys}
    return result


def manifest(cfg, model):
    summary = read(D / "data" / (cfg["name"] + "-" + model + ".json"))
    raw = (HOME / cfg["name"] / model / "manifest.json").read_bytes()
    require(sha(raw) == summary["manifest_sha256"])
    rows = json.loads(raw)["rows"]
    require(
        len(rows) == summary["selected"] == len({(r["dataset"], r["id"]) for r in rows})
    )
    return summary, rows


def batch_root(cfg, model, phase):
    name = cfg[model].get("batches", {}).get(phase, f"{cfg['name']}-{model}-{phase}")
    require(name and Path(name).name == name and name not in (".", ".."))
    return D / name


def batch_roots(summary):
    for path in sorted(D.glob("*/selection.json")):
        selected = read(path)
        if (
            isinstance(selected, dict)
            and selected.get("manifest_sha256") == summary["manifest_sha256"]
        ):
            yield path.parent


def is_pilot(root):
    return "validated_units" not in read(root / "schedule.json")


def pilot_receipt(summary, spec):
    (path,) = (
        p / "checks/accepted.json"
        for p in batch_roots(summary)
        if (p / "checks/accepted.json").exists() and is_pilot(p)
    )
    doc = read(path)
    require(
        doc["accepted"]
        and doc["commit"] == spec["commit"]
        and doc["manifest_sha256"] == summary["manifest_sha256"]
    )
    return path


def prepare(cfg, model, phase, units=None, limit=None):
    from core.build import verified
    from core.units import partition
    from backends import abra
    from core.grade import quota
    import subprocess

    root = batch_root(cfg, model, phase)
    summary, rows = manifest(cfg, model)
    spec = cfg[model]
    pilot = phase == "pilot"
    first = spec["pilot"]
    if units is None:
        units = (
            first if pilot else [k for k in cfg["order"] if k not in cfg["image_units"]]
        )
    require(len(set(units)) == len(units) and set(units) <= set(cfg["order"]))
    with ledger.locked(D / "checks" / cfg["name"]):
        taken = set()
        for other in batch_roots(summary):
            if other == root:
                continue
            old = read(other / "selection.json")
            for u, group in old["units"].items():
                taken.update((group["dataset"], cid) for cid in group["ids"])
        chosen = {}
        images = defaultdict(dict)
        for u in units:
            available = [
                r
                for r in rows
                if r["item"] == u and (r["dataset"], r["id"]) not in taken
            ]
            selected = available[: 1 if pilot else limit]
            require(selected)
            b = selected[0]["dataset"]
            if u in cfg["image_units"]:
                for r in selected:
                    key = sha(r["id"].encode())
                    rec = read(
                        D / "runtime/mirror" / cfg["name"] / b / key / "bound.json"
                    )
                    require(
                        rec["manifest_sha256"]
                        == read(D / "data" / (cfg["name"] + "-deepseek.json"))[
                            "manifest_sha256"
                        ]
                        and rec["case_sha256"] == key
                        and rec["group"] == b
                    )
                    images[b][key] = dict(image=rec["image"])
            chosen[u] = dict(dataset=b, ids=[r["id"] for r in selected])
        freeze(
            root / "selection.json",
            dict(manifest_sha256=summary["manifest_sha256"], units=chosen),
        )
    ids = defaultdict(list)
    for group in chosen.values():
        ids[group["dataset"]].extend(group["ids"])
    order = list(ids)
    schedule = dict(
        order=order,
        judge=cfg["judge"],
        ids=ids,
        units=chosen,
        unit_order=units,
        bindings={k: v for k in order if (v := binding(k, ids[k], images))},
    )
    if not pilot:
        evidence = pilot_receipt(summary, spec)
        schedule["validated_units"] = {
            u: dict(
                path=os.path.relpath(evidence, root), sha256=sha(evidence.read_bytes())
            )
            for u in units
        }
    partition(schedule)
    commit = spec["commit"]
    base = read(G / "configs/config.json")
    c = dict(
        base,
        **{
            k: spec[k]
            for k in ("model", "service", "quota", "thinking_level", "commit")
        },
    )
    profile = abra.cli("profile", "--json")
    c.update(
        revision=profile["revision"],
        image=verified(D / "g1" / commit[:12], commit),
        scoring=cfg["scoring"],
        solve_timeout_sec=cfg["solve_timeout_sec"],
        isolation_mode="sample",
        min_batch=1,
        max_batch=4,
        merge_seconds=0,
        monitor_inventory=True,
        share_material=True,
        verification_peer_dirs=["g1/" + commit[:12]],
        slots=int(pilot),
        sandbox_slots=2 * int(pilot),
        service_slots=2 * int(pilot),
        tool_slots=2 * int(pilot),
        verification_slots=int(pilot),
        judge_workers=int(pilot),
    )
    source = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    c["source_commit"] = source
    require(
        not subprocess.check_output(
            ["git", "status", "--porcelain", "--", "general-rollout"], cwd=ROOT
        )
    )
    require(not quota(c).paused() and not quota(cfg["judge"]).paused())
    for key in order:
        model_entry = abra.entry(c, schedule, key, tools=False)
        require(
            model_entry["thinkingLevelMap"]
            == {spec["thinking_level"]: spec["thinking_level"]}
        )
    freeze(root / "config.json", c)
    freeze(root / "schedule.json", schedule)
    proc = subprocess.run(
        [sys.executable, "-B", G / "rollout", "check", root], capture_output=True
    )
    if proc.returncode:
        raise RuntimeError("material validation")
    actual = ledger.manifest(root, G)
    require(
        [(s.dataset, s.case) for s in actual]
        == [(b, cid) for b in order for cid in ids[b]]
    )
    if model == "gemini":
        _, parent = manifest(cfg, "deepseek")
        require(
            {(r["item"], r["id"], r["material_sha256"]) for r in rows}
            <= {(r["item"], r["id"], r["material_sha256"]) for r in parent}
        )
    freeze(
        root / "checks/material.json",
        dict(
            samples=len(actual),
            manifest=read(root / "manifest.sha256"),
            order_sha256=sha(encoded([vars(s) for s in actual])),
        ),
    )
    print(root.name, len(actual), read(root / "manifest.sha256"), flush=True)


def peer_slots(root, peers):
    """A partially completed Run can retain fewer slots than its original case count."""
    from collections import Counter

    totals = Counter()
    for rec in peers.values():
        if rec["kind"] == "answer":
            totals[rec["experiment"]] += len(rec["ids"])
    for path in root.parent.glob("*/selection.json"):
        other = path.parent
        if other == root or not (other / "config.json").is_file():
            continue
        config = read(other / "config.json")
        if (
            not config.get("monitor_inventory")
            or not (other / "schedule.json").exists()
            or "units" not in read(other / "schedule.json")
        ):
            continue
        state = other / "status.json"
        if not state.exists() and other.name in totals:
            continue
        status = read(state) if state.exists() else {}
        retained = status.get("reserved", {}).get("answer", 0)
        if (
            status
            and status["scored"] + status["quarantined"] == status["planned"]
            and not retained
            and other.name not in totals
        ):
            continue
        cap = other / "capacity.json"
        requested = read(cap)["slots"] if cap.exists() else config["slots"]
        totals[other.name] = max(
            requested,
            retained,
            (status.get("applied_capacity") or {}).get("slots", requested),
        )
    return dict(totals)


def preflight(root):
    import subprocess, shutil
    from backends import abra
    from core import inventory, grade
    from core.dispatch import external_runs

    c = read(root / "config.json")
    clear = abra.preflight(c)
    rows = ledger.manifest(root, G)
    active = inventory.scan()
    peers, unknown = external_runs(
        root, c, {p.parent.name for p in root.glob("runs/*/receipt.json")}, active
    )
    schedule = read(root / "schedule.json")
    judge = schedule["judge"]
    require(not grade.quota(c).paused() and not grade.quota(judge).paused())
    require(not unknown and not (root / "retirement.json").exists())
    cap = read(root / "capacity.json") if (root / "capacity.json").exists() else c
    allocations = peer_slots(root, peers)
    require(sum(allocations.values()) + cap["slots"] <= 128)
    require(
        read(root / "checks/material.json")["manifest"]
        == read(root / "manifest.sha256")
    )
    version = read(Path(shutil.which("abra")).resolve().parents[1] / "package.json")[
        "version"
    ]
    now = abra.now()
    result = dict(
        at=now,
        cli=version,
        node=subprocess.check_output(["node", "-v"], text=True).strip(),
        samples=len(rows),
        identity_verified=True,
        clear={k: len(v) for k, v in clear.items()},
        active=len(active),
        peer_slots=allocations,
        commit=c["commit"],
        image=c["image"],
        revision=c["revision"],
        service=c["service"],
        judge=judge["service"],
        slots=cap["slots"],
        quota_paused=False,
        source=c["source_commit"],
    )
    freeze(root / "checks" / ("preflight-" + now.replace(":", "-") + ".json"), result)
    print(result, flush=True)


if __name__ == "__main__":
    import traceback

    os.umask(0o077)
    try:
        action, path, model, phase, *args = sys.argv[1:]
        cfg = read(Path(path))
        root = batch_root(cfg, model, phase)
        if action == "prepare":
            prepare(cfg, model, phase, args or None)
        elif action == "run":
            preflight(root)
            os.execv(
                sys.executable,
                [sys.executable, "-B", str(G / "rollout"), "run", str(root)],
            )
        else:
            raise ValueError("unknown command")
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
