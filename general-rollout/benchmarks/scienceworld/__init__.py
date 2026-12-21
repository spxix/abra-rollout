"""ScienceWorld train. Score the ordered, guest-owned step record."""

import json
from pathlib import Path
from core.files import encoded, sha
from .._closed import selected_pool

backend = "dind"
allow_internet = False
tools = ["act"]
dependencies = ("_closed.py", "scienceworld/bridge.py")
metrics = {"score": [0, 1], "terminal_score": list(range(-100, 101))}
RUNTIME = (
    Path(__file__).resolve().parents[3]
    / ".data/raw/task-28-next-data-integration/scienceworld"
)


def packages(bindings):
    blobs = {}
    for name, record in bindings.items():
        path = RUNTIME / record["file"]
        if path.name != record["file"] or path.resolve() != path:
            raise ValueError("invalid runtime path")
        blobs[name] = path.read_bytes()
        if sha(blobs[name]) != record["sha256"]:
            raise ValueError("runtime digest")
    return blobs


def material(row, blobs):
    desc = dict(
        name="act",
        description="Perform 1 to 8 ScienceWorld actions in sequence. Stops at terminal state. Inspect observations and progress before continuing.",
        parameters=dict(
            type="object",
            properties=dict(
                actions=dict(
                    type="array", items=dict(type="string"), minItems=1, maxItems=8
                )
            ),
            required=["actions"],
            additionalProperties=False,
        ),
    )
    mounts = {
        **blobs,
        "bridge.py": Path(__file__).with_name("bridge.py").read_bytes(),
        "case.json": encoded(row["case"]),
    }
    prompt = (
        row["prompt"]
        + "\n\nUse act to perform the experiment. You have at most 100 commands. Examples of commands include look around, inventory, examine OBJECT, go to ROOM and wait. Continue until the simulator reports finished. Only a terminal score of 100 counts. Report the observed outcome."
    )
    files = {
        **mounts,
        "instruction.md": prompt.encode(),
        "tools.json": encoded([desc]),
        "system_prompt.md": b"",
    }
    invoke = "python3 /tmp/abra-guest/bridge.py"
    guest = dict(
        mounts={n: dict(name=n, mode="400", sha256=sha(b)) for n, b in mounts.items()},
        custom_tools=dict(
            file="tools.json",
            sha256=sha(files["tools.json"]),
            init=invoke + " init",
            invoke=invoke,
        ),
        exports={
            "actions.json": dict(name="actions.json", required=True, max_bytes=33554432)
        },
    )
    spec = dict(
        artifact_mode="final_message",
        tools=[],
        timeout_sec=10800,
        guest=guest,
        system_prompt_sha256=sha(b""),
    )
    return files, spec, encoded(row["reference"])


def prepare(src, lock, wanted=None):
    blobs = packages(lock["packages"])
    for line in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(line)
        if wanted is None or row["id"] in wanted:
            yield row["id"], material(row, blobs)


def grade(ref, a, files, *, src, lock):
    e = json.loads(files["actions.json"])
    if e["initial"] != ref["initial"] or [x["name"] for x in a["calls"]] != [
        "act"
    ] * len(e["history"]):
        raise ValueError("simulation identity or action mismatch")
    score, steps, done = ref["start"], 0, False
    for batch in e["history"]:
        if len(batch) > 8:
            raise ValueError("action count")
        for event in batch:
            if "error" in event:
                continue
            if (
                done
                or steps >= 100
                or not event["action"]
                or not isinstance(event["observation"], str)
                or score + event["reward"] != event["score"]
            ):
                raise ValueError("inconsistent transition")
            steps += 1
            score, done = event["score"], event["done"]
    if (
        (steps, score, done) != (e["steps"], e["score"], e["done"])
        or type(done) != bool
        or type(score) != int
        or not -100 <= score <= 100
    ):
        raise ValueError("inconsistent final state")
    ok = bool(steps and done and score == 100)
    return dict(
        score=int(ok),
        terminal_score=score,
        label="pass" if ok else "goal_incomplete",
        steps=steps,
    )
