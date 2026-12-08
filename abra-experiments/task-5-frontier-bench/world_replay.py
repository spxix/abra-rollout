"""Rebuild a missing simulator export from first-attempt evidence only."""

import json
import re
import sys
from pathlib import Path


def extract_calls():
    import json, sys
    from pathlib import Path

    path = Path(json.load(sys.stdin))
    logs = []
    for log in (path / "state").glob("*.jsonl"):
        if log.name in ("events.jsonl", "runner.jsonl"):
            continue
        with log.open() as f:
            head = json.loads(next(f, "{}"))
            if head.get("type") == "session" and not head.get("parentSession"):
                logs.append([json.loads(line).get("message") or {} for line in f])
    (messages,) = logs
    calls = []
    for m in messages:
        if m.get("role") == "assistant":
            for part in m.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "toolCall":
                    calls.append(dict(id=part["id"], name=part["name"], args=part["arguments"]))
        elif m.get("role") == "toolResult":
            call = next(c for c in calls if c["id"] == m["toolCallId"])
            assert call["name"] == m["toolName"] and "result" not in call
            call.update(error=m.get("isError"), result=m["content"])
    print(json.dumps(calls))


def replay(initial, calls):
    from automationbench.schema.world import WorldState
    from automationbench.tools.api import API_TOOLS

    world = WorldState.model_validate(initial["initial_state"])
    world.meta.allowed_services = initial["allowed_services"]
    tools = {t.__name__: t for t in API_TOOLS}
    pending = set()
    checked = invalid = unchanged = generated = 0
    assert calls and len({c["id"] for c in calls}) == len(calls)
    for c in calls:
        op = c["name"]
        args = {k: v for k, v in c["args"].items() if v != {}}
        (part,) = c["result"]
        assert part["type"] == "text"
        expected = part["text"]
        if c["error"] and expected.lower().startswith("validation failed for tool"):
            assert op == "api_fetch" and any(isinstance(args.get(k), dict) for k in ("params", "body"))
            invalid += 1
            continue
        before = world.model_dump_json()
        if op == "api_search":
            args.setdefault("top_k", 5)
        if op == "api_fetch":
            world = WorldState.model_validate_json(before)
            args.update(world=world)
        try:
            actual = str(tools[op](**args))
        except TypeError:
            assert (
                op == "api_fetch" and c["error"] and expected == "" and world.model_dump_json() == before
            )
            unchanged += 1
            continue
        assert not c["error"]
        if actual != expected:
            assert op == "api_fetch" and "gmail.googleapis.com/" in args["url"]
            a, e = json.loads(actual), json.loads(expected)
            if args["method"] == "POST":
                # The simulator generates a fresh 16-hex ID. Bind only a newly
                # appended message and require an archived full readback below.
                old, new = a["id"], e["id"]
                assert all(re.fullmatch("[a-f0-9]{16}", v) and v not in before for v in (old, new))
                assert world.gmail.messages[-1].id == old and new not in world.model_dump_json()
                world = WorldState.model_validate_json(world.model_dump_json().replace(old, new))
                actual = actual.replace(old, new)
                pending.add(new)
                generated += 1
            else:
                assert args["method"] == "GET" and a["id"] == e["id"] and e["id"] in pending
                (msg,) = [m for m in world.gmail.messages if m.id == e["id"]]
                for k in ("date", "internal_date"):
                    assert getattr(msg, k) == a[k] and type(e[k]) is int
                    setattr(msg, k, e[k])
                    a[k] = e[k]
                assert a == e
                # Re-execute the read against the restored timestamps.
                actual = str(tools[op](**args))
                pending.remove(e["id"])
        assert actual == expected
        checked += 1
    assert not pending and checked + invalid + unchanged == len(calls)
    return world.model_dump_json(), dict(
        calls=len(calls),
        matched=checked,
        validation_rejections=invalid,
        errors_without_mutation=unchanged,
        generated_ids_with_readback=generated,
    )


