"""Preserve the stationary original before any protocol or grading decision."""

import base64, gzip, json, shlex, threading
from functools import lru_cache
from backends import abra, analysis_host
from backends.analysis_host import ssh
from backends.audit import audit
from backends.cloud import cloud
from backends.batch import Batch
from benchmarks import adapter
from .files import encoded, freeze, read, sha, write
from .ledger import Sample, record_answer
from .prepare import BASE, PRIVATE
from .quota import EXHAUSTED


def material(root, s):
    return PRIVATE / "experiments" / root.name / s.dataset / s.case


def packet(root, s, kind):
    return material(root, s) / s.path.name / kind


def repair_path(root, s):
    return root / "repairs" / (sha(encoded(vars(s))) + ".json")


def inputs(root, s, kind, backend):
    if kind == "verify":
        return packet(root, s, kind) / "inputs"
    bound = backend == "fc" or (backend == "dind" and repair_path(root, s).exists())
    return material(root, s) / ("bound-inputs" if bound else "inputs")


_archives = Batch(6)


def fetch(requests):
    raw = ssh(
        "python3 -c " + shlex.quote((BASE / "backends/collect.py").read_text()),
        encoded(requests),
        timeout=240,
    )
    rows = gzip.decompress(raw).splitlines() if raw.startswith(b"\x1f\x8b") else [raw]
    return [json.loads(raw) for raw in rows]


def stop_session(root, rid, sid, q, *, payment=False):
    marker = root / "runs" / rid / (sid + ".quota")
    if not marker.exists():
        q.stop(rid, "http_402_check" if payment else "trajectory")
        # Activity and terminal collection may observe the same session together.
        freeze(marker, dict(run=rid, session=sid))


