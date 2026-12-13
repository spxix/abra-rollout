import json, subprocess, os
from pathlib import Path
from core.files import encoded, sha
from .._closed import LOCAL, TASK, selected_pool

allow_internet = False
backend = "dind"
dependencies = (
    "_closed.py",
    "workplace/score.py",
    "workplace/bridge.py",
    "workplace/replay.py",
)


def material(row):
    params = row["responses_create_params"]
    system, user = params["input"]
    if [system["role"], user["role"]] != ["system", "user"]:
        raise ValueError("workplace roles")
    definitions = [
        {k: t[k] for k in ("name", "description", "parameters")}
        for t in params["tools"]
        if t["type"] == "function"
    ]
    names = [t["name"] for t in definitions]
    if len(set(names)) != len(params["tools"]) or len(names) not in (26, 27):
        raise ValueError("workplace tools")
    files = {
        "instruction.md": user["content"].encode(),
        "system_prompt.md": system["content"].encode(),
        "tools.json": encoded(definitions),
        "allow.json": encoded(names),
    }
    for name in ("bridge.py", "score.py"):
        files[name] = Path(__file__).with_name(name).read_bytes()
    invoke = "python3 /tmp/abra-guest/bridge.py"
    mounts = {
        n: dict(name=n, mode="400", sha256=sha(files[n]))
        for n in ("bridge.py", "score.py", "allow.json")
    }
    guest = dict(
        mounts=mounts,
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
    # Older rows lack metadata unused by the official action comparator.
    ref = dict(
        id=0,
        category="",
        environment_name="workplace_assistant",
        responses_create_params=params,
    )
    ref.update(row["reference"])
    files["reference.json"] = encoded(ref)
    post = dict(
        command="""python3 -c 'import urllib.request,pathlib; p=pathlib.Path; data=urllib.request.urlopen("http://127.0.0.1:18543/verify",p("/tests/reference.json").read_bytes()).read(); p("/logs/verifier/reward.json").write_bytes(data)'""",
        timeout_sec=180,
        files={
            "reference.json": dict(
                path="/tests/reference.json", sha256=sha(files["reference.json"])
            )
        },
        outputs={"reward.json": dict(path="/logs/verifier/reward.json", required=True)},
    )
    return (
        files,
        dict(
            artifact_mode="final_message",
            tools=[],
            timeout_sec=10800,
            system_prompt_sha256=sha(files["system_prompt.md"]),
            guest=guest,
            verify_user="root",
            post_verify=post,
        ),
        encoded(ref),
    )


def prepare(src, lock, wanted=None):
    stream = selected_pool("workplace", lock, wanted)
    for line in stream:
        row = json.loads(line)
        if wanted is None or row["id"] in wanted:
            yield row["id"], material(row)


def grade(ref, a, files, *, src, lock):
    evidence = json.loads(files["actions.json"])
    if [x["name"] for x in a["calls"]] != [x["name"] for x in evidence["actions"]]:
        raise ValueError("action log mismatch")
    if "reward.json" in files:
        value = json.loads(files["reward.json"])["score"]
        if type(value) != int or value not in (0, 1):
            raise ValueError("invalid Gym reward")
        return dict(
            score=value, label="correct" if value else "incorrect", origin="session"
        )
    p = subprocess.run(
        [
            LOCAL / "workplace-env/bin/python",
            "-B",
            Path(__file__).with_name("score.py"),
        ],
        env=dict(os.environ, PYTHONPATH=str(LOCAL / "upstream/Gym")),
        input=encoded([ref, evidence]),
        capture_output=True,
        timeout=120,
    )
    if p.returncode or p.stdout.strip() not in (b"0", b"1"):
        raise ValueError("workplace replay failed")
    return dict(
        score=int(p.stdout),
        origin="replay",
        label="correct" if int(p.stdout) else "incorrect",
    )
