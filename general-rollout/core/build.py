"""Build and validate an immutable outer image, using the configured control service."""

import json, re, shlex, time, subprocess
from pathlib import Path
from backends import abra
from configs.service import DIGEST_HEADER, GATEWAY_SERVICES
from backends.abra import require
from backends.analysis_host import ssh, sessions
from core import grade
from core.dispatch import TERMINAL
from core.files import encoded, read, freeze, sha


def lite_defaults(worktree):
    script = """
    import {parseSessionConfig} from './acp/config.ts';
    const model={id:'default',provider:'openai-compatible',baseUrl:'http://localhost',apiKey:'unused'};
    const {models,settings}=parseSessionConfig({'com.simplexfoundry/session':{env:{},config:{schemaVersion:1,model}}});
    const {contextWindow,maxTokens}=models.providers['spx-llm'].models[0];
    console.log(JSON.stringify({contextWindow,maxTokens,reserveTokens:settings.compaction.reserveTokens}));
    """
    return json.loads(
        subprocess.check_output(
            ["node", "--input-type=module", "-e", script], cwd=worktree
        )
    )


def version(worktree, upstream, commit, repo="abranext"):
    expected = {"abranext": "spxix/AbraNext", "abralite": "spxix/AbraLite"}[repo]

    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=worktree, text=True, stderr=subprocess.DEVNULL
        ).strip()

    if repo == "abralite":
        require(
            git("remote", "get-url", "origin")
            .removesuffix(".git")
            .endswith(("/" + expected, ":" + expected))
        )
    if upstream and upstream.startswith("github-tree:"):
        # GitHub creates the commit using its own author metadata. Bind the
        # verified remote SHA to the exact tree and parent used by create_tree.
        proof = read(Path(upstream.removeprefix("github-tree:")))
        require(
            re.fullmatch("[a-f0-9]{40}", commit)
            and proof["commit"] == commit
            and proof["repository"] == expected
            and proof["branch"] == git("branch", "--show-current")
            and proof["local"] == git("rev-parse", "HEAD")
            and proof.get("local_parent", proof["parent"]) == git("rev-parse", "HEAD^")
            and (
                "local_parent" not in proof
                or (
                    proof["parent_tree"] == git("rev-parse", "HEAD^^{tree}")
                    and re.fullmatch("[a-f0-9]{40}", proof["parent"])
                )
            )
            and proof["tree"] == git("rev-parse", "HEAD^{tree}")
            and not git("status", "--porcelain")
        )
        return commit
    require(
        re.fullmatch("[a-f0-9]{40}", commit)
        and git("rev-parse", "HEAD") == commit == git("rev-parse", upstream)
        and not git("status", "--porcelain")
    )
    return commit


def verified(out, commit, repo="abranext"):
    b = read(out / "build.json")
    require(
        re.fullmatch("[a-f0-9]{40}", commit)
        and b["commit"] == commit
        and b.get("harness", "abranext") == repo
        and b["answer_verified"] is True
        and b["platform"] == "linux/amd64"
        and re.fullmatch(r"[^@]+@sha256:[0-9a-f]{64}", b["image"])
    )
    return b["image"]


def run(root, c, kind, metadata, data):
    existing = list(root.glob("runs/*/receipt.json"))
    if existing:
        (path,) = existing
        rec = read(path)
        require(rec["payload_sha256"] == sha(data))
    else:
        rec = abra.reserve(root, c, kind, metadata, data)
        print(root.name, rec["run_id"], flush=True)
        require(abra.send(root, rec, data, grade.quota(c)))
    rid = rec["run_id"]
    while True:
        status = abra.cli("status", rid, "--json")
        require(status["runId"] == rid)
        if status["status"] in TERMINAL:
            break
        time.sleep(10)
    require(status["status"] == "COMPLETED")
    (item,) = status["result"]
    require(item["state"] == "completed")
    return rec, item, abra.cli("profile", "--run", rid, "--json")


def default(out, c):
    from backends.fc import api

    commit = c["commit"]
    root = out / "default"
    clear = abra.preflight(c)
    provider = abra.provider(c, sandbox=True)
    repo = abra.harness(c)
    if repo == "abralite":
        provider = dict(provider, models=[abra.entry(c, {}, "arithmetic")])
    body = dict(
        mode="rollout",
        **abra.target(c),
        sandbox="v2",
        commit=commit,
        concurrency=1,
        samplesPerCase=1,
        episodeTimeoutS=900,
        deadlineS=4500,
        cases=[
            dict(
                id="arithmetic",
                query="Compute 17 + 25. Return only the integer. Do not use tools.",
            )
        ],
        config=dict(agentConfig=clear),
        env=dict(ABRA_MODELS_JSON=json.dumps(dict(providers={c["service"]: provider}))),
    )
    if c["service"] in GATEWAY_SERVICES:
        body["env"]["ABRA_SESSION_AFFINITY_HEADER"] = DIGEST_HEADER
    rec, item, profile = run(
        root, c, "answer", {"arithmetic": dict(clear=clear)}, encoded(body)
    )
    agent = profile["agentConfig"]
    require(
        all(
            (agent.get(k) or {}).get(n) is None
            for k, names in clear.items()
            for n in names
        )
    )
    require(
        not (agent.get("env") or {}).get("ABRA_HARNESS_MODE")
        and agent["model"]["baseUrl"].rstrip("/") == provider["baseUrl"]
    )
    ref = profile["image"]
    require(
        item["image"] == ref
        and re.fullmatch(
            re.escape(api.REGISTRY) + f"/spx-sandbox/{repo}@sha256:[a-f0-9]{{64}}", ref
        )
    )
    cfg = api.registry(api.ACR(), f"spx-sandbox/{repo}", ref.split("@")[1])
    require(cfg["config"]["Labels"]["org.opencontainers.image.revision"] == commit)
    sid = item["sessionId"]
    tid = item["taskId"]
    require(
        re.fullmatch("ses_[A-Za-z0-9_-]+", sid)
        and re.fullmatch("run_[A-Za-z0-9_-]+", tid)
    )
    script = """import json,sys,pathlib,re
p=pathlib.Path(sys.argv[1])
events=[x['event'] for f in (p/'.puck/journal').glob('*.jsonl') for x in map(json.loads,f.open()) if x['event'].get('runId')==sys.argv[2]]
answers=[x['data'].get('text','') for x in events if x['type']=='answer' and x['data'].get('status')=='ready']
print(json.dumps(bool(answers and re.search(r'\\b42\\b',answers[-1]))))"""
    session = f"{sessions(c)}/{sid}"
    require(
        json.loads(ssh("python3 -c " + shlex.quote(script) + " " + session + " " + tid))
    )
    freeze(
        out / "build.json",
        dict(
            commit=commit,
            image=ref,
            **({"harness": repo} if repo == "abralite" else {}),
            platform="linux/amd64",
            run=rec["run_id"],
            session=sid,
            task=tid,
            answer_verified=True,
        ),
    )
