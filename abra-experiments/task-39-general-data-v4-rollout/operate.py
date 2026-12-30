"""Prepare frozen Carbon batches from explicit training indexes."""

import json, os, sys, subprocess, time, traceback, urllib.parse
from pathlib import Path
from sources import HERE, ROOT, OUT, POOL, read, sha, save
from backends import abra, platform
from backends.fc import api
from core import campaign, allocation, build, ledger, controller, prepare, grade, assets
from core.files import encoded, freeze, write
from core.dispatch import TERMINAL
from training.occ import MODEL
from benchmarks import adapter
from isolate import check_training, file_key

require = abra.require
LITE = ROOT.parent / "AbraLite"
LITE_COMMIT = "c3532280db9ecc7c5e259faed59a33feb907f58c"
PIN = HERE.parent / "task-36-abralite-general" / LITE_COMMIT[:10] / "build.json"
CFG = HERE.parent / "task-29-general-rollout/t29-b02/checks/config.json"


def verified_pin(root):
    """New collections use Task-36 evidence. Frozen collections keep their own receipt."""
    collection = root / "collection.json"
    frozen = read(collection) if collection.is_file() else None
    if frozen and frozen["commit"] != LITE_COMMIT:
        pin = root / "build.json"
        commit, digest = frozen["commit"], frozen["reuse_build_sha256"]
    else:
        pin = PIN
        commit = LITE_COMMIT
        evidence = read(pin.with_name("evidence.json"))
        digest = evidence["build_sha256"]
        require(read(pin) == evidence["build"])
    require(sha(pin) == digest)
    build.verified(pin.parent, commit, "abralite")
    return pin, commit, digest


def configuration(root, names):
    pin, commit, digest = verified_pin(root)
    old = read(CFG)
    teacher = old["teachers"]["gemini"]["provider"]
    require(
        teacher
        == dict(
            service="gemini-4-carbon-infron",
            quota="gemini-4-carbon-infron",
            model="google/gemini-4-carbon",
            thinking_level="high",
        )
    )
    require(old["judge"]["model"] == MODEL)
    teacher.update(
        single_turn_context_window=400000,
        single_turn_max_tokens=262144,
    )
    # Only replay an override frozen by this collection, never set one for a new run.
    collection = root / "collection.json"
    if collection.is_file():
        pinned = read(collection)["teachers"]["gemini"]["provider"]
        if "memory" in pinned.get("lite_settings", {}):
            teacher["lite_settings"] = dict(memory=pinned["lite_settings"]["memory"])
    idx = POOL / (root.name + ".index")
    index = read(idx)
    assets.check_index(index)
    order = list(dict.fromkeys(row["item"] for row in index["rows"]))
    require(order and (not names or list(names) == order))
    cfg = dict(
        name=root.name,
        purpose="collection",
        commit=commit,
        harness="abralite",
        index_sha256=sha(idx),
        order=order,
        training=order,
        control="gemini",
        teachers=dict(
            gemini=dict(
                provider=teacher,
                batches=[dict(name=root.name + "-carbon", require_thinking=True)],
            )
        ),
        judge=dict(old["judge"], shared_workers=old["limits"]["judge_workers"]),
        limits=old["limits"],
        scoring=dict(require_complete=True),
        solve_timeout_sec=10800,
        pass_policy="post_rollout",
        training_tokenizer=MODEL,
        resources=dict(cpuMillis=4000, memoryMiB=12288, ephemeralStorageGiB=50),
        reuse_build_sha256=digest,
    )
    if order == ["openresearcher"]:
        # DinD retains both downloaded layers and their unpacked contents on the ACS disk.
        proof = read(HERE / "search-image.json")
        cfg["resources"]["ephemeralStorageGiB"] = proof["disk_gib"]
    freeze(collection, cfg)
    write(root / "build.json", pin.read_bytes())
    require(sha(root / "build.json") == digest)
    return idx, cfg


