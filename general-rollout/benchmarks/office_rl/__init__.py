"""OfficeRL native editing with private rules replayed in a fresh LibreOffice guest."""

import base64, json
from pathlib import Path
from core.files import encoded, sha, read
from .._closed import selected_pool, digest
from ..openthoughts import material as shell_material

backend = "dind"
allow_internet = False
tools = ["shell"]
verification = True
dependencies = (
    "_closed.py",
    "openthoughts/__init__.py",
    "openthoughts/bridge.py",
    "office_rl/runner.py",
)
ROOT = Path(__file__).resolve().parents[3] / ".data/raw/task-28-next-data-integration"
LOCK = Path(__file__).with_name("source.json")


def source(lock, wanted):
    import pyarrow.parquet as pq

    remaining = {
        r["row"]: r for r in map(json.loads, selected_pool("office_rl", lock, wanted))
    }
    path = ROOT / "hf/baidu-frontier-research/OfficeRL-500/officerl_500.parquet"
    if digest(path) != lock["data_sha256"]:
        raise ValueError("office data drift")
    pos = 0
    for batch in pq.ParquetFile(path).iter_batches(
        columns=["extra_info"], batch_size=8
    ):
        for i in range(batch.num_rows):
            row = remaining.pop(pos, None)
            pos += 1
            if row is None:
                continue
            m = batch.column(0)[i].as_py()["tools_kwargs"]["task"]["metadata"]
            files = {x["name"]: x["content_b64"] for x in m["seed_files"]}
            if (
                {k: sha(base64.b64decode(v, validate=True)) for k, v in files.items()}
                != row["seeds"]
                or row["target"] != m["target_name"]
                or row["reference"]["definition"] != m["officerl_rules_task_json"]
            ):
                raise ValueError("office seed drift")
            yield row, files
        if not remaining:
            break
    if remaining:
        raise ValueError("office seed missing")


def prepare(src, lock, wanted=None):
    for row, seeds in source(lock, wanted):
        files, spec, _ = shell_material(dict(row, seeds=seeds))
        target = row["target"]
        ref = dict(
            app=row["stratum"],
            seed=seeds[target],
            rules=json.loads(row["reference"]["definition"])["rules"][row["stratum"]],
        )
        prompt = (
            row["prompt"]
            + "\n\nThe original document is in /workspace. Use shell with Python 3 (zipfile and XML) or headless LibreOffice. Edit the native document, preserve unrelated content and save your result as /output/"
            + target
            + "."
        )
        files["instruction.md"] = prompt.encode()
        bridge = files["bridge.py"].replace(
            b'OUT / "command_capture.txt"', b"OUT / " + json.dumps(target).encode()
        )
        bridge = bridge.replace(b"1048576", b"25165824").replace(
            b"> 65536", b"> 25165824"
        )
        files["bridge.py"] = bridge
        spec["guest"]["mounts"]["bridge.py"]["sha256"] = sha(bridge)
        spec["guest"]["exports"]["capture.json"]["max_bytes"] = 33554432
        spec["cwd"] = "/tmp"
        yield row["id"], (files, spec, encoded(ref))


def verification_env(src, cid, ref):
    from backends.fc import api

    image = read(LOCK)["image"]
    return dict(
        execution_env="dind",
        verify_user="root",
        allow_internet=False,
        cwd="/tmp",
        artifact_mode="final_message",
        image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
        limits=dict(cpu=2, memory_mib=4096),
    )


def verify_input(src, cid, ref, a, files):
    lock = read(LOCK)
    data = {"runner.py": LOCK.with_name("runner.py").read_bytes()}
    for leaf in ("rules.zip", "lxml.zip", "pillow.zip"):
        data[leaf] = (ROOT / "office_rl/renderer" / leaf).read_bytes()
    if {k: sha(v) for k, v in data.items()} != lock["verifier_files"]:
        raise ValueError("office verifier drift")
    data["data.json"] = encoded(
        [dict(ref, student=json.loads(files["capture.json"])["data"])]
    )
    return (
        data,
        dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        600,
    )


def verified(raw, files, issues):
    from core.errors import InconclusiveVerifier

    result = json.loads(raw["result.json"])
    if issues or not isinstance(result, list) or len(result) != 1:
        raise InconclusiveVerifier("invalid_test_results")
    item = result[0]
    if (
        item.get("faults")
        or item["score"] != int(item["label"] == "pass")
        or item["label"] not in ("pass", "missing", "invalid_package", "rules")
    ):
        raise InconclusiveVerifier("inconsistent_publisher_verdict")
    return item
