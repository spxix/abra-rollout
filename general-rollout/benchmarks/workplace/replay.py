"""Check rejected calls against the journal, then replay only executed Gym actions."""

import inspect
import json
import os
import shlex
import subprocess
from pathlib import Path

from backends.abra import require
from backends.analysis_host import ssh
from core.files import encoded, read, sha
from .._closed import LOCAL


def actions(source):
    import hashlib, json
    from pathlib import Path

    def digest(value):
        return hashlib.sha256(
            json.dumps(
                value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
            ).encode()
        ).hexdigest()

    ((name, expected),) = source["sources"].items()
    p = Path(source["path"]) / "state" / name
    raw = p.read_bytes()
    if p.resolve() != p or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("journal drift")
    calls, returns, executed = [], [], []
    for line in raw.splitlines():
        m = json.loads(line).get("message") or {}
        if m.get("role") == "assistant":
            calls.extend(b for b in m["content"] if b["type"] == "toolCall")
        if m.get("role") != "toolResult":
            continue
        call = calls[len(returns)]
        if (m["toolCallId"], m["toolName"]) != (call["id"], call["name"]):
            raise ValueError("call mismatch")
        returns.append(dict(id=call["id"], name=call["name"], error=m["isError"]))
        (block,) = m["content"]
        text = block["text"]
        if m["isError"] is True:
            desc, sep, args = text.partition("\n\nReceived arguments:\n")
            if not (
                sep
                and desc.startswith(
                    'Validation failed for tool "' + call["name"] + '":\n'
                )
                and digest(json.loads(args)) == digest(call["arguments"])
            ):
                raise ValueError("unconfirmed rejection")
        elif m["isError"] is False:
            executed.append(
                [call["name"], digest(call["arguments"]), digest(json.loads(text))]
            )
        else:
            raise ValueError("unknown execution")
    if (
        len(returns) != len(calls)
        or digest([dict(name=c["name"], arguments=c["arguments"]) for c in calls])
        != source["actions_sha256"]
    ):
        raise ValueError("action digest")
    return [returns, executed]


def simulate(ref, evidence):
    import asyncio, hashlib, json
    from types import SimpleNamespace
    from resources_servers.workplace_assistant import app
    from score import score

    server = app.WorkbenchResourcesServer.model_construct(session_id_to_tool_env={})
    request = SimpleNamespace(session={app.SESSION_ID_KEY: "audit"})
    asyncio.run(server.seed_session(request, None))
    actual = []
    for action in evidence["actions"]:
        args = json.loads(action["arguments"])
        value = asyncio.run(
            server.route_to_python_function(
                action["name"], app.WorkbenchRequest.model_validate(args), request
            )
        )
        actual.append(
            [
                action["name"],
                *[
                    hashlib.sha256(
                        json.dumps(
                            v, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                        ).encode()
                    ).hexdigest()
                    for v in (args, json.loads(value.model_dump_json()))
                ],
            ]
        )
    return [actual, score(ref, evidence)]


def adjudicate(folder, raw, files, reference):
    data = (folder / "reference.json").read_bytes()
    require(
        sha(data) == reference
        and raw["receipt"]["command_exit"] == 0
        and not raw["receipt"]["verifier_issues"]
    )
    cmd = (
        inspect.getsource(actions)
        + "\nimport json,sys\nprint(json.dumps(actions(json.load(sys.stdin))))"
    )
    returns, expected = json.loads(
        ssh("python3 -B -c " + shlex.quote(cmd), encoded(raw["source"]))
    )
    require(
        returns == raw["tools"]
        and [dict(id=r["id"], name=r["name"]) for r in returns] == raw["calls"]
    )
    require(len({r["id"] for r in returns}) == len(returns) > len(expected))
    require(
        {r["name"] for r in returns}
        <= {t["name"] for t in read(folder / "inputs/tools.json")}
    )
    script = (
        inspect.getsource(simulate)
        + "\nimport json,sys\nprint(json.dumps(simulate(*json.load(sys.stdin))))"
    )
    result = subprocess.run(
        [LOCAL / "workplace-env/bin/python", "-B", "-c", script],
        input=encoded([json.loads(data), json.loads(files["actions.json"])]),
        capture_output=True,
        cwd=Path(__file__).parent,
        env=dict(os.environ, PYTHONPATH=str(LOCAL / "upstream/Gym")),
        timeout=120,
    )
    require(result.returncode == 0)
    actual, reward = json.loads(result.stdout)
    require(
        actual == expected
        and reward in (0, 1)
        and reward == json.loads(files["reward.json"])["score"]
    )
    return dict(
        origin="independent_replay",
        score=reward,
        label="correct" if reward else "incorrect",
    ), dict(
        attempted=len(returns),
        executed=len(actual),
        outputs_sha256=sha(encoded(actual)),
    )
