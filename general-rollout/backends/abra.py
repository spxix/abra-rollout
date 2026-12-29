"""One platform request. The controller owns reservations and never logs payloads."""

import datetime, json, os, re, subprocess, tempfile, urllib.request, uuid
from pathlib import Path
from configs.service import (
    DIGEST_HEADER,
    GATEWAY,
    GATEWAY_SERVICES,
    model_config,
    private_text,
)
from core.errors import RolloutError
from core.files import encoded, freeze, read, sha
from core.quota import exhausted, payment_required
from core.dispatch import external_runs
from .analysis_host import PRIVATE
from . import platform

OFFLINE = "http://127.0.0.1:1/v1"
VM = dict(cpuMillis=4000, memoryMiB=12288)
RESOURCE_LIMITS = {
    "cpuMillis": (250, 16000),
    "memoryMiB": (256, 65536),
    "ephemeralStorageGiB": (15, 256),
}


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


def provider(c, *, sandbox=False):
    return model_config(
        c["service"], c["model"], profile=c.get("model_profile"), sandbox=sandbox
    )["providers"][c["service"]]


def agentic(spec):
    return bool(
        spec.get("tools", True) or spec.get("guest") or spec.get("enable_subagent")
    )


LITE_SWITCHES = {
    "compaction": "ABRA_COMPACTION_ENABLED",
    "microcompact": "ABRA_MICROCOMPACT_ENABLED",
    "warm_cache": "ABRA_COMPACT_WARM_CACHE",
    "spill": "ABRA_TOOL_SPILL_ENABLED",
    "fallback": "ABRA_COMPACT_FALLBACK",
    "memory": "ABRA_MEMORY_ENABLED",
    "time_guard": "ABRA_TIME_GUARD",
}


def harness(c):
    repo = c.get("harness", "abranext")
    require(repo in ("abranext", "abralite"))
    if repo == "abranext":
        require("lite_settings" not in c)
    return repo


def lite_settings(c, tools):
    opts = dict(c.get("lite_settings", {}))
    require("compact_threshold" not in c)
    for old, key in (
        ("single_turn_context_window", "contextWindow"),
        ("single_turn_max_tokens", "maxTokens"),
    ):
        if old in c and not tools:
            require(key not in opts)
            opts[key] = c[old]
    for k, v in opts.items():
        if k in LITE_SWITCHES:
            require(type(v) is bool)
        else:
            require(
                k in ("contextWindow", "maxTokens", "reserveTokens")
                and type(v) is int
                and v > 0
            )
    return opts


def target(c):
    return (
        dict(repo="abralite")
        if harness(c) == "abralite"
        else dict(repo="abranext", buildFlags={"disable-dag-filter": True})
    )


def entry(c, schedule, dataset, *, tools=False):
    (model,) = provider(c)["models"]
    if harness(c) == "abralite":
        opts = lite_settings(c, tools)
        model = dict(model)
        for key in ("contextWindow", "maxTokens"):
            model.pop(key, None)
            if key in opts:
                model[key] = opts[key]
    else:
        single_window = c.get("single_turn_context_window", 400000)
        require(
            type(single_window) is int and single_window in (400000, 1000000, 1048576)
        )
        single = c.get("single_turn_max_tokens", 131072)
        require(type(single) is int and single in (131072, 262144, single_window))
        window, cap = (320000, 65536) if tools else (single_window, single)
        # Only the original 1214 profile uses its extended cap for both modes.
        if c.get("service") == GATEWAY:
            cap = model["maxTokens"]
        model = dict(model, contextWindow=window, maxTokens=cap)
    level = schedule.get("thinking_by_dataset", {}).get(
        dataset, c.get("thinking_level", "max")
    )
    mapping = dict(model.get("thinkingLevelMap", {}), **c.get("thinking_map", {}))
    require(
        level in ("off", "minimal", "low", "medium", "high", "xhigh", "max")
        and level in mapping
        and mapping[level]
    )
    model = dict(
        model,
        thinkingLevelMap={level: mapping[level]},
    )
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


def _check_resources(spec):
    # CPU and memory remain a pair. Disk can be set independently.
    if not isinstance(spec, dict) or spec.keys() not in (
        VM.keys(),
        {"ephemeralStorageGiB"},
        RESOURCE_LIMITS.keys(),
    ):
        raise RolloutError("invalid_config", "preflight", field="resources")
    for key, value in spec.items():
        low, high = RESOURCE_LIMITS[key]
        if type(value) is not int or not low <= value <= high:
            raise RolloutError("invalid_config", "preflight", field="resources")


def resource_options(c):
    """Validate the whole configuration before reserving work."""
    by_dataset = c.get("resources_by_dataset", {})
    if not isinstance(by_dataset, dict):
        raise RolloutError("invalid_config", "preflight", field="resources")
    _check_resources(c.get("resources", VM))
    for spec in by_dataset.values():
        _check_resources(spec)
    return {k: c[k] for k in ("resources", "resources_by_dataset") if k in c}


def resources(c, dataset):
    options = resource_options(c)
    # Highest priority first preserves the serialized key order of old requests.
    vm = dict(options.get("resources_by_dataset", {}).get(dataset, {}))
    for defaults in (options.get("resources", {}), VM):
        for key, value in defaults.items():
            vm.setdefault(key, value)
    return vm


