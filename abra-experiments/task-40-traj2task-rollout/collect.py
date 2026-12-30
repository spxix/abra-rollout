"""Reproduce the Task-40 training pool, then prepare a pinned Carbon collection."""

import collections
import hashlib
import json
import os
import subprocess
import sys
import traceback
import zipfile
from pathlib import Path

from backends import abra, analysis_host
from backends.abra import require
from core import assets, campaign, grade, ledger, prepare
from core.files import encoded, freeze, read, sha, write
from core.pool import ENTRY, records

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / ".data"
NAME = "traj2task"
EXP = HERE / "t40-traj2task"
BATCH = EXP / "t40-traj2task-carbon"
POOL = DATA / "pools" / NAME
RAW = DATA / "raw/general-rollout" / NAME
ZIP = RAW / "unified-202612-final/tasks.zip"
CAT = ROOT.parent / "openrouter/runs/unified-202612/catalog/final_task_corpus.jsonl"
BUILD = HERE.parent / "task-36-abralite-general/eb3fd812e5/build.json"
LITE = ROOT.parent / "AbraLite"
MODEL = "deepseek-v4.1-flash-1214"
SOURCE = dict(
    source="c3de31eb51633fe0b093e10b03b4e498d85352cdcf88c9ff1c609847e40b86fb",
    archive="0c6a10af6c054f070ae9486c45d04af9214725fbeea13f2f8cf5fbcfce871218",
    corpus="2f52f2a28b31b67212f4fdf3d4d50f31f43ac1a14d58829f192c4970925e4306",
)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def material():
    require(digest(RAW / "source.json") == SOURCE["source"])
    require(digest(ZIP) == SOURCE["archive"] and digest(CAT) == SOURCE["corpus"])
    cases = read(RAW / "source.json")["cases"]
    rows = [json.loads(line) for line in CAT.read_bytes().splitlines()]
    require([x["corpus_index"] for x in rows] == list(range(1, 1179)))
    require(len(cases) == 1178 and set(cases) == {x["task_slug"] for x in rows})
    require(len({x["source_session_id"] for x in rows}) == 1178)
    return cases, rows


def pool():
    import numpy as np

    sys.path.insert(0, str(HERE.parent / "task-39-general-data-v4-rollout"))
    import isolate

    require(prepare.BASE.parent == ROOT)
    gate = isolate.Gate()
    cases, meta = material()
    db = DATA / "processed/records/traj2task.bin"
    audit = HERE / "pool.json"
    for folder in (
        DATA,
        DATA / "processed",
        db.parent,
        DATA / "pools",
        RAW,
        ZIP.parent,
    ):
        require(folder.resolve() == folder and folder.stat().st_mode & 0o777 == 0o700)
    for path in (db, POOL / "index.json", ZIP, RAW / "source.json"):
        subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=ROOT, check=True)
        if path.exists():
            require(path.resolve() == path and path.stat().st_mode & 0o777 == 0o600)
    buf, idx, rows = bytearray(), bytearray(), []
    prompts = set()
    with zipfile.ZipFile(ZIP) as z:
        for r in meta:
            cid = r["task_slug"]
            case = cases[cid]
            require(
                case["workdir_ready"] and case["archive_sha256"] == SOURCE["archive"]
            )
            require(all(case[k] == r[k] for k in ("primary_stack", "sub_tier")))
            loc = case["folder"]
            prompt = z.read(loc + "instruction.md").decode()
            ph = sha(prompt.encode())
            require(ph not in prompts)
            prompts.add(ph)
            # Compare identities and evaluation windows without exposing task text.
            keys = isolate.keys(prompt)
            require(not any(k.hex() in gate.seen for k in keys))
            h = np.frombuffer(b"".join(keys), dtype="V16")
            pos = np.searchsorted(gate.history, h)
            valid = pos < len(gate.history)
            require(not (gate.history[pos[valid]] == h[valid]).any())
            require(not any(gate.match([(prompt, [])])[0]))
            record = dict(
                id=cid,
                prompt=prompt,
                initial=sha(z.read(loc + "tests/base.tar")),
                binding=sha(encoded(case)),
                archive=SOURCE["archive"],
            )
            line = (
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            ).encode()
            rows.append(
                dict(dataset=NAME, item=NAME, id=cid, material_sha256=sha(line))
            )
            idx.extend(
                ENTRY.pack(
                    len(buf),
                    len(line),
                    bytes.fromhex(sha(line)),
                    hashlib.sha256(cid.encode()).digest(),
                )
            )
            buf.extend(line)
    write(db, buf)
    write(POOL / (sha(buf) + ".idx"), idx)
    freeze(
        audit,
        dict(
            version="unified-202612-final",
            inputs=SOURCE,
            unique=len(prompts),
            history=digest(isolate.HERE / "history.json"),
            history_hits=0,
            evaluation_hits=0,
            cases_sha256=sha(encoded([r["id"] for r in rows])),
            pool_sha256=sha(buf),
            index_sha256=sha(idx),
        ),
    )
    proof = digest(audit)
    entry = dict(
        sha256=sha(buf),
        index_sha256=sha(idx),
        count=len(rows),
        bytes=len(buf),
        source_sha256=digest(prepare.BASE / "benchmarks/traj2task/source.json"),
        audit_sha256=proof,
    )
    require(
        [sha(raw) for raw in records(NAME, entry)]
        == [r["material_sha256"] for r in rows]
    )
    cat = read(assets.CATALOG)
    require(
        cat["pools"].setdefault(NAME, entry) == entry
        and cat["sources"].setdefault(NAME, proof) == proof
    )
    sources = dict(
        active=cat["audit_sha256"], blacklist=cat["blacklist_sha256"], traj2task=proof
    )
    require(
        sources["blacklist"]
        == read(isolate.HERE / "history.json")["evaluation"]["blacklist"]
    )
    freeze(POOL / "index.json", dict(sources=sources, rows=rows))
    write(assets.CATALOG, encoded(cat), replace=True)
    require(len(assets.check_index(read(POOL / "index.json"))[NAME]) == 1178)
    print("pool", len(rows), digest(POOL / "index.json"))