def capture(root, rec, item, q=None):
    rid = rec["run_id"]
    kind = rec["kind"]
    meta = rec["inputs"][item["id"]]
    s = Sample(**meta["sample"])
    src = packet(root, s, kind)
    spec = read(inputs(root, s, kind, meta["backend"]) / "task_spec.json")
    identity = dict(run=rid, session=item["sessionId"], task=item["taskId"])
    dest = src / rid
    path = dest / "archive.json"
    config = read(root / "config.json")
    indexed = config.get("trajectory_storage") == "agenticfs" and kind == "answer"
    if indexed:
        freeze(
            root / "runs" / rid / (item["id"] + ".origin.json"),
            dict(
                **identity,
                execution=item.get("executionId"),
                root=analysis_host.sessions(config),
            ),
        )
    if not path.exists():
        request = dict(
            root=analysis_host.sessions(config),
            index_only=indexed,
            audit_tools=kind == "answer"
            and hasattr(adapter(s.dataset)[0], "observations"),
            quota_pattern=EXHAUSTED if kind == "answer" else None,
            spec=spec,
            files=meta["files"],
            **{k: item.get(k) for k in ("sessionId", "taskId", "executionId")},
        )
        a = _archives.call(request, fetch)
        if kind == "answer" and (a.get("quota_exhausted") or a.get("payment_required")):
            if q is None:
                from .grade import quota

                q = quota(read(root / "config.json"))
            stop_session(
                root, rid, identity["session"], q, payment=not a.get("quota_exhausted")
            )
        if "collection_error" in a:
            raise RuntimeError("remote collection failed")
        if indexed:
            abra.require("trajectory" not in a and "answer" not in a)
        if "trajectory" in a:
            from .trajectories import store

            trace = a.pop("trajectory")
            trace["interrupted"] = any(
                a["receipt"].get(k) for k in ("budget_exhausted", "step_limit_reached")
            ) or a["receipt"].get("stop_reason") in ("length", "aborted", "cancelled")
            try:
                a["trajectory"] = store(material(root, s).parents[1], trace)
            except (ValueError, KeyError, TypeError):
                a["trajectory_error"] = "invalid_trajectory"
                write(
                    dest / "incomplete.json.gz", gzip.compress(encoded(trace), mtime=0)
                )
        for name, data in a.pop("files").items():
            if "/" in name or name in (".", ".."):
                raise ValueError("artifact path")
            write(dest / "files" / name, base64.b64decode(data, validate=True))
        freeze(path, a)
    a = read(path)
    r = a["receipt"]
    identity["execution"] = a["execution"]
    identity["layout"] = a.get("layout", "attempt")
    abra.require(
        (identity["execution"] or identity["layout"] == "session")
        and item.get("executionId") in (None, a["execution"])
    )
    if spec["execution_env"] == "fc":
        if r.get("recovery") and not r["export_ok"]:
            recovery = dest / "recovery.json"
            if not recovery.exists():
                freeze(recovery, cloud("retrieve", root, receipt=r, spec=spec))
            recovered = read(recovery)
            name = r["required_artifact"]
            abra.require(
                name == "model.patch"
                or name in spec.get("guest", {}).get("exports", {})
            )
            write(
                dest / "files" / name,
                base64.b64decode(recovered["artifact"], validate=True),
            )
            cloud(
                "finish",
                root,
                key=sha(str(s.path).encode()),
                archive=dict(receipt=r, **recovered),
            )
        else:
            abra.require(cloud("gone", root, sid=r["sandbox_id"]) == 404)
    hashes = {f.name: sha(f.read_bytes()) for f in (dest / "files").glob("*")}
    if kind == "verify":
        abra.require(hashes == r["verifier_files"])
    elif r.get("required_artifact"):
        name = r["required_artifact"]
        expected = (
            read(dest / "recovery.json")["recovered"]["sha256"]
            if (dest / "recovery.json").exists()
            else r.get("patch_sha256")
            if name == "model.patch"
            else r.get("exports", {}).get(name, {}).get("checksum")
        )
        abra.require(name in hashes and hashes[name] == expected)
    if spec.get("post_verify"):
        # Preserve the original even if the verifier was interrupted. The scorer
        # decides whether the archived evidence is sufficient for a verdict.
        outputs = spec["post_verify"]["outputs"]
        observed = r.get("verifier_files", {})
        abra.require(set(observed) <= set(outputs))
        abra.require(all(hashes.get(k) == v for k, v in observed.items()))
    for name, export in spec.get("guest", {}).get("exports", {}).items():
        if name in hashes:
            if not (dest / "recovery.json").exists():
                abra.require(hashes[name] == r["exports"][name]["checksum"])
        else:
            abra.require(not export["required"])
    evidence = dict(
        identity=identity,
        archive_sha256=sha(path.read_bytes()),
        files=hashes,
        platform=item["state"],
        profile_revision=item.get("revision"),
        timing={k: item.get("stats", {}).get(k) for k in ("queuedMs", "runMs")},
        tool_stats={
            k: v
            for k, v in (item.get("stats", {}).get("tools") or {}).items()
            if type(v) in (int, float)
        },
        usage={
            k: v
            for k, v in (item.get("stats", {}).get("model") or {}).items()
            if type(v) in (int, float)
        },
        observation=dict(
            receipt={
                k: r.get(k)
                for k in (
                    "started_ms",
                    "answer_finished_ms",
                    "budget_exhausted",
                    "step_limit_reached",
                    "stop_reason",
                )
            },
            waits_ms=a.get("waits_ms"),
            truncated=any(
                v in ("length", "max_tokens")
                for v in [
                    r.get("stop_reason"),
                    *a.get("stops", []),
                    *(m.get("stopReason") for m in a.get("assistants", [])),
                    *(
                        v.get("finish_reason")
                        for k, v in a.get("wire", [])
                        if k == "abra.response"
                    ),
                ]
            ),
        ),
        stop=r["stop_reason"],
    )
    if kind == "answer" and "campaign" in config:
        evidence["observation"]["http_attempts"] = len(a["http_attempts"])
        evidence["observation"]["request_ids"] = sum(
            bool(x["request_id"]) for x in a["http_attempts"]
        )
    if kind == "answer" and "solve_timeout_sec" in config:
        evidence["observation"]["initialization_finished_ms"] = (
            r.get("initialization") or {}
        ).get("finished_ms")
    if (
        kind == "answer"
        and s.dataset == "swe_rebench"
        and spec.get("allow_internet") is False
    ):
        from benchmarks.swe_rebench import verifier_observation

        ref = read(material(root, s) / "reference.json")
        raw_files = {name: (dest / "files" / name).read_bytes() for name in hashes}
        evidence["observation"]["inplace_verifier"] = verifier_observation(
            ref, r, raw_files
        )
    if indexed:
        evidence["source"] = a.get("source")
    freeze(root / "runs" / rid / (item["id"] + ".archive.json"), evidence)
    return evidence


