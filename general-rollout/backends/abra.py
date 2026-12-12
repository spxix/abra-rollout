"""One platform request. The controller owns reservations and never logs payloads."""

import datetime, json, os, re, subprocess, tempfile, urllib.request, uuid
from pathlib import Path
from configs.service import model_config, private_text
from core.files import encoded, freeze, read, sha
from core.quota import exhausted
from core.dispatch import external_runs
from .analysis_host import PRIVATE
from . import platform

OFFLINE = "http://127.0.0.1:1/v1"
VM = dict(cpuMillis=4000, memoryMiB=12288)


def now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def require(ok):
    if not ok:
        raise ValueError("platform identity or request mismatch")


def cli(*args):
    if args == ("list", "--all"):
        return platform.inventory()
    if len(args) == 3 and args[0] == "status" and args[2] == "--json":
        return platform.get(platform.run_path(args[1]))
    if len(args) == 4 and args[:2] == ("profile", "--run") and args[3] == "--json":
        return platform.get(platform.run_path(args[2]) + "/template")
    p = subprocess.run(["abra", *args], capture_output=True, timeout=120)
    require(p.returncode == 0)
    return json.loads(p.stdout)


def preflight(config):
    session = read(
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "spx-lab-orchestrator/session.json"
    )
    url = session["baseUrl"].rstrip("/")
    require(
        url == config.get("platform_url", "https://eval-pre.simplexfoundry.com")
        and url.startswith("https://")
    )
    platform.bind(url)
    req = urllib.request.Request(
        url + "/api/v1/auth/me", headers={"Cookie": session["cookie"]}
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=15
    ) as f:
        who = json.load(f)
    require(
        who["id"] == config["owner"]
        and who["email"] == config.get("email", "rollout-01@pre.internal.simplex.co")
    )
    profile = cli("profile", "--json")
    require(profile["revision"] == config["revision"] and not profile.get("startupEnv"))
    return {k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")}


def provider(c):
    return model_config(c["service"], c["model"], profile=c.get("model_profile"))[
        "providers"
    ][c["service"]]


def entry(c, schedule, dataset):
    (model,) = provider(c)["models"]
    cap = schedule.get("max_tokens_by_benchmark", {}).get(dataset, model["maxTokens"])
    require(type(cap) is int and 0 < cap <= model["maxTokens"])
    level = schedule.get("thinking_by_dataset", {}).get(
        dataset, c.get("thinking_level", "max")
    )
    mapping = dict(model.get("thinkingLevelMap", {}), **c.get("thinking_map", {}))
    require(
        level in ("off", "minimal", "low", "medium", "high", "xhigh", "max")
        and level in mapping
        and mapping[level]
    )
    model = dict(model, maxTokens=cap, thinkingLevelMap={level: mapping[level]})
    if c.get("thinking_format"):
        model["compat"] = {
            **model.get("compat", {}),
            "thinkingFormat": c["thinking_format"],
        }
    sampling = {
        **model.get("samplingParams", {}),
        **c.get("sampling_params", {}),
        **schedule.get("sampling_by_dataset", {}).get(dataset, {}),
    }
    require(
        not sampling.keys()
        & {
            "messages",
            "tools",
            "model",
            "stream",
            "max_tokens",
            "max_completion_tokens",
            "reasoning_effort",
            "reasoning",
        }
    )
    if sampling:
        model["samplingParams"] = sampling
    return model


def resources(c, dataset):
    vm = c.get("resources_by_dataset", {}).get(dataset, c.get("resources", VM))
    require(
        vm.keys() == VM.keys() and all(type(v) is int and v > 0 for v in vm.values())
    )
    return vm


def payload(c, schedule, clear, dataset, backend, inputs, verify=False):
    require(
        re.fullmatch("[a-f0-9]{40}", c["commit"])
        and set(clear) == {"env", "secretEnv"}
        and all(v is None for m in clear.values() for v in m.values())
    )
    require(inputs and (not verify or backend == "dind"))
    cases = []
    for cid, (folder, hashes) in inputs.items():
        files = []
        for name, digest in hashes.items():
            p = folder / name
            require(
                p.parent == folder
                and p.resolve() == p
                and p.is_file()
                and sha(p.read_bytes()) == digest
            )
            files.append(dict(src=str(p), dest=name))
        spec = read(folder / "task_spec.json")
        require(
            spec["execution_env"] == backend
            and spec["mode"] == ("verify" if verify else "solve")
        )
        cases.append(
            dict(id=cid, query="Use the attached instruction.md.", files=files)
        )
    model = entry(c, schedule, dataset)
    route = (
        {
            "offline": dict(
                baseUrl=OFFLINE,
                api="openai-completions",
                apiKey="unused",
                models=[model],
            )
        }
        if verify
        else {c["service"]: dict(provider(c), models=[model])}
    )
    env = dict(
        ABRA_HARNESS_MODE="general",
        ABRA_GENERAL_IMAGE_MODEL=c["model"],
        ABRA_GENERAL_REQUEST_AUDIT="1",
        ABRA_GENERAL_TRACE="0" if verify else "1",
        ABRA_MODELS_JSON=json.dumps(dict(providers=route), separators=(",", ":")),
    )
    config = dict(agentConfig=clear)
    if backend == "fc":
        env["E2B_SANDBOX_API_KEY"] = private_text(PRIVATE / "direct-e2b.key").strip()
    elif backend == "dind":
        config.update(dind=True, resources=resources(c, dataset))
    else:
        require(backend == "local")
    timeout = (
        max(
            2400,
            max(
                read(folder / "task_spec.json")["timeout_sec"]
                for folder, _ in inputs.values()
            )
            + 1200,
        )
        if verify
        else max(
            read(folder / "task_spec.json").get("timeout_sec", 10800)
            for folder, _ in inputs.values()
        )
        + 1200
    )
    return encoded(
        dict(
            mode="rollout",
            sandbox="v2",
            commit=c["commit"],
            buildFlags={"disable-dag-filter": True},
            concurrency=len(cases),
            samplesPerCase=1,
            episodeTimeoutS=timeout,
            deadlineS=27600 if backend == "local" else timeout + 3600,
            cases=cases,
            config=config,
            env=env,
        )
    )


def reserve(root, c, kind, inputs, data):
    rid = str(uuid.uuid4())
    receipt = dict(
        run_id=rid,
        experiment=root.name,
        kind=kind,
        ids=list(inputs),
        inputs=inputs,
        prepared=now(),
        payload_sha256=sha(data),
        **{k: c[k] for k in ("owner", "tenant", "commit", "image", "revision")},
    )
    freeze(root / "runs" / rid / "receipt.json", receipt)
    return receipt


def send(root, receipt, data, quota):
    rid = receipt["run_id"]
    folder = root / "runs" / rid
    require(
        read(folder / "receipt.json") == receipt
        and sha(data) == receipt["payload_sha256"]
    )
    require(
        platform.session()["baseUrl"].rstrip("/")
        == read(root / "config.json").get(
            "platform_url", "https://eval-pre.simplexfoundry.com"
        )
    )
    if receipt["kind"] == "answer" and quota.paused():
        raise RuntimeError("quota paused")
    with tempfile.TemporaryFile(dir="/dev/shm") as f:
        f.write(data)
        f.seek(0)
        p = subprocess.run(
            ["abra", "submit", rid, f"/proc/self/fd/{f.fileno()}"],
            pass_fds=(f.fileno(),),
            capture_output=True,
            timeout=900,
        )
    if receipt["kind"] == "answer" and exhausted(p.stderr.decode(errors="replace")):
        quota.stop(rid, "answer")
    accepted = p.returncode == 0 and p.stdout.strip() == rid.encode()
    freeze(
        folder / ("submit-" + uuid.uuid4().hex + ".json"),
        dict(at=now(), accepted=accepted, exit=p.returncode),
    )
    return accepted


def reconcile_absent(root, c, rid):
    require(str(uuid.UUID(rid)) == rid)
    folder = root / "runs" / rid
    receipt = read(folder / "receipt.json")
    require(
        receipt["run_id"] == rid
        and receipt["experiment"] == root.name
        and all(
            receipt[k] == c[k]
            for k in ("owner", "tenant", "commit", "image", "revision")
        )
    )
    require(
        not (folder / "observed.json").exists()
        and not any(read(f)["accepted"] for f in folder.glob("submit-*.json"))
    )
    p = subprocess.run(
        ["abra", "status", rid, "--json"], capture_output=True, timeout=90
    )
    require(
        p.returncode != 0
        and f"GET api/lab/runs/{rid}: 404 not_found".encode() in p.stderr
    )
    from core.inventory import strict

    if not strict(c):
        return receipt
    runs = cli("list", "--all")
    own = {p.parent.name for p in root.glob("runs/*/receipt.json")}
    require(
        not any(r["runId"] == rid for r in runs)
        and not external_runs(root, c, own, runs)[1]
    )
    return receipt
