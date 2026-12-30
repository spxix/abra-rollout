"""Recheck synthetic acceptance on the original owner host. Persist only metadata and hashes."""

import base64, json, os, re, sys, tempfile
from pathlib import Path
from accept import HERE, read, require, freeze, abra, build
from backends import analysis_host, audit
from core import archive, grade
from core.files import encoded, sha
from core.quota import EXHAUSTED
import training
from training import occ_gate, reader, segments
from check import roundtrip


def inspect_case(out, case):
    root = out / case
    c = read(root / "config.json")
    (receipt,) = root.glob("runs/*/receipt.json")
    rec = read(receipt)
    rid = rec["run_id"]
    require(
        rec["owner"] == c["owner"]
        and rec["commit"] == c["commit"]
        and rec["harness"] == c["harness"]
    )
    meta = rec["inputs"][case]
    spec = read(root / "inputs/task_spec.json")
    status = abra.cli("status", rid, "--json")
    require(status["status"] == "COMPLETED")
    (item,) = status["result"]
    require(item["id"] == case and item["state"] == "completed")
    profile = archive.profile_for(rid)
    require(
        item["image"]
        == profile["image"]
        == rec["image"]
        == build.verified(out, c["commit"], "abralite")
    )
    require(item["revision"] == profile["revision"])
    identity = {k: item.get(k) for k in ("sessionId", "taskId", "executionId")}
    (a,) = archive.fetch(
        [
            dict(
                root=analysis_host.sessions(c),
                spec=spec,
                files=meta["files"],
                index_only=True,
                quota_pattern=EXHAUSTED,
                **identity,
            )
        ]
    )
    if a.get("quota_exhausted") or a.get("payment_required"):
        archive.stop_session(
            root,
            rid,
            item["sessionId"],
            grade.quota(c),
            payment=not a.get("quota_exhausted"),
        )
        raise ValueError("quota")
    require("collection_error" not in a and "trace_error" not in a)
    r = a["receipt"]
    src = a["source"]
    require(src["verified"] and a["ready_matches"] and not a["ready_conflict"])
    allowed = spec.get("tools", ["read", "bash", "edit", "write"])
    model = abra.entry(c, {}, case, tools=bool(allowed))
    (installed,) = [
        m for m in profile["agentConfig"]["harnessSettings"]["models"] if m["id"] == model["id"]
    ]
    require(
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
    opts = c["lite_defaults"] | c.get("lite_settings", {})
    for k in ("contextWindow", "maxTokens"):
        require(r["runtime"][k] == opts[k])
        model[k] = opts[k]
    require(
        r["compaction"]["reserveTokens"] == opts["reserveTokens"] and r["compaction"]["enabled"]
    )
    url = profile["agentConfig"]["model"]["baseUrl"]
    require(sha(url.rstrip("/").encode()) == rec["endpoint_sha256"])
    audit.audit(
        a,
        spec,
        meta["files"],
        profile,
        model,
        url,
        meta["clear"],
        allowed,
        abra.resources(c, case),
    )
    require(
        r["stop_reason"] == "stop"
        and r["runtime"]["spill"] == bool(allowed)
        and r["runtime"]["memory"] == (case in ("isolation", "context"))
    )
    expected = {
        "local": '["21", "42"]',
        "isolation": "pear-628",
        "context": "orchard-479",
        "spill": "20000",
    }
    evidence = dict(
        exact_answer=a["answer_sha256"] == sha(expected[case].encode()),
        inputs_sha256=sha(encoded(meta["files"])),
        payload_sha256=rec["payload_sha256"],
        run=rid,
        **identity,
        commit=c["commit"],
        image=c["image"],
        revision=item["revision"],
        runtime=r["runtime"],
        reserveTokens=r["compaction"]["reserveTokens"],
        stop=r["stop_reason"],
        source_sha256=sha(encoded(src)),
        answer_sha256=a["answer_sha256"],
        http_attempts=len(a["http_attempts"]),
        tools=r["active_tools"],
        compactions=src["compactions"],
    )
    if case == "local":
        require(len(a["assistants"]) == 2 and not a["tool_events"])
    else:
        if "solve_user" in spec:
            require(r["context_identity"] == spec["solve_user"] == r["solve_user"])
            evidence.update(context_identity=r["context_identity"], outer_uid=r["uid"])
        require(
            r["context_verified"]
            and r["kill_ok"]
            and r["post_verify_status"] == "passed_transport"
            and r["command_exit"] == 0
        )
        require(
            set(a["files"]) == {"verdict"} and base64.b64decode(a["files"]["verdict"]) == b"passed"
        )
        require(
            r["verifier_files"] == {"verdict": sha(b"passed")}
            and r["answer_finished_ms"] <= r["export_finished_ms"] <= r["kill_started_ms"]
        )
        evidence.update(
            sandbox=r["sandbox_id"],
            bind_source_remapped=r["bind_source_remapped"],
            solve_user=r["solve_user"],
            verify_user=r["verify_user"],
            inner_image=r["image"],
            archive_verified=r["archive_verified"],
            kill_ok=True,
            verdict_sha256=sha(b"passed"),
            context_verified=True,
        )
    (measure,) = training.run([src])
    if "error" in measure:
        raise ValueError((measure["error"], measure["lines"]))
    require(measure["trace"]["lite"] == 1)
    h = measure["projection_sha256"]
    (proof,) = training.run(
        [dict(measure, source=src, source_sha256=sha(encoded(src)))], verify=True
    )
    require(
        proof.get("tokens") == measure["k3"]["full_tokens"]
        and proof.get("labels") == measure["k3"]["supervision_tokens"]
    )
    ((_, data),) = occ_gate.remote_project([(h, src)])
    require(data["ok"])
    parts, tools = data["parts"], data["tools"]
    whole = occ_gate._whole_from_parts(parts)
    require(reader.fingerprint([whole, tools]) == h)
    require(whole[0]["role"] == "system")
    prompt = whole[0]["content"]
    calls = [call["function"] for m in whole for call in m.get("tool_calls", [])]

    def check_page(path, line, text):
        matches = [
            call["id"]
            for m in whole
            for call in m.get("tool_calls", [])
            if call["function"]["name"] == "read"
            and path in call["function"]["arguments"]["path"]
            and call["function"]["arguments"].get("offset") == line
            and call["function"]["arguments"].get("limit") == 1
        ]
        require(
            any(
                m["role"] == "tool"
                and m["tool_call_id"] in matches
                and str(m["content"]).splitlines()[0] == text
                for m in whole
            )
        )

    if "system_prompt_sha256" in spec:
        system = (root / "inputs/system_prompt.md").read_text()
        require(sha(system.encode()) == spec["system_prompt_sha256"])
        if not r["runtime"]["memory"]:
            require(prompt == system)
        else:
            require(prompt.startswith(system + "\n\n## Session Working Memory"))
    else:
        require(case == "isolation" and prompt.startswith("You are an expert coding assistant"))
        require("<docs>" not in prompt and "PI_*" not in prompt)
        if "tools" not in spec:
            require(prompt.startswith("You are an expert coding assistant."))
            require("operating inside pi" not in prompt and "coding agent harness" not in prompt)
            require({call["name"] for call in calls} == set(allowed))
            check_page("/tmp/paged", 3, "page-628")
            evidence.update(default_tools=True, unbranded=True, paged_offset=3, paged_min_mib=65)
        require(prompt.count("## Session Working Memory") == 1)
        bash = next(t["function"] for t in tools if t["function"]["name"] == "bash")
        timeout = bash["parameters"]["properties"]["timeout"]["description"]
        require(all(s in timeout for s in ("600 seconds", "shorter or longer", "deadline")))
        require(any(c["name"] == "bash" and c["arguments"].get("timeout") == 60 for c in calls))
        previews = [
            str(m["content"])
            for m in whole
            if m["role"] == "tool" and m["name"] == "read" and "60000 bytes" in str(m["content"])
        ]
        require(len(previews) == 1 and "Continue reading at offset 1" not in previews[0])
        require("Use bash to inspect smaller slices" in previews[0])
        evidence.update(
            pi_prompt=True, bash_default_s=600, bash_override_s=60, long_line_bytes=60000
        )
    require({x["function"]["name"] for x in tools} == set(allowed))
    if case == "spill":
        check_page("/spill/", 20000, "20000")
        evidence.update(spill_only=True, paged_offset=20000)
    if r["runtime"]["memory"]:
        index = re.search(r"`(/workspace/work/\.abra-[^`]+/memory)/INDEX.md`", whole[0]["content"])
        require(index)
        evidence["memory_sha256"] = sha(index[1].encode())
        require(
            not any(
                expected["context" if case == "isolation" else "isolation"] in str(m["content"])
                for m in whole
            )
        )
    info = dict(
        source={"id": h},
        item=case,
        question=case,
        batch="task36",
        policy=occ_gate.STRUCTURAL_VERSION,
        stop="stop",
        compact=len(data["cuts"]),
        turns=measure["trace"]["turns"],
        tool_errors=sum(data["flags"]),
    )
    gated = occ_gate._validate_projected(whole, tools, parts, info=info)
    if gated["ok"]:
        with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
            roundtrip(
                dict(gated, info=info, events=(data["flags"], data["cuts"])),
                Path(folder),
                whole,
                tools,
                parts,
            )
    else:
        require(
            case == "context" and set(gated["errors"]) == {"conversation_not_ending_on_assistant"}
        )
    if case == "context":
        require(src["compactions"] and len(parts) > 1)
        require(
            any(
                m.get("role") == "tool"
                and m["name"] == "read"
                and "orchard-479" in str(m["content"])
                for m in parts[-1][0]
            )
        )
        pinned = re.compile(r"<pinned-memory-index [^>]*>\s*orchard-479\s*</pinned-memory-index>")
        require(
            any(
                pinned.search(b.get("text", ""))
                for m in parts[-1][0]
                if m["role"] == "user"
                for b in segments.blocks(m)
            )
        )
        require(any("/spill/" in str(m["content"]) for m in whole if m["role"] == "tool"))
        require(
            any(
                "sha256sum -c" in call["function"]["arguments"].get("command", "")
                for m in whole[data["cuts"][-1] :]
                for call in m.get("tool_calls", [])
            )
        )
        evidence.update(pinned_memory=True)
    if case in ("context", "spill"):
        spill = b"".join(b"%d\n" % n for n in range(1, 20001))
        evidence.update(spill_bytes=len(spill), spill_sha256=sha(spill))
    targets = sum(
        m["role"] == "assistant" and not m.get("mask")
        for row in map(json.loads, gated["raw"].splitlines())
        for m in row["messages"]
    )
    require(targets == measure["trace"]["turns"])
    evidence.update(
        projection=h,
        targets=targets,
        trace=measure["trace"],
        k3_readback=proof,
        occ=dict(
            ok=gated["ok"],
            segments=len(parts),
            errors=gated["errors"],
            sha256=sha(gated["raw"]),
        ),
    )
    freeze(root / "evidence.json", evidence)
    require(evidence["exact_answer"])
    print(
        case,
        rid,
        measure["trace"]["requests"],
        "requests",
        len(parts),
        "segments",
        gated["errors"],
    )


if __name__ == "__main__":
    os.umask(0o077)
    for case in sys.argv[2:]:
        inspect_case(HERE / sys.argv[1][:10], case)
