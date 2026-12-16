"""Batch-specific preflight, single-slot acceptance and restartable dispatch."""

import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error
from pathlib import Path

from series import (
    root_for,
    fail,
    need,
    read,
    freeze,
    sha,
    encoded,
    digest,
    read_index,
    sample,
    WORK,
    HERE,
    protect,
)
from backends import abra, analysis_host
from core import allocation, campaign, grade, inventory, ledger, build
from core.quota import exhausted
from core.files import write
import quality

HARNESS = WORK.parent / ".codex/worktrees/task-13-omni/AbraNext"
UPSTREAM = "origin/wndai/task-13-omni"
CLI = WORK / "general-rollout/rollout"


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def route(cfg, sandbox):
    provider = abra.provider(cfg, sandbox=sandbox)
    base = provider["baseUrl"].rstrip("/")
    if sandbox:
        need(base.endswith("/onerouter/v2"))
    q = grade.quota(cfg)
    out = dict(
        service=cfg["service"],
        model=cfg["model"],
        origin=sha(base.encode()),
        paused=q.paused(),
    )
    if out["paused"]:
        return out
    request = urllib.request.Request(
        base + "/models", headers={"Authorization": "Bearer " + provider["apiKey"]}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Direct)
    try:
        with opener.open(request, timeout=25) as response:
            body = json.load(response)
            out.update(
                http=response.status,
                matched=sum(r.get("id") == cfg["model"] for r in body["data"]),
                limits={
                    k: v
                    for k, v in response.headers.items()
                    if re.fullmatch(
                        r"(?:x-)?ratelimit-(limit|remaining|reset)(?:-requests|-tokens)?",
                        k,
                        re.I,
                    )
                    and v.isdigit()
                },
            )
    except urllib.error.HTTPError as e:
        out["http"] = e.code
        if exhausted(e.read().decode(errors="replace")):
            q.stop(out["origin"], "preflight")
            out.update(paused=True)
    except (OSError, ValueError, KeyError) as e:
        out.update(error=type(e).__name__)
    return out


def in_flight(root, cfg):
    """Only exclusive campaigns require an account-wide inventory before build."""
    if not campaign.exclusive_account(root, cfg):
        return dict(scope="campaign", active=None, active_sha256=None)
    active = inventory.scan()
    return dict(
        scope="account",
        active=len(active),
        active_sha256=sha(encoded(sorted(r["runId"] for r in active))),
    )


def inspect(root):
    from backends.fc import api

    protect()
    cfg = read(root / "checks/config.json")
    c = read(campaign.BASE / "configs/config.json")
    c.update(
        commit=build.version(HARNESS, UPSTREAM, cfg["commit"]),
        revision=abra.cli("profile", "--json")["revision"],
    )
    clear = abra.preflight(c)
    analysis_host.configure(c)
    need(
        analysis_host.ssh(
            "test -d " + analysis_host.sessions(c) + " && echo ok", timeout=30
        ).strip()
        == b"ok"
    )
    answer = cfg["teachers"]["gemini"]["provider"]
    need(answer["thinking_level"] == "high" and cfg["solve_timeout_sec"] == 10800)
    for tools in (False, True):
        entry = abra.entry(answer, {}, None, tools=tools)
        need(
            (entry["contextWindow"], entry["maxTokens"])
            == ((320000, 65536) if tools else (400000, 131072))
        )
    routes = [route(answer, True), route(cfg["judge"], False)]
    print("service", routes, flush=True)
    scope = in_flight(root, cfg)
    at = abra.now()
    templates = api.inventory()
    live = api.live_sandboxes()
    rec = dict(
        at=at,
        environment="eval-pre",
        owner=c["owner"],
        tenant=c["tenant"],
        mount=True,
        revision=c["revision"],
        clear={k: len(v) for k, v in clear.items()},
        **scope,
        fc_at=abra.now(),
        templates=len(templates),
        sandboxes=len(live),
        routes=routes,
        commit=c["commit"],
        config=digest(root / "checks/config.json"),
        limits=cfg["limits"],
        cli=read(
            Path(subprocess.check_output(["which", "abra"], text=True).strip())
            .resolve()
            .parents[1]
            / "package.json"
        )["version"],
        timeout_sec=cfg["solve_timeout_sec"],
        resources=abra.VM,
    )
    freeze(root / "checks" / ("preflight-" + sha(encoded(rec))[:12] + ".json"), rec)
    print({k: v for k, v in rec.items() if k != "routes"}, flush=True)
    need(not live and not any(r["paused"] for r in routes))
    need(routes[0].get("matched") == 1)
    if "scheduler" in cfg:
        need(routes[1].get("matched") == 1)
    return rec


