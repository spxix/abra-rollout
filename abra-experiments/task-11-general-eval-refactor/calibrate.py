"""Serial live controls. Resume each UUID from its own immutable receipt."""

import json, os, re, shlex, sys, time, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
sys.path.insert(0, str(ROOT / "general-rollout"))
from backends import abra
from backends.analysis_host import ssh
from backends.fc import api
from backends.cloud import cloud
from benchmarks import adapter
from core import ledger, archive, grade
from core.dispatch import TERMINAL
from core.files import encoded, read, freeze, write, sha
from core.prepare import BASE, SOURCES

require = abra.require
commit = "fbf51ea4ff8fc20256e8fa7804660456fd373f37"
out = D / "calibration" / commit[:8]
c = dict(read(BASE / "configs/config.json"), commit=commit, image=None)
schedule = read(BASE / "configs/schedule.json")
mod, lock, _ = adapter("deepswe")
pilot = D.parent / "task-5-frontier-bench/g2/formal/pilot"
cid = read(pilot / "templates.json")["items"][0]["instance_id"]
image = mod.image(lock, cid)
DIND_CASES = ("oracle", "nop", "broken", "oversize", "missing")
FC_CASES = {"oracle": 1, "nop": 0}


def run(root, kind, metadata, data):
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


def default():
    root = out / "default"
    clear = abra.preflight(c)
    provider = abra.provider(c, sandbox=True)
    body = dict(
        mode="rollout",
        sandbox="v2",
        commit=commit,
        buildFlags={"disable-dag-filter": True},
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
    rec, item, profile = run(
        root, "answer", {"arithmetic": dict(clear=clear)}, encoded(body)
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
            re.escape(api.REGISTRY) + "/spx-sandbox/abranext@sha256:[a-f0-9]{64}", ref
        )
    )
    cfg = api.registry(api.ACR(), "spx-sandbox/abranext", ref.split("@")[1])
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
    session = f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions/{sid}"
    require(
        json.loads(ssh("python3 -c " + shlex.quote(script) + " " + session + " " + tid))
    )
    freeze(
        out / "build.json",
        dict(
            commit=commit,
            image=ref,
            platform="linux/amd64",
            run=rec["run_id"],
            session=sid,
            task=tid,
            answer_verified=True,
        ),
    )


def inputs(variant, backend):
    proof = read(pilot / "controls/oracle.json")
    patch = (
        ROOT
        / ".private/task-5-frontier-bench/verification/g2/formal/pilot/controls/after.patch"
    ).read_bytes()
    require(sha(patch) == proof["after"])
    if variant == "nop":
        patch = b""
    if variant == "broken":
        patch = b"diff --git a/missing b/missing\ninvalid patch\n"
    data, v = mod.verification(
        SOURCES, cid, lock["cases"][cid], patch, proof["base_sha"]
    )
    probe = """import socket
for host in ('1.1.1.1','8.8.8.8'):
    try:
        socket.create_connection((host,443),2).close()
    except OSError:
        continue
    raise SystemExit(1)
print('blocked')"""
    v["outputs"]["network.txt"] = dict(path="/logs/verifier/network.txt", required=True)
    v["command"] = (
        "python3 -c "
        + shlex.quote(probe)
        + " >/logs/verifier/network.txt || exit 97; "
        + v["command"]
    )
    if (backend, variant) != ("dind", "oracle"):
        # The official script reorganizes the verifier directory. Write the
        # diagnostic after it returns, keeping the pre-test network guard.
        v["command"] = (
            v["command"].replace(
                " >/logs/verifier/network.txt || exit 97;", " >/dev/null || exit 97;"
            )
            + " && echo blocked >/logs/verifier/network.txt"
        )
    if variant in ("oversize", "missing"):
        v["command"] += (
            " && "
            + ("truncate -s 67108865" if variant == "oversize" else "rm -f")
            + " /logs/verifier/test-stdout.txt"
        )
    prompt = b"Verify the frozen patch locally."
    spec = dict(
        mode="verify",
        execution_env=backend,
        instance_id=cid,
        cwd="/app",
        artifact_mode="git_patch",
        patch_source="committed",
        tools=[],
        enable_subagent=False,
        timeout_sec=1820,
        prompt_sha256=sha(prompt),
        verification=v,
    )
    if backend == "dind":
        spec.update(
            image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
            limits=dict(cpu=2, memory_mib=8192),
        )
    data.update({"instruction.md": prompt, "task_spec.json": encoded(spec)})
    return data, patch