def configuration():
    require(
        digest(BUILD)
        == "0a150c99738d8ce82023a18badcdf8653ddd13ecde57a70b2e4bcd5e6390299a"
    )
    # Task-40 shares the Carbon service settings with the general training recipe.
    base = read(HERE.parent / "task-29-general-rollout/t29-b02/checks/config.json")
    teacher = base["teachers"]["gemini"]["provider"].copy()
    cfg = dict(
        purpose=base["purpose"],
        commit=read(BUILD)["commit"],
        harness="abralite",
        control=base["control"],
        teachers=dict(gemini=dict(provider=teacher)),
        judge=dict(base["judge"], shared_workers=base["limits"]["judge_workers"]),
        limits=base["limits"],
        scoring=base["scoring"],
        solve_timeout_sec=base["solve_timeout_sec"],
        pass_policy="post_rollout",
        training_tokenizer=MODEL,
        reuse_build_sha256=digest(BUILD),
    )
    require(
        teacher
        == dict(
            service="gemini-4-carbon-infron",
            model="google/gemini-4-carbon",
            quota="gemini-4-carbon-infron",
            thinking_level="high",
        )
    )
    collection = EXP / "collection.json"
    if collection.is_file():
        pinned = read(collection)["teachers"]["gemini"]["provider"]
        if "memory" in pinned.get("lite_settings", {}):
            teacher["lite_settings"] = dict(memory=pinned["lite_settings"]["memory"])
    require(
        cfg["commit"] == read(BUILD)["commit"]
        and cfg["reuse_build_sha256"] == digest(BUILD)
    )
    require(
        cfg["training_tokenizer"] == cfg["judge"]["model"] == MODEL
        and cfg["judge"]["shared_workers"] == 32
    )
    require(
        cfg["judge"]["service"] == "ds_flash_1214_gateway"
        and cfg["scoring"] == dict(require_complete=True)
    )
    require(
        cfg["harness"] == "abralite"
        and cfg["pass_policy"] == "post_rollout"
        and cfg["purpose"] == "collection"
    )
    require(
        cfg["limits"]
        == dict(
            slots=256,
            verification_slots=32,
            judge_workers=32,
            service_slots=0,
            sandbox_slots=288,
        )
    )
    require(cfg["solve_timeout_sec"] == 10800)
    cfg.update(
        name=EXP.name,
        index_sha256=digest(POOL / "index.json"),
        order=[NAME],
        training=[NAME],
    )
    cfg["teachers"]["gemini"]["batches"] = [
        dict(name=BATCH.name, require_thinking=True)
    ]
    cfg["resources"] = dict(cpuMillis=4000, memoryMiB=12288, ephemeralStorageGiB=100)
    freeze(collection, cfg)
    return cfg


def check_images(cases):
    from backends.fc import api

    b = read(BUILD)
    require(abra.cli("profile", "--run", b["run"], "--json")["image"] == b["image"])
    acr = api.ACR()
    cfg = api.registry(acr, "spx-sandbox/abralite", b["image"].split("@")[1])
    require(cfg["config"]["Labels"]["org.opencontainers.image.revision"] == b["commit"])
    repo = "spx-sandbox/traj2task-base"
    rid = acr.repository(repo)
    images = {
        (c["image"]["repo"], c["image"]["tag"], c["image"]["digest"])
        for c in cases.values()
    }
    require(len(images) == 3)
    for name, tag, d in images:
        require(name == repo and acr.tag(rid, tag)["digest"] == d)
    return {tag: d for _, tag, d in sorted(images)}


