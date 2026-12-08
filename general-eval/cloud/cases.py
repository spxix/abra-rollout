"""Rebuild publisher tasks without answer archives."""

import csv, hashlib, io, json, os, sys
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def lock(b):
    return json.loads(Path(__file__).with_name(b + ".json").read_bytes())


def require(ok):
    if not ok:
        raise ValueError("source or protocol mismatch")


def freeze(path, data):
    if path.exists():
        require(path.read_bytes() == data)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)


def automation_rows():
    from automationbench.domains import PUBLIC_DOMAINS, get_domain_dataset
    from automationbench.runner import compute_allowed_services, strip_none_values
    from automationbench.schema.world import WorldState

    seen = set()
    for domain in PUBLIC_DOMAINS:
        for row in get_domain_dataset(domain):
            cid = domain + "-" + str(row["example_id"])
            if cid in seen:
                raise ValueError("Duplicate example")
            seen.add(cid)
            system, user = row["prompt"]
            assert system["role"] == "system" and user["role"] == "user"
            info = row["info"]
            if isinstance(info, str):
                info = json.loads(info)
            initial = strip_none_values(info["initial_state"])
            checks = [strip_none_values(x) for x in info["assertions"]]
            allowed = compute_allowed_services(initial, checks, info["zapier_tools"])
            assert checks and WorldState.model_validate(initial)
            if cid == "hr-5059":
                assert "slack" in allowed and "slack" not in compute_allowed_services(
                    initial, [], info["zapier_tools"]
                )
            yield dict(
                id=cid,
                system=system["content"],
                prompt=user["content"],
                checks=checks,
                initial=dict(initial_state=initial, allowed_services=allowed),
            )
    assert len(seen) == 600 and "hr-5059" in seen


def prepare(root, b):
    src = lock(b)
    folder = root / "sources" / b
    if b == "office":
        table = (folder / "table.csv").read_bytes()
        require(
            sha(table) == src["files"]["officeqa_pro.csv"]
            and sha((folder / "reward.py").read_bytes()) == src["grader_sha256"]
        )
        for i, row in enumerate(
            csv.DictReader(io.StringIO(table.decode("utf-8-sig"), newline=None)), 1
        ):
            cid = f"office-{i}"
            prompt = (
                row["question"]
                + "\n\nSearch the read-only Treasury bulletins in /app/corpus/*.txt. Return the answer value alone on one line inside <FINAL_ANSWER>...</FINAL_ANSWER>."
            )
            data = encoded(
                dict(id=cid, uid=row["uid"], prompt=prompt, truth=row["answer"])
            )
            require(sha(data) == src["tasks"][cid])
            freeze(root / "references" / (cid + ".json"), data)
    elif b == "automation":
        for name, oid in src["git_blobs"].items():
            data = (folder / name).read_bytes()
            require(hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == oid)
        sys.path.insert(0, str(folder))
        for row in automation_rows():
            data = json.dumps(row, separators=(",", ":")).encode()
            require(sha(data) == src["tasks"][row["id"]])
            freeze(root / "references" / (row["id"] + ".json"), data)
    for cid in src["order"]:
        require(
            sha((root / "references" / (cid + ".json")).read_bytes())
            == src["tasks"][cid]
        )