def control(backend, variant):
    require(
        backend in ("fc", "dind")
        and variant in (FC_CASES if backend == "fc" else DIND_CASES)
    )
    root = out / (backend + "-" + variant)
    if (root / "result.json").exists():
        return
    clear = abra.preflight(c)
    files, patch = inputs(variant, backend)
    s = ledger.Sample("deepswe", cid, 1)
    dest = archive.packet(root, s, "verify") / "inputs"
    for k, v in files.items():
        write(dest / k, v)
    hashes = {k: sha(v) for k, v in files.items()}
    extra = {}
    if backend == "dind":
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        meta = {
            variant: dict(sample=vars(s), files=hashes, backend=backend, clear=clear)
        }
        payload = abra.payload(
            c, schedule, clear, s.dataset, backend, {variant: (dest, hashes)}, True
        )
        if variant == "oracle":
            # The first control retained all official evidence. Audit this
            # exceptional failed platform case without changing its status.
            rid = "f2938882-a734-4e08-8f61-e99974f631ed"
            rec = read(root / "runs" / rid / "receipt.json")
            require(rec["payload_sha256"] == sha(payload))
            (item,) = abra.cli("status", rid, "--json")["result"]
            profile = abra.cli("profile", "--run", rid, "--json")
            require(
                item["state"] == "failed"
                and item["image"] == profile["image"] == c["image"]
                and profile["agentConfig"]["model"]["baseUrl"] == abra.OFFLINE
                and profile["resources"] == abra.VM
            )
            proof = archive.capture(root, rec, item)
            a, raw = grade.original(root, s, proof, "verify")
            r = a["receipt"]
            require(
                not a.get("trace_error")
                and not a["wire"]
                and not a["assistants"]
                and not a["tool_events"]
                and item["stats"]["model"]["calls"] == r["model_requests"] == 0
            )
            require(
                r["verification"] == json.loads(files["task_spec.json"])["verification"]
                and r["network"] == "none"
                and r["command_exit"] == 0
                and r["kill_ok"]
                and r["image"]
                == api.REGISTRY + "/" + image["repo"] + "@" + image["digest"]
            )
            require(
                r["verifier_issues"].get("network.txt") == "missing"
                and not r["export_ok"]
                and not r["archive_verified"]
                and all(x == [1001, 1001] for x in a["owners"].values())
            )
            freeze(
                root / "incident.json",
                dict(
                    platform=item["state"],
                    diagnostic="network marker moved by official script",
                    guard_passed=True,
                    export_ok=False,
                    archive_verified=False,
                    official_exit=int(raw["exit-code"]),
                    proof=proof,
                ),
            )
        else:
            rec, item, _ = run(root, "verify", meta, payload)
            proof = archive.capture(root, rec, item)
            archive.validate(root, rec, item, proof)
            a, raw = grade.original(root, s, proof, "verify")
        issues = a["receipt"]["verifier_issues"]
        extra = proof["identity"]
    else:
        group = out / "fc"
        # A recorded guest must resume against its original template, even
        # when the parent was interrupted between guest cleanup and scoring.
        guest = root / s.path / "fc-verify/sandbox.json"
        if guest.exists():
            tid = read(guest)["template_id"]
            require(
                read(group / "resources/deepswe/templates.json")["items"][image["tag"]][
                    "template_id"
                ]
                == tid
            )
        else:
            tid = cloud(
                "template",
                group,
                dataset="deepswe",
                image=image,
                originals={image["tag"]: image["digest"]},
            )
        info = cloud("verify", root, sample=str(s.path), private=str(dest), tid=tid)
        raw = {k: (dest.parent / "verified" / k).read_bytes() for k in info["hashes"]}
        require(all(sha(v) == info["hashes"][k] for k, v in raw.items()))
        issues = info["issues"]
        box = read(root / s.path / "fc-verify/sandbox.json")
        require(box["termination_http"] == 404)
        extra = dict(template=tid, sandbox=box["sandbox_id"])
    if (backend, variant) != ("dind", "oracle"):
        require(raw["network.txt"].strip() == b"blocked")
    result = mod.verified(raw, {"model.patch": patch}, issues)
    require(
        result["score"] == int(variant not in ("nop", "broken"))
        and not result.get("audit")
    )
    if variant == "broken":
        require(result["label"] == "apply_failed")
    if variant in ("oversize", "missing"):
        require(issues.get("test-stdout.txt") == variant)
    freeze(
        root / "result.json",
        dict(
            **extra,
            **result,
            patch=sha(patch),
            files={k: sha(v) for k, v in raw.items()},
        ),
    )
    print(backend, variant, result["score"], flush=True)


