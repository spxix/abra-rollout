"""Task-7 synthetic acceptance using the same public configuration as the suite."""

import argparse, json, os, sys, uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "infron"
sys.path.insert(0, str(OLD))
import harness as h
import model_config as cfg

m, p = h.m, h.p
read, save, sha = p.read, p.save, p.sha
commit = "1bbb37a8e8c9afb0969af9a5d9118bbc43a1ba63"


def audit_events():
    import json, sys
    from pathlib import Path

    root = Path(json.load(sys.stdin)["attempt"])
    out = []
    for f in (root / "state").glob("*.jsonl"):
        with f.open() as stream:
            head = json.loads(next(stream, "{}"))
            if head.get("type") != "session" or head.get("parentSession"):
                continue
            for line in stream:
                x = json.loads(line)
                if x.get("customType") in ("abra.installed", "abra.http"):
                    out.append([x["customType"], x["data"]])
    print(json.dumps(out))


def installed(archive, entry):
    records = p.remote(audit_events, dict(attempt=archive["trace"]["path"]))
    (proof,) = [data for kind, data in records if kind == "abra.installed"]
    assert proof["verified"] and proof["level"] == "max"
    params = dict(entry.get("samplingParams", {}))
    params.update(params.pop("extra_body", {}))
    levels = {
        k: entry["thinkingLevelMap"].get(k)
        for k in ("off", "minimal", "low", "medium", "high", "xhigh", "max")
    }
    expected = dict(entry, input=["text", "image"], thinkingLevelMap=levels)
    if params:
        expected["samplingParams"] = params
    for k, v in expected.items():
        encoded = json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()
        assert proof["fields"].get(k) == sha(encoded), k
    statuses = [data["status"] for kind, data in records if kind == "abra.http"]
    assert statuses.count(200) >= 1
    return dict(installed=proof, http=statuses)


spec = HERE / "models.json"
model_id = None


def arguments(actions):
    global spec, model_id
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=actions)
    parser.add_argument("service")
    parser.add_argument("--models", type=Path, default=spec)
    parser.add_argument("--model")
    args = parser.parse_args()
    spec = args.models.resolve()
    model_id = args.model
    selection(args.service)
    return args.action, args.service


def selection(service):
    selected = model_id
    if selected is None:
        (entry,) = read(spec)["providers"][service]["models"]
        selected = entry["id"]
    return cfg.load(spec, service, selected)