def call(phase, path, *extra):
    print(abra.now(), path.name, phase, flush=True)
    p = subprocess.run(
        [sys.executable, "-B", CLI, phase, path, *extra], capture_output=True
    )
    if p.returncode:
        print(
            phase,
            p.returncode,
            re.findall(rb"[a-zA-Z_]+(?:Error|Exception)|[a-zA-Z_.]+\.py:\d+", p.stderr)[
                -5:
            ],
            flush=True,
        )
        raise RuntimeError("controller stopped")


def images(root):
    """Retry a transient transfer once per group, retaining the existing image tags."""
    jobs = campaign.job_list(root)
    bindings = campaign.private(root) / "images/bindings"
    missing = {}
    transient = {
        "SSLError",
        "ConnectionError",
        "ReadTimeout",
        "TimeoutExpired",
        "ConnectTimeout",
        "ChunkedEncodingError",
    }
    for group in dict.fromkeys(j["group"] for j in jobs):
        expected = {j["case_sha256"] for j in jobs if j["group"] == group}
        folder = bindings / group
        for attempt in range(3):
            actual = {p.parent.name for p in folder.glob("*/bound.json")}
            need(actual <= expected)
            left = expected - actual
            print(abra.now(), group, "bound", len(actual), len(expected), flush=True)
            if not left:
                break
            if attempt:
                errors = set()
                for key in left:
                    records = sorted((folder / key).glob("failure-*"))
                    errors.add(read(records[-1])["error"] if records else "unknown")
                if attempt == 2 or errors - transient:
                    missing[group] = len(left)
                    break
            try:
                call("sync-images", root, "--dataset", group)
            except RuntimeError:
                print(group, "checking receipts", flush=True)
    need(not missing)


