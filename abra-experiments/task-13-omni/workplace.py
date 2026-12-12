"""Compare the live Gym session with action replay, including an empty session."""

import contextlib, io, json, os, sys, tempfile, threading, traceback, urllib.request
from pathlib import Path
from check import D, G, encoded, freeze
from benchmarks.workplace import TASK, material, grade, bridge

sys.path[:0] = [str(TASK / "upstream/Gym"), str(G / "benchmarks/workplace")]
from score import score


def run():
    with (
        TASK / "data/raw/nvidia/Nemotron-RL-agent-workplace_assistant/train.jsonl"
    ).open() as f:
        for line in f:
            row = json.loads(line)
            if not row["ground_truth"]:
                continue
            metadata = {
                k: row[k]
                for k in ("ground_truth", "id", "category", "environment_name")
            }
            files, spec, raw = material(dict(row, reference=metadata))
            ref = json.loads(raw)
            if score(ref, dict(actions=[])) == 0:
                break
        else:
            raise ValueError("missing control")
    results = []
    for expected, actions in enumerate([[], ref["ground_truth"]]):
        with tempfile.TemporaryDirectory() as folder:
            bridge.folder = Path(folder)
            (bridge.folder / "allow.json").write_bytes(files["allow.json"])
            with bridge.service(0) as server:
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()

                def post(name, data):
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{server.server_port}/" + name,
                        data,
                        timeout=90,
                    ) as response:
                        return response.read()

                try:
                    for action in actions:
                        post(action["name"], action["arguments"].encode())
                    reward = post("verify", raw)
                finally:
                    server.shutdown()
                    t.join()
            archive = {"actions.json": (bridge.folder / "actions.json").read_bytes()}
            a = dict(calls=actions)
            live = grade(
                ref, a, dict(archive, **{"reward.json": reward}), src=None, lock=None
            )
            replay = grade(ref, a, archive, src=None, lock=None)
            if live["score"] != expected or replay["score"] != expected:
                raise ValueError("reward mismatch")
            results.append(dict(actions=len(actions), live=live, replay=replay))
    freeze(
        D / "checks/workplace-alignment.json",
        dict(environment="local Gym loopback", controls=results),
    )


def replay_actions():
    """Rebuild the local simulator from its initial state and compare each returned value."""
    import asyncio, hashlib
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
    return dict(outputs=outputs, score=score(ref, evidence))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            if sys.argv[1:] == ["--replay-actions"]:
                result = replay_actions()
            else:
                run()
                result = None
        print(json.dumps(result) if result is not None else "passed")
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-7:]
            ],
        )
        sys.exit(1)