def main():
    os.umask(0o077)
    with ledger.locked(out):
        if sys.argv[1] == "default":
            return default()
        build = read(out / "build.json")
        require(build["commit"] == commit)
        c["image"] = build["image"]
        for variant in DIND_CASES:
            control("dind", variant)
        for variant in FC_CASES:
            control("fc", variant)
        # This template is private to two SDK controls. Other Runs may continue.
        abra.preflight(c)
        group = out / "fc"
        templates = read(group / "resources/deepswe/templates.json")
        item = templates["items"][image["tag"]]
        tid = item["template_id"]
        require(set(templates["items"]) == {image["tag"]})
        require(
            {p.parent for p in out.glob("fc-*/**/fc-verify/sandbox.json")}
            == {
                (
                    out
                    / ("fc-" + variant)
                    / ledger.Sample("deepswe", cid, 1).path
                    / "fc-verify"
                )
                for variant in FC_CASES
            }
        )
        for variant, expected in FC_CASES.items():
            root = out / ("fc-" + variant)
            result = read(root / "result.json")
            require(result["score"] == expected and not result.get("audit"))
            (path,) = root.glob("**/fc-verify/sandbox.json")
            box = read(path)
            require(
                result["template"] == box["template_id"] == tid
                and result["sandbox"] == box["sandbox_id"]
                and box["termination_http"] == api.gone(box["sandbox_id"]) == 404
            )
        # Check other batch ledgers and actual FC inputs for references, including
        # completed answers whose verification could still use their template.
        for path in D.glob("**/resources/*/templates.json"):
            if group in path.parents:
                continue
            for peer in read(path)["items"].values():
                require(
                    not any(
                        peer.get(k) == item[k]
                        for k in ("template_id", "tag", "build_tag")
                    )
                )
        for path in D.glob("**/runs/*/receipt.json"):
            for meta in read(path)["inputs"].values():
                if meta.get("backend") == "fc":
                    sample = ledger.Sample(**meta["sample"])
                    spec = (
                        archive.packet(path.parents[2], sample, "answer")
                        / "inputs/task_spec.json"
                    )
                    require(
                        sha(spec.read_bytes()) == meta["files"]["task_spec.json"]
                        and read(spec).get("template_id") != tid
                    )
        freeze(
            group / "scope.json",
            dict(controls=list(FC_CASES), template=tid, unresolved_references=0),
        )
        cloud("retire", out / "fc", datasets=["deepswe"])


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.exit(
            type(e).__name__
            + " "
            + str(
                [
                    (Path(x.filename).name, x.lineno)
                    for x in traceback.extract_tb(e.__traceback__)[-4:]
                ]
            )
        )
