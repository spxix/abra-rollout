"""Verify schema rejections and independently replay only actions executed by NeMo Gym."""

import os, subprocess, json, shlex, inspect
from pathlib import Path
from experiment import G, ROOT, require as need, encoded, ledger, sha, read, freeze
from core import grade, archive
from core.archive import material
from sample import hashobj

WORKPLACE_TRACE = r"""
import json, sys, hashlib, pathlib
source = json.load(sys.stdin)
def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
def require(ok):
    if not ok: raise ValueError("trace mismatch")
sessions = []
for p in (pathlib.Path(source["path"]) / "state").glob("*.jsonl"):
    raw = p.read_bytes()
    if hashlib.sha256(raw).hexdigest() in source["sources"].values():
        sessions.append([json.loads(x) for x in raw.splitlines() if x.strip()])
require(len(source["sources"]) == len(sessions) == 1)
actions, pairs = [], []
for row in sessions[0]:
    msg = row.get("message", {})
    if msg.get("role") == "assistant":
        for call in msg.get("content", []):
            if call.get("type") == "toolCall":
                action = dict(name=call["name"], arguments=call["arguments"])
                actions.append(action)
                pairs.append(dict(id=call["id"], name=call["name"], action_sha256=digest(action)))
    if msg.get("role") != "toolResult": continue
    i = sum("error" in p for p in pairs)
    pair = pairs[i]
    require(msg["toolCallId"] == pair["id"] and msg["toolName"] == pair["name"])
    part, = msg["content"]
    require(part["type"] == "text")
    text = part["text"]
    pair["error"] = msg["isError"]
    if msg["isError"] is True:
        prefix = 'Validation failed for tool "' + pair["name"] + '":\n'
        reason, sep, args = text.partition("\n\nReceived arguments:\n")
        require(reason.startswith(prefix) and sep and digest(json.loads(args)) == digest(actions[i]["arguments"]))
        pair.update(rejected="schema", response_sha256=digest(text))
    else:
        reply = json.loads(text)
        require(msg["isError"] is False and "output" in reply)
        pair["response_sha256"] = digest(reply)
require(digest(actions) == source["actions_sha256"] and len({p["id"] for p in pairs}) == len(pairs))
print(json.dumps(pairs))
"""


def executed_actions(pairs, raw, actions):

    need([dict(id=p["id"], name=p["name"]) for p in pairs] == raw["calls"])
    need(
        [dict(id=p["id"], name=p["name"], error=p["error"]) for p in pairs]
        == raw["tools"]
    )
    executed = [p for p in pairs if p["error"] is False]
    need(
        len(executed) < len(pairs)
        and all(
            p["error"] is False
            or (p["error"] is True and p.get("rejected") == "schema")
            for p in pairs
        )
    )
    actual = [
        dict(name=x["name"], arguments=json.loads(x["arguments"])) for x in actions
    ]
    need([hashobj(x) for x in actual] == [p["action_sha256"] for p in executed])
    return [p["response_sha256"] for p in executed]


def workplace_replay(batch, s, meta):

    incident = batch / "quarantine" / s.path / "incident.json"
    issue = read(incident)["incident"]
    need(read(incident)["sample"] == vars(s))
    need(s.dataset == "workplace" and issue["stage"] == "grade")
    answer = read(batch / s.path / "answer.json")
    proof = answer["artifacts"]
    raw, files = grade.original(batch, s, proof, "answer")
    folder = material(batch, s)
    spec = read(folder / "inputs/task_spec.json")
    need(proof["identity"] == answer["identity"] and proof["source"]["verified"])
    need(
        raw["users"] == [spec["prompt_sha256"]]
        and not raw["images"]
        and not grade.stop(raw, require_complete=True)
    )
    need(
        not raw["receipt"].get("verifier_issues")
        and raw["receipt"]["command_exit"] == 0
    )
    refbytes = (folder / "reference.json").read_bytes()
    need(sha(refbytes) == meta["reference"])
    actions = json.loads(files["actions.json"])
    pairs = json.loads(
        archive.ssh(
            "python3 -c " + shlex.quote(WORKPLACE_TRACE), encoded(proof["source"])
        )
    )
    expected = executed_actions(pairs, raw, actions["actions"])
    allowed = {x["name"] for x in read(folder / "inputs/tools.json")}
    need(all(p["name"] in allowed for p in pairs))
    reward = json.loads(files["reward.json"])["score"]
    need(type(reward) is int and reward in (0, 1))

    local = ROOT / ".local/omni"
    gym = local / "upstream/Gym"
    base = gym / "resources_servers/workplace_assistant"
    scorer = G / "benchmarks/workplace"
    cmd = inspect.getsource(replay_actions)
    cmd += "\nimport sys,json\nprint(json.dumps(replay_actions()))"
    version = dict(
        replay=sha(Path(__file__).read_bytes()),
        gym=ledger.snapshot(
            base,
            [
                p
                for p in base.rglob("*")
                if p.is_file() and p.suffix in (".py", ".csv", ".lock")
            ],
        ),
        scorer=sha((scorer / "score.py").read_bytes()),
    )
    need(
        version["scorer"]
        == read(batch / "manifest.json")["versions"]["benchmarks/workplace/score.py"]
    )
    proc = subprocess.run(
        [local / "workplace-env/bin/python", "-B", "-c", cmd],
        input=encoded([json.loads(refbytes), actions]),
        capture_output=True,
        timeout=120,
        cwd=scorer,
        env=dict(os.environ, PYTHONPATH=str(gym)),
    )
    need(proc.returncode == 0)
    replay = json.loads(proc.stdout)
    need(replay["outputs"] == expected and replay["score"] == reward)
    result = dict(
        score=reward,
        label="correct" if reward else "incorrect",
        origin="independent_replay",
    )
    freeze(
        batch / s.path / "adjudication.json",
        dict(
            sample=vars(s),
            identity=proof["identity"],
            manifest=read(batch / "manifest.sha256"),
            archive_sha256=proof["archive_sha256"],
            answer_sha256=sha((batch / s.path / "answer.json").read_bytes()),
            incident_sha256=sha(incident.read_bytes()),
            reference=meta["reference"],
            version=version,
            attempted=len(pairs),
            executed=len(expected),
            rejected=len(pairs) - len(expected),
            returns_sha256=sha(encoded(expected)),
            additional_generation=0,
            original_reward=reward,
            result=result,
        ),
    )
    return result


def replay_actions():
    """Rebuild the local simulator from its initial state and compare each returned value."""
    import asyncio, hashlib, sys
    from types import SimpleNamespace
    from resources_servers.workplace_assistant import app as gym

    ref, evidence = json.load(sys.stdin)
    server = gym.WorkbenchResourcesServer.model_construct(session_id_to_tool_env={})
    request = SimpleNamespace(session={gym.SESSION_ID_KEY: "local"})
    asyncio.run(server.seed_session(request, None))
    outputs = []
    for action in evidence["actions"]:
        args = gym.WorkbenchRequest.model_validate(json.loads(action["arguments"]))
        result = asyncio.run(
            server.route_to_python_function(action["name"], args, request)
        )
        raw = json.dumps(
            json.loads(result.model_dump_json()),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        outputs.append(hashlib.sha256(raw).hexdigest())
    from score import score

    return dict(outputs=outputs, score=score(ref, evidence))