def inputs(root, b, cid, tid):
    opts = dict(
        mode="solve",
        execution_env="fc",
        instance_id=cid,
        cwd="/app",
        template_id=tid,
        enable_subagent=False,
    )
    if tid is None:
        opts.pop("template_id")
        opts.update(execution_env="dind", image=image(b, cid), limits=LIMITS)
    tools = ["read", "bash", "edit", "write"]
    if b == "deepswe":
        import tomllib
        from .verify import checked, LOCK

        src = root / "sources/deep"
        cfg = tomllib.loads(checked(src, cid, "task.toml").decode())
        files = {"instruction.md": checked(src, cid, "instruction.md")}
        ref = sha(encoded(LOCK[cid]))
        opts.update(
            artifact_mode="git_patch",
            patch_source="committed",
            max_steps=500,
            timeout_sec=cfg["agent"]["timeout_sec"],
            tools=tools,
        )
    else:
        data = (root / "references" / (cid + ".json")).read_bytes()
        ref = sha(data)
        require(ref == lock(b)["tasks"][cid])
        task = json.loads(data)
        files = {"instruction.md": task["prompt"].encode()}
        opts.update(artifact_mode="final_message", timeout_sec=3600, tools=tools)
        if b == "automation":
            require(set(task["initial"]) == {"initial_state", "allowed_services"})
            files.update(
                {
                    "system_prompt.md": task["system"].encode(),
                    "initial_state.json": encoded(task["initial"]),
                }
            )
            require(b'"assertions":' not in files["initial_state.json"])
            opts.update(
                max_steps=50,
                tools=[],
                tool_profile="automationbench_api",
                system_prompt_sha256=sha(files["system_prompt.md"]),
                initial_state_sha256=sha(files["initial_state.json"]),
            )
    opts["prompt_sha256"] = sha(files["instruction.md"])
    files["task_spec.json"] = encoded(opts)
    for name, data in files.items():
        freeze(root / "inputs" / cid / name, data)
    return dict(
        benchmark=b,
        files={k: sha(v) for k, v in files.items()},
        reference=ref,
        **(dict(template_id=tid) if tid else dict(backend="dind", image=opts["image"])),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        prepare(Path(sys.argv[1]).resolve(), sys.argv[2])
    except Exception as exc:
        import traceback

        sys.exit(
            str(
                [
                    (Path(x.filename).name, x.lineno)
                    for x in traceback.extract_tb(exc.__traceback__)[-4:]
                ]
            )
            + type(exc).__name__
        )

DEFAULTS = dict.fromkeys(("deepswe", "office", "automation"), "dind")
VM = dict(cpuMillis=4000, memoryMiB=12288)
LIMITS = dict(cpu=2, memory_mib=8192)


def backends(out, config, schedule):
    path = out / "backends.json"
    selected = set(schedule["order"]) & DEFAULTS.keys()
    overrides = config.get("backends", {})
    require(isinstance(overrides, dict) and overrides.keys() <= selected)
    previous = json.loads(path.read_bytes()) if path.exists() else {}
    legacy = any(out.glob("runs/*/receipt.json")) and not path.exists()
    result = {
        b: overrides.get(b, previous.get(b, "fc" if legacy else DEFAULTS[b]))
        for b in sorted(selected)
    }
    require(
        all(v in ("fc", "dind") and (not legacy or v == "fc") for v in result.values())
    )
    if selected:
        freeze(path, encoded(result))
    return result


# FC drops a leading ./ in five tracked symlink targets. Docker preserves
# the original Git spelling. Evidence: task-10-dind/cross/deep/*/baseline.
FC_LINK_DIFFS = {
    "sha256:a52ea332702ee2470bf584a9d07be8064466c110f16230242ba6863b62c7154d": "58b282cb82713460be56b78b7c568eddccc99ba3c2d9224ff6cab6a93b6a7ac3",
    "sha256:b063f2d927a8b3d71db24c4ec198a0d05644d3ecbe96289d8b2b2bdbecaa72bd": "a32f2e07ed52c71a7fb505d5e792fddd5b55648213b5ee63e07fcbfd1495418b",
    "sha256:e0b0410d828b816474cfb89a448c448f15cf7d617c3fbddfacd45a1c1b232ef9": "8eac469e00476983aec8b4d06b527c27b09a081cb35e081330186489ceab3fce",
}


def dind_diff(cid):
    row = lock("deep")["cases"][cid]
    if row["image"] in FC_LINK_DIFFS:
        require(row["diff"] == FC_LINK_DIFFS[row["image"]])
        return sha(b"")
    return row["diff"]


def image(b, cid):
    if b == "deepswe":
        repo, digest = "spx-sandbox/deep-swe-v1.1", lock("deep")["cases"][cid]["image"]
    else:
        im = lock(b)["image"]
        repo, digest = im["repo"], im["digest"]
    return (
        "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/" + repo + "@" + digest
    )