_profile_locks = [threading.Lock() for _ in range(32)]


@lru_cache(maxsize=256)
def profile_for(rid):
    raw = abra.cli("profile", "--run", rid, "--json")
    agent = raw["agentConfig"]
    clean = {
        k: {
            name: True
            for name, value in (agent.get(k) or {}).items()
            if value is not None
        }
        for k in ("env", "secretEnv")
    }
    clean["model"] = {"baseUrl": agent["model"]["baseUrl"]}
    clean["harnessSettings"] = {
        "models": [
            {
                k: m[k]
                for k in (
                    "id",
                    "maxTokens",
                    "contextWindow",
                    "thinkingLevelMap",
                    "samplingParams",
                )
                if k in m
            }
            for m in agent.get("harnessSettings", {}).get("models", [])
        ]
    }
    return dict(
        image=raw["image"],
        revision=raw.get("revision"),
        resources=raw.get("resources"),
        agentConfig=clean,
    )


def supplement(root, sample, proof, a):
    path = root / sample.path / "window.json"
    if path.exists():
        evidence = read(path)
        abra.require(
            "context_estimates" not in a
            and evidence["archive"] == proof["archive_sha256"]
            and evidence["wire"] == sha(encoded(a["wire"]))
            and evidence["source"] == sha(encoded(a["source"]))
        )
        a["context_estimates"] = evidence["estimates"]