def pilots(root, index):
    import operate

    shards = campaign.experiment(root)["shards"]
    slots = read(root / "allocation.json")
    allowed = {n for n, b in shards.items() if not b["pilot"]}
    need(
        not any(
            any(allocation.charge(v).values())
            for n, v in slots.items()
            if n not in allowed
        )
    )
    need(allocation.totals(slots)["slots"] <= 1)
    checks = {}
    for category in sample.PILOTS:
        for n in shards:
            if n not in allowed or not n.startswith(root.name + "-" + category + "-"):
                continue
            batch = root / n
            if not (batch / "manifest.sha256").exists():
                call("prepare", batch)
            if not (batch / "evaluation.json").exists():
                if not operate.finished(operate.snapshot(batch)):
                    allocation.grant(
                        root,
                        {
                            n: dict(
                                slots=1,
                                sandbox_slots=1,
                                tool_slots=1,
                                judge_workers=int(category == "tool"),
                            )
                        },
                    )
                    call("run", batch)
                need(operate.finished(operate.snapshot(batch)))
                if not list(batch.glob("*/*/sample_1/answer.json")):
                    need(list((batch / "quarantine").glob("*/*/*/incident.json")))
                    continue
                call("certify", batch)
            if not (batch / "report.json").exists():
                call("report", batch)
            if not (batch / "accepted.json").exists():
                print("isolated", n, flush=True)
                continue
            need(campaign.accepted(batch) == read(batch / "accepted.json"))
            (row,) = quality.check_batch(batch, index, root / "checks/quality")
            (decision,) = read(batch / "decisions.json")
            need(row["stages"]["thinking"] and decision["reasoning_responses"] > 0)
            if category == "vision":
                need(row["k3"]["images"] == 1 and row["k3"]["image_tokens"] > 0)
            if category == "tool":
                need(
                    row["trace"]["turns"] >= 2
                    and row["trace"]["calls"] > 0
                    and row["trace"]["unpaired"] == 0
                )
            checks[category] = dict(
                shard=n,
                accepted=digest(batch / "accepted.json"),
                returned=decision["reasoning_responses"],
                **row,
            )
            print(
                "pilot",
                n,
                row["identity"]["run"],
                row["score"],
                row["k3"]["supervision_tokens"],
                flush=True,
            )
            break
    need(checks.keys() == sample.PILOTS.keys())
    need(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    freeze(root / "checks/pilots.json", checks)


def scale(root, cap):
    need(cap in (0, 16, 32, 64, 96, 128))
    pilots = read(root / "checks/pilots.json")
    need(pilots.keys() == sample.PILOTS.keys())
    for rec in pilots.values():
        batch = root / rec["shard"]
        need(
            rec["accepted"] == digest(batch / "accepted.json")
            and campaign.accepted(batch) == read(batch / "accepted.json")
        )
    previous = read(root / "scale.json") if (root / "scale.json").exists() else 0
    need(
        cap <= previous
        or (previous, cap) in [(0, 16), (16, 32), (32, 64), (64, 96), (96, 128)]
    )
    write(root / "scale.json", encoded(cap), replace=True)


def start(root, phase):
    if phase == "preflight":
        inspect(root)
        return
    cfg = read(root / "checks/config.json")
    proof = read(root / "checks/draw.json")
    rows = read_index(root, cfg["index_sha256"], proof["order"])
    index = {ledger.Sample(r["dataset"], r["id"], 1): r for r in rows}
    need(proof["index_sha256"] == cfg["index_sha256"] and proof["passes"] == 2)
    if phase == "init":
        from series import index_path

        call(
            "init",
            root,
            "--index",
            index_path(root),
            "--config",
            root / "checks/config.json",
        )
        need(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
        print("images", len(campaign.job_list(root)), flush=True)
        return
    need(campaign.experiment(root)["config"] == cfg)
    if phase == "build":
        # campaign.control enforces the configured scope and owns the UUID check.
        inspect(root)
        call("build", root, "--harness", HARNESS, "--upstream", UPSTREAM)
        rid = read(root / "build.json")["run"]
        status = abra.cli("status", rid, "--json")
        need(status["status"] == "COMPLETED")
        details = status["result"][0]["stats"]["model"]
        freeze(
            root / "default/usage.json",
            dict(
                run=rid,
                started=status.get("createdAt"),
                status=status["status"],
                model={k: v for k, v in details.items() if type(v) in (int, float)},
            ),
        )
        print(read(root / "build.json")["image"].split("@")[-1], flush=True)
        return
    need(campaign.source_version() == read(root / "runtime.json")["source_commit"])
    if phase == "images":
        images(root)
    elif phase == "pilots":
        pilots(root, index)
    elif phase == "run":
        import operate

        scale(root, read(root / "scale.json") if (root / "scale.json").exists() else 16)
        sys.exit(operate.main(root))
    elif phase == "scale":
        scale(root, int(sys.argv[3]))
    else:
        raise ValueError("unknown operation")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root = root_for(int(sys.argv[1]))
        phase = sys.argv[2]
        need(root.parent == HERE)
        lock = {"scale": "resize", "images": "transfers"}.get(phase, "operator")
        with ledger.locked(root / lock):
            start(root, phase)
    except Exception as exc:
        fail(exc)