def submit(folder, service):
    models, identity = selection(service)
    if (folder / "receipt.json").exists():
        assert read(folder / "receipt.json")["configuration"] == identity
        return h.status(folder)
    assert not p.active_runs()
    assert (
        p.source_git("ls-remote", "origin", "refs/heads/" + h.BRANCH).split()[0]
        == commit
    )
    profile = p.abra_json("profile", "--json")
    clear = {k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")}
    payload = read(OLD / "runs/kimi/receipt.json")["submission"]
    assert clear == payload["config"]["agentConfig"] and not profile.get("startupEnv")
    payload["commit"] = commit
    assert payload["concurrency"] == payload["samplesPerCase"] == 1
    for f in payload["cases"][0]["files"]:
        assert (
            sha(Path(f["src"]).read_bytes())
            == read(OLD / "verification.json")["files"][f["dest"]]
        )
    data = p.encoded(dict(payload, env=cfg.environment(models, service)))
    rid = str(uuid.uuid4())
    save(
        folder / "receipt.json",
        dict(
            run_id=rid,
            prepared_at=p.now(),
            commit=commit,
            profile_revision=profile["revision"],
            configuration=identity,
            service=service,
            endpoint_sha256=identity["endpoint_sha256"],
            model=identity["model"],
            submission={k: v for k, v in payload.items() if k != "env"},
            payload_sha256=sha(data),
        ),
        True,
    )
    print(rid, flush=True)
    m.Runner.send(folder, rid, data)


def verify(folder, service):
    rec, r, row, profile, entry, archive, extra, events = h.inspect_run(folder)
    models, identity = selection(service)
    assert rec["configuration"] == identity and rec["commit"] == commit
    assert r["status"] == "COMPLETED" and row["state"] == "completed"
    oci = p.image_identity(profile["image"])
    assert (oci["revision"], oci["architecture"], oci["os"]) == (
        commit,
        "amd64",
        "linux",
    )
    assert row["image"] == profile["image"]
    cfg.check_entry(identity, entry)
    agent = profile["agentConfig"]
    assert agent["model"]["baseUrl"] == models["providers"][service]["baseUrl"]
    for k, fields in rec["submission"]["config"]["agentConfig"].items():
        assert all((agent.get(k) or {}).get(n) is None for n in fields)
    assert extra["ready"] and extra["answer"].strip() == "718749"
    receipt = archive["receipt"]
    assert receipt["uid"] == 1001 and receipt["stop_reason"] == "stop"
    assert receipt["image_sha256s"] == [sha((OLD / "digits.png").read_bytes())]
    model = identity["model"]
    req = [x["data"] for x in events if x["kind"] == "abra.request"]
    resp = [x["data"] for x in events if x["kind"] == "abra.response"]
    assistant = [x for x in events if x["kind"] == "assistant"]
    assert len(req) == len(resp) == len(assistant) == 2
    assert assistant[0]["tools"] == ["bash"] and assistant[1]["stop"] == "stop"
    expected = dict(
        model=model["id"],
        max_tokens=model["maxTokens"],
        stream=True,
        **model.get("samplingParams", {}),
        **entry.get("samplingParams", {}).get("extra_body", {}),
    )
    effort = model["thinkingLevelMap"]["max"]
    if model["compat"].get("thinkingFormat") == "openrouter":
        expected["reasoning"] = dict(effort=effort)
    else:
        expected["reasoning_effort"] = effort
    for q, a, b in zip(req, resp, assistant):
        assert q["tools"] >= 1
        assert (
            q["params"].keys()
            & {"reasoning", "reasoning_effort", "extra_body", "max_completion_tokens"}
        ) == (expected.keys() & {"reasoning", "reasoning_effort"})
        for k, v in expected.items():
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            data = (
                v
                if isinstance(v, str)
                else json.dumps(v, separators=(",", ":"), ensure_ascii=False)
            )
            assert q["params"].get(k) == sha(data.encode()), k
        route = expected.get("provider", {})
        if route:
            assert (
                not route.get("service_tier")
                or a["service_tier"] == route["service_tier"]
            )
            assert not route.get("only") or a["provider"] in route["only"]
        if a["reasoning"]:
            assert a["reasoning"] == dict(reasoning_content=b["thinking_sha256"])
        else:
            assert not b["blocks"]
        assert a["total_tokens"] == b["usage"]["totalTokens"]
        assert a["completion_tokens"] == b["usage"]["output"]
        assert a["prompt_tokens"] == sum(
            b["usage"][k] for k in ("input", "cacheRead", "cacheWrite")
        )
    assert req[1]["replay"] == [resp[0]["reasoning"]] and resp[0]["reasoning"]
    path = folder / "verified.json"
    save(
        path,
        dict(
            passed=True,
            observed_at=read(path)["observed_at"] if path.exists() else p.now(),
            commit=commit,
            image=profile["image"],
            oci=oci,
            run_id=rec["run_id"],
            session_id=row["sessionId"],
            task_id=row["taskId"],
            receipt_sha256=sha((folder / "receipt.json").read_bytes()),
            **installed(archive, entry),
            answer_sha256=sha(extra["answer"].strip().encode()),
            events=events,
        ),
        True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    action, service = arguments(["submit", "status", "verify", "retry-ci"])
    folder = HERE / "validation" / commit[:8] / service
    p.account()
    if action == "retry-ci":
        with m.s.deep.locked("evaluation"):
            r = read(folder / "receipt.json")
            a = p.abra_json("status", r["run_id"], "--json")
            assert m.s.ci_rejection(dict(r, case_ids=["vision-tool"]), a)
            assert r["configuration"] == selection(service)[1] and r["commit"] == commit
            save(
                folder / "ci-rejection.json",
                dict(
                    run_id=r["run_id"],
                    code=a["failure"]["code"],
                    upstream=a["failure"]["refs"]["upstreamCode"],
                    model_calls=0,
                    cleanup="completed",
                ),
                True,
            )
            folder.rename(folder.with_name(service + "-ci-rejected"))
            submit(folder, service)
    elif action == "submit":
        with m.s.deep.locked("evaluation"):
            submit(folder, service)
    elif action == "verify":
        verify(folder, service)
    elif action == "status":
        h.status(folder)