def validate(root, rec, item, proof):
    meta = rec["inputs"][item["id"]]
    s = Sample(**meta["sample"])
    kind = rec["kind"]
    src = packet(root, s, kind)
    rid = rec["run_id"]
    spec = read(inputs(root, s, kind, meta["backend"]) / "task_spec.json")
    abra.require(
        sha((src / rid / "archive.json").read_bytes()) == proof["archive_sha256"]
    )
    a = read(src / rid / "archive.json")
    if kind == "answer":
        supplement(root, s, proof, a)
    c = read(root / "config.json")
    schedule = read(root / "schedule.json")
    if kind == "answer" and "solve_timeout_sec" in c:
        abra.require(
            a["receipt"].get("timeout_sec")
            == spec["timeout_sec"]
            == c["solve_timeout_sec"]
        )
    abra.require(item.get("image") == rec["image"])
    if kind == "verify":
        abra.require(
            item["state"] == "completed"
            and not any(
                item["stats"].get("model", {}).get(k, 0)
                for k in ("calls", "inputTokens", "outputTokens")
            )
        )
    with _profile_locks[hash(rid) % len(_profile_locks)]:
        profile = profile_for(rid)
    abra.require(
        profile["image"] == rec["image"]
        and item.get("revision") == profile.get("revision")
    )
    lite = abra.harness(c) == "abralite"
    abra.require(abra.harness(rec) == abra.harness(c))
    model = abra.entry(c, schedule, s.dataset, tools=abra.agentic(spec))
    if kind == "verify":
        url = abra.OFFLINE
    elif "endpoint_sha256" in rec:
        url = profile["agentConfig"]["model"]["baseUrl"]
        abra.require(sha(url.rstrip("/").encode()) == rec["endpoint_sha256"])
    else:
        # Receipts predating sandbox_url used the default endpoint.
        url = abra.provider(c)["baseUrl"]
    if kind != "verify":
        (installed,) = [
            m
            for m in profile["agentConfig"]["harnessSettings"]["models"]
            if m["id"] == model["id"]
        ]
        abra.require(
            all(
                (installed.get(k) or {}) == (model.get(k) or {})
                for k in (
                    "maxTokens",
                    "contextWindow",
                    "thinkingLevelMap",
                    "samplingParams",
                )
            )
        )
        model = dict(model, samplingParams=installed.get("samplingParams") or {})
    mod = adapter(s.dataset)[0]
    tools = getattr(mod, "tools", spec["tools"]) if kind == "answer" else []
    if kind == "answer" and spec.get("guest", {}).get("custom_tools"):
        custom = spec["guest"]["custom_tools"]
        path = inputs(root, s, kind, meta["backend"]) / custom["file"]
        abra.require(
            sha(path.read_bytes()) == custom["sha256"] == meta["files"][custom["file"]]
        )
        names = [t["name"] for t in read(path)]
        abra.require(names and len(names) == len(set(names)) and not spec["tools"])
        if hasattr(mod, "tools"):
            abra.require(set(names) == set(mod.tools))
        tools = names
    if lite and kind == "answer":
        if spec.get("enable_subagent"):
            tools = [*tools, "subagent", "subagent_wait", "subagent_get"]
        opts = abra.lite_settings(c, abra.agentic(spec))
        expected = c["lite_defaults"] | opts
        runtime = a["receipt"]["runtime"]
        for k in ("contextWindow", "maxTokens"):
            abra.require(runtime[k] == expected[k])
            model[k] = expected[k]
        compaction = a["receipt"]["compaction"]
        abra.require(
            compaction["reserveTokens"] == expected["reserveTokens"]
            and compaction["enabled"] is opts.get("compaction", True)
        )
        readable = not spec.get("guest") and bool({"bash", "read"}.intersection(tools))
        writable = bool({"bash", "write"}.intersection(tools))
        abra.require(
            runtime["memory"] is (readable and writable and opts.get("memory", True))
        )
        abra.require(runtime["spill"] is (readable and opts.get("spill", True)))
        abra.require(
            all(
                data.get("harness") == "abralite"
                for kind, data in a["wire"]
                if kind == "abra.request"
            )
        )
        if runtime["memory"] or runtime["spill"]:
            abra.require(
                spec["execution_env"] == "dind"
                and a["receipt"].get("context_verified") is True
            )
    if not tools and item.get("stats", {}).get("tools", {}).get("calls"):
        import warnings

        warnings.warn(f"{rid}: unexpected platform tool count", RuntimeWarning)
    if kind == "answer" and not lite:
        compaction = a["receipt"]["compaction"]
        abra.require(
            compaction["enabled"] is True
            and compaction["reserveTokens"] == 16384
            and a["receipt"].get("compact_threshold") == c.get("compact_threshold")
        )
    audit(
        a,
        spec,
        meta["files"],
        profile,
        model,
        url,
        meta["clear"],
        tools,
        abra.resources(c, s.dataset),
    )
    if kind == "answer":
        record_answer(root, s, proof["identity"], proof, proof["stop"])
    else:
        freeze(root / s.path / "verification.json", proof)
    freeze(root / "runs" / rid / (item["id"] + ".validated.json"), proof)


def read_source(root, s, proof, archived):
    identity = proof["identity"]
    ref = proof["source"]
    base = analysis_host.sessions(read(root / "config.json"))
    expected = base + "/" + identity["session"]
    if identity["layout"] == "attempt":
        expected += "/.attempts/" + identity["execution"]
    abra.require(
        ref
        and ref == archived["source"]
        and ref["path"] == expected
        and all(ref[k] == identity[k] for k in ("session", "task", "execution"))
    )
    rec = read(root / "runs" / identity["run"] / "receipt.json")
    abra.require(rec["run_id"] == identity["run"] and rec["kind"] == "answer")
    (meta,) = [v for v in rec["inputs"].values() if v["sample"] == vars(s)]
    spec = read(inputs(root, s, "answer", meta["backend"]) / "task_spec.json")
    request = dict(
        root=base,
        sessionId=identity["session"],
        taskId=identity["task"],
        executionId=identity["execution"],
        spec=spec,
        files=meta["files"],
        index_only=True,
        read_answer=True,
        audit_tools=hasattr(adapter(s.dataset)[0], "observations"),
        skip_files=True,
    )
    current = _archives.call(request, fetch)
    abra.require(
        not current.get("trace_error")
        and current.get("source") == ref
        and current["receipt"] == archived["receipt"]
        and sha(current["answer"].encode()) == archived["answer_sha256"]
    )
    return current["answer"]
