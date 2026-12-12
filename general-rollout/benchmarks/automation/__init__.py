import os, sys, json, hashlib
from pathlib import Path


def automation_rows(wanted=None):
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
            if wanted is not None and cid not in wanted:
                continue
            system, user = row["prompt"]
            assert system["role"] == "system" and user["role"] == "user"
            info = row["info"]
            if isinstance(info, str):
                info = json.loads(info)
            initial = strip_none_values(info["initial_state"])
            checks = [strip_none_values(x) for x in info["assertions"]]
            allowed = compute_allowed_services(initial, checks, info["zapier_tools"])
            assert checks and WorldState.model_validate(initial)
            yield dict(
                id=cid,
                system=system["content"],
                prompt=user["content"],
                checks=checks,
                initial=dict(initial_state=initial, allowed_services=allowed),
            )


def automation(task, data, length):
    os.environ["AUTOMATIONBENCH_STRICT_ASSERTIONS"] = "1"
    from automationbench.rubric import partial_credit, task_completed_correctly
    from automationbench.schema.world import WorldState

    world = WorldState.model_validate_json(data)
    initial = task["initial"]
    if world.meta.allowed_services != initial["allowed_services"] or not task["checks"]:
        raise ValueError("invalid state or rubric")
    state = dict(
        info=dict(assertions=task["checks"]),
        initial_state=initial["initial_state"],
        world=world,
    )
    # The official strict metric reads the cache populated by partial_credit.
    partial_credit(state)
    passed = task_completed_correctly(state)
    return dict(score=int(passed and not length))


from core.files import encoded, sha


def load(src, lock):
    folder = src / "automation"
    for name, oid in lock["git_blobs"].items():
        data = (folder / name).read_bytes()
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != oid:
            raise ValueError("automation source")
    sys.path.insert(0, str(folder))


def prepare(src, lock, wanted=None):
    load(src, lock)
    base = Path(__file__).parent
    bridge = (base / "bridge.py").read_bytes()
    definitions = (base / "tools.json").read_bytes()
    if wanted is None:
        from collections import Counter

        raw = (
            base.parents[2] / ".private/task-13-omni/data/samples/automation.json"
        ).read_bytes()
        if (
            sha(raw)
            != "4624e16306e326573141f8c30215255fc0b7cc5b8beba9a10d5864406f1f9ec5"
        ):
            raise ValueError("AutomationBench sample digest")
        wanted = set(json.loads(raw))
        domains = Counter(cid.split("-")[0] for cid in wanted)
        if not wanted <= lock["tasks"].keys() or sorted(domains.values()) != [20] * 6:
            raise ValueError("AutomationBench sample membership")
    for row in automation_rows(wanted):
        cid = row["id"]
        ref = json.dumps(row, separators=(",", ":")).encode()
        if sha(ref) != lock["tasks"][cid] or set(row["initial"]) != {
            "allowed_services",
            "initial_state",
        }:
            raise ValueError("automation identity")
        state = encoded(row["initial"])
        if b'"assertions":' in state:
            raise ValueError("hidden rubric")
        system = row["system"].encode()
        yield (
            cid,
            (
                {
                    "instruction.md": row["prompt"].encode(),
                    "system_prompt.md": system,
                    "initial_state.json": state,
                    "bridge.py": bridge,
                    "tools.json": definitions,
                },
                dict(
                    artifact_mode="final_message",
                    timeout_sec=10800,
                    max_steps=50,
                    tools=[],
                    guest=dict(
                        mounts={
                            "initial_state.json": dict(
                                name="initial_state.json", mode="400", sha256=sha(state)
                            ),
                            "bridge.py": dict(
                                name="bridge.py", mode="400", sha256=sha(bridge)
                            ),
                        },
                        custom_tools=dict(
                            file="tools.json",
                            sha256=sha(definitions),
                            init="python3 /tmp/abra-guest/bridge.py init",
                            invoke="python3 /tmp/abra-guest/bridge.py",
                            exception_marker="ABRA_AUTOMATION_TOOL_EXCEPTION",
                        ),
                        exports={
                            "world_state.json": dict(
                                name="world_state.json",
                                required=True,
                                max_bytes=33554432,
                            )
                        },
                    ),
                    system_prompt_sha256=sha(system),
                ),
                ref,
            ),
        )


interpreter = "automation-env/bin/python"

tools = ["api_search", "api_fetch", "base64_encode"]


def grade(ref, archive, files):
    result = automation(ref, files["world_state.json"], False)
    return dict(**result, label="correct" if result["score"] else "incorrect")


dependencies = ("automation/bridge.py",)
allow_internet = False
backend = "dind"