def prepare_collection():
    require(prepare.PRIVATE == DATA / "processed/general-rollout")
    cases, meta = material()
    with ledger.locked(EXP):
        cfg = configuration()
        require(read(HERE / "pool.json")["inputs"] == SOURCE)
        require(read(assets.CATALOG)["sources"][NAME] == digest(HERE / "pool.json"))
        images = check_images(cases)
        result = campaign.initialize(EXP, POOL / "index.json", EXP / "collection.json")
        require(result == dict(rows=1178, shards={BATCH.name: 1178}, images=0))
        write(EXP / "build.json", BUILD.read_bytes())
        campaign.control(EXP, LITE, "origin/wndai/general")
        print("reserved", result, flush=True)
    with ledger.locked(BATCH):
        m = campaign.prepare_batch(BATCH)
        c = read(BATCH / "config.json")
        schedule = read(BATCH / "schedule.json")
        clear = abra.preflight(c)
        require(
            analysis_host.ssh(
                "test -r " + analysis_host.sessions(c) + " && echo available"
            ).strip()
            == b"available"
        )
        require(c["require_trajectory"] and c["trajectory_storage"] == "agenticfs")
        require(
            c["lite_defaults"]
            == dict(contextWindow=360000, maxTokens=65536, reserveTokens=32768)
        )
        require(
            c.get("direct_dispatch") is not False and "validated_units" not in schedule
        )
        require(
            sha(abra.provider(cfg["judge"])["baseUrl"].encode())
            == cfg["judge"]["endpoint_sha256"]
        )
        require(not any(grade.quota(route).paused() for route in (c, cfg["judge"])))
        teacher = cfg["teachers"]["gemini"]["provider"]
        memory = teacher.get("lite_settings", {}).get("memory")
        modes = collections.Counter()
        rows = ledger.manifest(BATCH, prepare.BASE)
        require([s.case for s in rows] == [x["task_slug"] for x in meta])
        for (s, inputs), r, raw in zip(
            rows.items(),
            meta,
            records(NAME, assets.binding(NAME)["pool_index"]),
            strict=True,
        ):
            loc = (
                prepare.PRIVATE / "experiments" / BATCH.name / NAME / s.case / "inputs"
            )
            spec = read(loc / "task_spec.json")
            case = cases[s.case]
            img = case["image"]
            item = json.loads(raw)
            require(
                s.index == 1
                and item["id"] == s.case == spec["instance_id"]
                and sha(encoded(case)) == item["binding"]
            )
            require(
                spec["prompt_sha256"] == sha(item["prompt"].encode())
                and spec["cwd"] == "/app/repo"
            )
            require(
                spec["execution_env"] == "dind"
                and spec["allow_internet"] is False
                and not spec["task_env"]
            )
            require(
                spec["limits"] == dict(cpu=2, memory_mib=8192)
                and spec["timeout_sec"] == 10800
            )
            require(
                spec["image"]
                == f"acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/{img['repo']}@{img['digest']}"
            )
            require(
                not spec["enable_subagent"]
                and spec["tools"] == ["read", "bash", "edit", "write"]
            )
            pv = spec["post_verify"]
            require(
                pv["timeout_sec"] == 300 and pv["outputs"]["reward.txt"]["required"]
            )
            require(
                set(pv["files"]) == {"tests_bundle.tar"}
                and pv["files"]["tests_bundle.tar"]["path"] == "/tests/tests_bundle.tar"
            )
            expected = {"task_spec.json", "instruction.md", "tests_bundle.tar"}
            if r["s0_file_count"]:
                expected.add("initial.patch")
                require(
                    spec["artifact_mode"] == "git_patch"
                    and spec["patch_source"] == "worktree"
                )
                require(
                    spec["pre_solve"]
                    == dict(
                        file="initial.patch", sha256=inputs["files"]["initial.patch"]
                    )
                )
            else:
                require(
                    spec["artifact_mode"] == "final_message" and "pre_solve" not in spec
                )
            require(set(inputs["files"]) == expected)
            modes[spec["artifact_mode"]] += 1
            payload = json.loads(
                abra.payload(
                    c, schedule, clear, NAME, "dind", {s.case: (loc, inputs["files"])}
                )
            )
            require(
                payload["repo"] == "abralite"
                and payload["commit"] == cfg["commit"]
                and payload["samplesPerCase"] == 1
            )
            require(
                payload["config"]
                == dict(agentConfig=clear, dind=True, resources=cfg["resources"])
            )
            require(
                payload["episodeTimeoutS"] == 12300 and payload["deadlineS"] == 15900
            )
            require(
                "ABRA_MEMORY_ENABLED" not in payload["env"]
                if memory is None
                else payload["env"].get("ABRA_MEMORY_ENABLED") == str(int(memory))
            )
            model = json.loads(payload["env"]["ABRA_MODELS_JSON"])["providers"][
                c["service"]
            ]["models"][0]
            require(
                model["id"] == c["model"]
                and model["thinkingLevelMap"] == {"high": "high"}
            )
        require(modes == dict(git_patch=1149, final_message=29))
        freeze(
            EXP / "offline.json",
            dict(
                **m,
                checked=modes,
                profile=c["revision"],
                source=c["source_commit"],
                images=images,
                build_sha256=digest(BUILD),
                tokenizer=c["training_tokenizer"],
                configuration=digest(EXP / "collection.json"),
            ),
        )
        print("verified", m, dict(modes), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        {"pool": pool, "prepare": prepare_collection}[sys.argv[1]]()
    except Exception as e:
        print(
            type(e).__name__,
            getattr(e, "code", None),
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(e.__traceback__)[-8:]
            ],
        )
        sys.exit(1)