def prepare_campaign(root, names):
    require(prepare.PRIVATE == ROOT / ".data/processed/general-rollout")
    with ledger.locked(root):
        idx, cfg = configuration(root, names)
        result = campaign.initialize(root, idx, root / "collection.json", check_training=check_training)
        require(result["images"] == 0 and result["rows"] > 0)
        b = read(root / "build.json")
        profile = abra.cli("profile", "--run", b["run"], "--json")
        require(profile["image"] == b["image"])
        acr = api.ACR()
        conf = api.registry(acr, "spx-sandbox/abralite", b["image"].split("@")[1])
        require(
            conf["config"]["Labels"]["org.opencontainers.image.revision"] == b["commit"]
        )
        for ds in dict.fromkeys(row["dataset"] for row in read(idx)["rows"]):
            _, lock, kind = adapter(ds)
            if kind == "dind":
                img = lock["image"]
                require(
                    acr.tag(acr.repository(img["repo"]), img["tag"])["digest"]
                    == img["digest"]
                )
        campaign.control(root, LITE, "origin/wndai/general")
        print("frozen", result, flush=True)
    batch = root / (root.name + "-carbon")
    with ledger.locked(batch):
        m = campaign.prepare_batch(batch)
        c = read(batch / "config.json")
        schedule = read(batch / "schedule.json")
        clear = abra.preflight(c)
        require(
            c["lite_defaults"]
            == dict(contextWindow=360000, maxTokens=65536, reserveTokens=32768)
        )
        teacher = cfg["teachers"]["gemini"]["provider"]
        memory = teacher.get("lite_settings", {}).get("memory")
        checks = {}
        expected = {(r["dataset"], r["id"]): tuple(r["input_key"]) for r in read(idx)["rows"]}
        for sample, meta in ledger.manifest(batch, prepare.BASE).items():
            ds = sample.dataset
            require(file_key(meta["files"]) == expected[ds, sample.case])
            folder = (
                prepare.PRIVATE
                / "experiments"
                / batch.name
                / ds
                / sample.case
                / "inputs"
            )
            spec = read(folder / "task_spec.json")
            backend = meta["backend"]
            tools = backend == "dind"
            require(
                (
                    spec["timeout_sec"] == 10800
                    and not spec.get("enable_subagent")
                    and spec["tools"] == []
                    and len(meta["files"]) <= 10
                    and "reference.json" not in meta["files"]
                )
            )
            if tools:
                g = spec["guest"]
                require(
                    not spec["allow_internet"]
                    and g["custom_tools"]
                    and not g["exports"]
                )
                require(
                    set(meta["files"])
                    == set(g["mounts"])
                    | {
                        "instruction.md",
                        "system_prompt.md",
                        "task_spec.json",
                        "tools.json",
                    }
                )
                for k, v in g["mounts"].items():
                    require(
                        v["mode"] == "400"
                        and meta["files"][k] == v["sha256"]
                        and k == v["name"]
                    )
            else:
                require(not spec.get("guest"))
            data = json.loads(
                abra.payload(
                    c, schedule, clear, ds, backend, {"audit": (folder, meta["files"])}
                )
            )
            require(
                data["repo"] == "abralite"
                and data["commit"] == cfg["commit"]
                and data["config"]["agentConfig"] == clear
                and data["samplesPerCase"] == 1
                and (not tools or data["config"]["resources"] == cfg["resources"])
                and data["episodeTimeoutS"] == 12000
                and data["deadlineS"] >= 15600
                and (
                    "ABRA_MEMORY_ENABLED" not in data["env"]
                    if memory is None
                    else data["env"].get("ABRA_MEMORY_ENABLED") == str(int(memory))
                )
            )
            model = abra.entry(c, schedule, ds, tools=tools)
            require(
                model["id"] == "google/gemini-4-carbon"
                and list(model["thinkingLevelMap"]) == ["high"]
            )
            require(
                model.get("contextWindow", 360000) == (360000 if tools else 400000)
                and model.get("maxTokens", 65536) == (65536 if tools else 262144)
            )
            checks[ds] = checks.get(ds, 0) + 1
        require(sum(checks.values()) == m["rows"] == result["rows"])
        freeze(
            root / "offline.json",
            dict(
                **m,
                checked=checks,
                build_sha256=cfg["reuse_build_sha256"],
                tokenizer=c["training_tokenizer"],
                profile=c["revision"],
                source=c["source_commit"],
                image=c["image"],
            ),
        )
        print("verified", checks, flush=True)


def active(owned):
    # Scan all additions since the latest full account scan and refresh outstanding UUIDs.
    snapshots = sorted(OUT.glob("account-*.json"))
    if not snapshots:
        from capacity import census
        census()
        snapshots = sorted(OUT.glob("account-*.json"))
    snapshot = read(snapshots[-1])
    head = snapshot["head"]
    page = "runs"
    pages = set()
    live = {r["run"] for r in snapshot["runs"]}
    while True:
        require(page not in pages)
        pages.add(page)
        data = platform.get(page)
        for row in data["runs"]:
            if row["runId"] == head:
                break
            # A rolling list may overlap at page boundaries. Refresh each live UUID once.
            if row["status"] not in TERMINAL:
                live.add(row["runId"])
        else:
            page = "runs?" + urllib.parse.urlencode({"cursor": data["cursor"]})
            continue
        break
    from concurrent.futures import ThreadPoolExecutor
    from collections import Counter

    def check(rid):
        state = platform.get(platform.run_path(rid))
        require(state["runId"] == rid)
        if (
            state["status"] in TERMINAL
            and (state.get("cleanup") or {}).get("state") == "completed"
        ):
            return Counter()
        cases = state.get("result") or (state.get("progress") or {}).get("cases") or []
        if not cases:
            return Counter(unknown=1)
        return Counter(
            c.get("state", "unknown")
            for c in cases
            if not (
                c.get("stats")
                and c.get("state")
                in ("completed", "failed", "canceled", "cancelled", "timed_out")
            )
        )

    with ThreadPoolExecutor(6) as pool:
        return sum(pool.map(check, live - owned), Counter())


if __name__ == "__main__":
    action, name, *names = sys.argv[1:]
    root = HERE / campaign.name_ok(name)
    try:
        if action == "prepare":
            prepare_campaign(root, names)
        elif action == "run":
            from share import start
            start(root)
        else:
            raise ValueError
    except Exception as exc:
        print(
            type(exc).__name__,
            getattr(exc, "code", None),
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-9:]
            ],
        )
        sys.exit(1)