def payload(c, schedule, clear, dataset, backend, inputs, verify=False):
    require(
        re.fullmatch("[a-f0-9]{40}", c["commit"])
        and set(clear) == {"env", "secretEnv"}
        and all(v is None for m in clear.values() for v in m.values())
    )
    require(inputs and (not verify or backend == "dind"))
    cases = []
    modes = set()
    durations = []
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
        modes.add(agentic(spec))
        durations.append(
            spec.get("timeout_sec", 10800)
            + spec.get("post_verify", {}).get("timeout_sec", 0)
        )
        cases.append(
            dict(id=cid, query="Use the attached instruction.md.", files=files)
        )
    (tools,) = modes
    model = entry(c, schedule, dataset, tools=tools)
    lite = harness(c) == "abralite"
    if lite:
        require(backend in ("local", "dind") and (backend != "local" or not tools))
        if any(
            read(folder / "task_spec.json").get("images")
            for folder, _ in inputs.values()
        ):
            require("image" in model.setdefault("input", ["text", "image"]))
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
        else {c["service"]: dict(provider(c, sandbox=True), models=[model])}
    )
    env = dict(
        ABRA_HARNESS_MODE="general",
        ABRA_GENERAL_IMAGE_MODEL=c["model"],
        ABRA_GENERAL_REQUEST_AUDIT="1",
        ABRA_GENERAL_TRACE="0" if verify else "1",
        ABRA_MODELS_JSON=json.dumps(dict(providers=route), separators=(",", ":")),
    )
    if lite:
        del env["ABRA_GENERAL_IMAGE_MODEL"]
        opts = lite_settings(c, tools)
        for k, name in LITE_SWITCHES.items():
            if k in opts:
                env[name] = str(int(opts[k]))
        if "reserveTokens" in opts:
            env["ABRA_GENERAL_RESERVE_TOKENS"] = str(opts["reserveTokens"])
    if not verify and c["service"] in GATEWAY_SERVICES:
        env["ABRA_SESSION_AFFINITY_HEADER"] = DIGEST_HEADER
    if not verify and "compact_threshold" in c:
        threshold = c["compact_threshold"]
        require(tools and type(threshold) is int and threshold in (200000, 380000))
        env["ABRA_GENERAL_COMPACT_THRESHOLD"] = str(threshold)
    config = dict(agentConfig=clear)
    if backend == "fc":
        env["E2B_SANDBOX_API_KEY"] = private_text(PRIVATE / "direct-e2b.key").strip()
    elif backend == "dind":
        config.update(dind=True, resources=resources(c, dataset))
    else:
        require(backend == "local")
    timeout = max(2400 if verify else 0, max(durations) + 1200)
    return encoded(
        dict(
            mode="rollout",
            **target(c),
            sandbox="v2",
            commit=c["commit"],
            concurrency=len(cases),
            samplesPerCase=1,
            episodeTimeoutS=timeout,
            deadlineS=max(27600 if backend == "local" else 0, timeout + 3600),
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
        **({"harness": harness(c)} if "harness" in c else {}),
        kind=kind,
        ids=list(inputs),
        inputs=inputs,
        prepared=now(),
        payload_sha256=sha(data),
        **{k: c[k] for k in ("owner", "tenant", "commit", "image", "revision")},
    )
    if kind == "answer":
        models = json.loads(json.loads(data)["env"]["ABRA_MODELS_JSON"])
        url = models["providers"][c["service"]]["baseUrl"]
        receipt["endpoint_sha256"] = sha(url.rstrip("/").encode())
        freeze(root / "answer-endpoint.sha256", receipt["endpoint_sha256"])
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
    if receipt["kind"] == "answer":
        error = p.stderr.decode(errors="replace")
        if exhausted(error):
            quota.stop(rid, "answer")
        elif payment_required(error):
            quota.stop(rid, "http_402_check")
    accepted = p.returncode == 0 and p.stdout.strip() == rid.encode()
    diagnostic = {}
    if not accepted:
        match = re.search(rb"POST api/lab/runs: ([45]\d\d) ([a-z_]{2,48})\b", p.stderr)
        trace = re.search(rb"\btrace ([a-f0-9-]{16,40})\b", p.stderr)
        if match:
            diagnostic.update(http=int(match[1]), code=match[2].decode())
        if trace:
            diagnostic["trace"] = trace[1].decode()
    freeze(
        folder / ("submit-" + uuid.uuid4().hex + ".json"),
        dict(at=now(), accepted=accepted, exit=p.returncode, **diagnostic),
    )
    return accepted


def submit_history(root, rid):
    folder = root / "runs" / rid
    if not folder.exists():
        return []
    return [
        read(p)
        for p in sorted(
            folder.glob("submit-*.json"), key=lambda f: f.stat().st_mtime_ns
        )
    ]


def check_unaccepted(root, c, rid):
    """Verify whether an unaccepted run actually exists on the platform."""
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
    try:
        status = cli("status", rid, "--json")
        require(status["runId"] == rid)
        return "exists", status
    except Exception as exc:
        if type(exc).__name__ == "RolloutError" and "http=404" in str(exc):
            require(
                not (folder / "observed.json").exists()
                and not any(h.get("accepted") for h in submit_history(root, rid))
            )
            return "absent", None
        return "error", dict(error=type(exc).__name__)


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