def reconstruct(batch, row, trace):
    import inspect, shlex
    from probe import encoded, read, save, sha
    from fc_replay import restricted
    from g1_sources import store_private
    from runtime import ssh
    from shared import auto_command

    cid = row["id"]
    root = restricted(batch) / cid
    code = inspect.getsource(extract_calls) + "\nextract_calls()"
    calls = json.loads(ssh("python3 -c " + shlex.quote(code), encoded(trace["path"]), timeout=480))
    from collections import Counter

    assert Counter(c["name"] for c in calls) == trace["tools"] and len(calls) == trace["tool_results"]
    path = root / "reconstruction/calls.json"
    store_private(path, encoded(calls))
    initial = root / "inputs/initial_state.json"
    proof_path = batch / "reconstruction" / (cid + ".json")
    identity = dict(
        session_id=row["sessionId"],
        task_id=row["taskId"],
        calls_sha256=sha(path.read_bytes()),
        initial_sha256=sha(initial.read_bytes()),
    )
    if proof_path.exists():
        proof = read(proof_path)
        assert all(proof[k] == v for k, v in identity.items())
        data = (root / "reconstruction/excluded-world.json").read_bytes()
        assert sha(data) == proof["state_sha256"]
        return proof
    from shared import G3, task

    script = str(Path(__file__).resolve())
    outputs = []
    for n in (1, 2):
        dest = path.parent / f"replay-{n}.json"
        if not dest.exists():
            obj = json.loads(auto_command(script, [str(initial), str(path)]))
            store_private(dest, encoded(obj))
        outputs.append(read(dest))
    assert outputs[0]["proof"] == outputs[1]["proof"]
    differences = volatile_differences(*(json.loads(o["state"]) for o in outputs))
    task(G3 / "automation", cid)
    gold = restricted(G3 / "automation") / "tasks" / (cid + ".json")
    verdicts = [
        json.loads(auto_command(script, ["verify", str(gold), str(path.parent / f"replay-{n}.json")]))
        for n in (1, 2)
    ]
    assert verdicts[0] == verdicts[1]
    data = outputs[0]["state"].encode()
    proof = dict(
        **identity,
        **outputs[0]["proof"],
        state_sha256=sha(data),
        independent_replays=2,
        state_hashes=[sha(o["state"].encode()) for o in outputs],
        volatile_differences=differences,
        assertions_checked=len(verdicts[0]["assertions"]),
        assertion_vector_sha256=sha(encoded(verdicts[0])),
        partial=verdicts[0]["partial"],
        source="verified_tool_reconstruction",
        original_export_available=False,
    )
    store_private(root / "reconstruction/excluded-world.json", data)
    save(proof_path, proof, True)
    return proof


def volatile_differences(a, b):
    from collections import Counter

    counts = Counter()

    def compare(x, y, path):
        if x == y:
            return
        if isinstance(x, dict) and isinstance(y, dict):
            assert x.keys() == y.keys()
            for k in x:
                compare(x[k], y[k], path + "/" + k)
        elif isinstance(x, list) and isinstance(y, list):
            for l, r in zip(x, y, strict=True):
                compare(l, r, path + "/*")
        else:
            assert isinstance(x, str) and isinstance(y, str)
            assert re.fullmatch(
                r"/meta/current_time|/google_sheets/rows/\*/id|/monday/actions/[a-z_]+/\*/(created_at|id)",
                path,
            )
            counts[path] += 1

    compare(a, b, "")
    return dict(counts)


def verify(gold, output):
    from automationbench.schema.world import WorldState
    from automationbench.rubric import partial_credit

    world = WorldState.model_validate_json(output["state"])
    assert world.meta.allowed_services == gold["initial"]["allowed_services"]
    state = dict(
        info=dict(assertions=gold["checks"]), initial_state=gold["initial"]["initial_state"], world=world
    )
    partial = partial_credit(state)
    return dict(
        partial=partial, assertions=[[a["passed"], a["excluded"]] for a in state["_assertion_results"]]
    )


if __name__ == "__main__":

    def offline(event, args):
        if event.startswith("socket."):
            raise RuntimeError("Offline only")

    sys.addaudithook(offline)
    if sys.argv[1] == "verify":
        print(json.dumps(verify(*(json.loads(Path(p).read_bytes()) for p in sys.argv[2:]))))
        sys.exit(0)
    state, proof = replay(*(json.loads(Path(p).read_bytes()) for p in sys.argv[1:]))
    print(json.dumps(dict(state=state, proof=proof)))
