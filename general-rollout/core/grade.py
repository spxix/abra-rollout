import json, subprocess, sys
from backends.abra import require, provider
from backends.cloud import cloud
from benchmarks import adapter
from .archive import material, packet, inputs as input_folder
from .files import declared, encoded, freeze, read, sha, write
from .ledger import record_score
from .prepare import BASE, ENVS, SOURCES
from .quota import Quota


def quota(config):
    return Quota(
        BASE.parent / ".private/evaluation-quota", config["quota"], provider(config)
    )


def original(root, s, proof, kind):
    dest = packet(root, s, kind) / proof["identity"]["run"]
    raw = (dest / "archive.json").read_bytes()
    require(sha(raw) == proof["archive_sha256"])
    files = {k: (dest / "files" / k).read_bytes() for k in proof["files"]}
    require(all(sha(v) == proof["files"][k] for k, v in files.items()))
    archived = json.loads(raw)
    if "source" in proof:
        from .archive import read_source

        archived["answer"] = read_source(root, s, proof, archived)
    return archived, files


def incomplete_reason(a):
    # The outer harness freezes the last model stop before adding any step-limit
    # error message. The requested output budget is independent of termination.
    r = a["receipt"]
    finishes = [v.get("finish_reason") for k, v in a["wire"] if k == "abra.response"]
    final_assistant = a["assistants"][-1].get("stopReason") if a["assistants"] else None
    if {"length", "max_tokens"}.intersection(
        (r["stop_reason"], final_assistant, finishes[-1] if finishes else None)
    ):
        return "length"
    if r.get("budget_exhausted") and r["stop_reason"] not in ("stop", "end_turn"):
        require(
            r["stop_reason"] in ("toolUse", "tool_use", "aborted", "cancelled", "error")
        )
        require(not a.get("ready_conflict"))
        return "timeout"
    # The three capped adapters submit by final message. Their automatic state
    # exports and ordinary tool requests never stand in for that submission.
    if r.get("step_limit_reached") and r["stop_reason"] in ("toolUse", "tool_use"):
        require(r["steps"] == r["max_steps"] and r["steps"] > 0)
        require(not a.get("ready_conflict"))
        return "step_limit"
    return None


def stop(a, *, require_complete=False):
    finishes = [v.get("finish_reason") for k, v in a["wire"] if k == "abra.response"]
    complete = ("stop", "end_turn", "length", "max_tokens")
    r = a["receipt"]
    require(type(require_complete) is bool)
    if a["answer"].strip():
        require(not a.get("ready_conflict"))
    if require_complete:
        reason = incomplete_reason(a)
        if reason:
            return reason
    if finishes and finishes[-1] == "content_filter":
        require(not a["answer"].strip() and r["stop_reason"] == "error")
        return "content_filter"
    stationary = r.get("required_artifact") and (
        r.get("export_ok") or r.get("recovery")
    )
    stationary = stationary or bool(r.get("post_verify_sha256") or r.get("exports"))
    if r.get("step_limit_reached") and r["stop_reason"] in ("toolUse", "tool_use"):
        require(r["steps"] == r["max_steps"] and r["steps"] > 0)
        require(not a.get("ready_conflict"))
        return "step_limit" if not stationary and not a["answer"].strip() else None
    if not stationary and not r.get("budget_exhausted"):
        require(
            r["stop_reason"] in complete
            and a["assistants"]
            and a["assistants"][-1]["stopReason"] in complete
        )
    elif r["stop_reason"] not in (
        *complete,
        "error",
        "aborted",
        "toolUse",
        "tool_use",
        "cancelled",
    ):
        raise ValueError("unresolved termination")
    return None


def metric(result, unit, binary_full_credit):
    if unit not in binary_full_credit:
        return result
    value = result["score"]
    require(type(value) in (int, float) and 0 <= value <= 1)
    return dict(result, raw_score=value, score=int(value == 1))


def verification(root, s, meta, mod, ref, a, files):
    from .transport import pack_verification_files

    data, v, timeout = mod.verify_input(SOURCES, s.case, ref, a, files)
    if s.dataset == "deepcoder" and "input.json" in data:
        bound = (
            read(root / "config.json")
            .get("scoring", {})
            .get("deepcoder_compress_above")
        )
        if bound is not None:
            require(type(bound) is int and bound > 0)
            if len(data["input.json"]) > bound:
                data, v, timeout = mod.packed(data, v, timeout)
    data, v = pack_verification_files(data, v)
    spec = read(input_folder(root, s, "answer", meta["backend"]) / "task_spec.json")
    if hasattr(mod, "verification_env"):
        spec = dict(
            mod.verification_env(SOURCES, s.case, ref), instance_id=spec["instance_id"]
        )
    elif spec["execution_env"] == "dind":
        spec["allow_internet"] = getattr(mod, "verify_internet", False)
    # A fresh verifier reconstructs its own test baseline. The solve-only
    # initialization can intentionally hide files required during grading.
    spec.pop("pre_solve", None)
    spec.pop("patch_export", None)
    prompt = b"Verify the frozen patch locally."
    spec.update(
        mode="verify",
        tools=[],
        timeout_sec=timeout,
        verification=v,
        prompt_sha256=sha(prompt),
    )
    dest = packet(root, s, "verify") / "inputs"
    require(
        set(data) == set(v["files"])
        and not set(data) & {"instruction.md", "task_spec.json"}
    )
    inputs = data | {"instruction.md": prompt, "task_spec.json": encoded(spec)}
    hashes = {name: sha(raw) for name, raw in inputs.items()}
    for name, raw in inputs.items():
        require((dest / name).parent == dest and (dest / name).resolve() == dest / name)
        write(dest / name, raw)
    declared(dest, hashes)
    proof = root / s.path / "verification.json"
    if spec["execution_env"] == "fc":
        info = cloud(
            "verify",
            root,
            sample=str(s.path),
            private=str(dest),
            tid=spec["template_id"],
        )
        folder = dest.parent / "verified"
        raw = {k: (folder / k).read_bytes() for k in info["hashes"]}
        require(all(sha(v) == info["hashes"][k] for k, v in raw.items()))
        issues = info["issues"]
        freeze(proof, info)
    else:
        if not proof.exists():
            freeze(
                root / s.path / "verify-ready.json",
                hashes,
            )
            return None
        archive, raw = original(root, s, read(proof), "verify")
        issues = archive["receipt"]["verifier_issues"]
    if hasattr(mod, "verified_with_reference"):
        return mod.verified_with_reference(raw, files, issues, ref)
    return mod.verified(raw, files, issues)


def evaluate(root, s, meta, *, verify, replay_judge=None, scoring=None):
    proof = read(root / s.path / "answer.json")["artifacts"]
    a, files = original(root, s, proof, "answer")
    raw = (material(root, s) / "reference.json").read_bytes()
    require(sha(raw) == meta["reference"])
    ref = json.loads(raw)
    mod, lock, _ = adapter(s.dataset)
    if hasattr(mod, "observations"):
        ref = mod.observations(ref, a)
    if s.dataset == "dr_tulu2" and not mod.enabled(ref.get("split")):
        raise ValueError("inactive DR subset")
    if scoring is None:
        scoring = read(root / "config.json").get("scoring", {})
    strict = scoring.get("require_complete", False)
    reason = stop(a, require_complete=strict)
    incomplete = strict and reason in ("length", "step_limit", "timeout")
    if not reason and hasattr(mod, "clean_answer"):
        a = dict(a, answer=mod.clean_answer(a["answer"]))
        if not a["answer"].strip():
            reason = "empty"
    if (
        s.dataset == "arena"
        and scoring.get("arena_refusal_zero")
        and reason in (None, "empty")
    ):
        return mod.training_score(a["answer"])
    if reason:
        result = dict.fromkeys(getattr(mod, "metrics", {"score": ()}), 0) | dict(
            label=reason
        )
    elif hasattr(mod, "verification"):
        result = verify(root, s, meta, mod, ref, a, files)
    elif getattr(mod, "interpreter", None):
        proc = subprocess.run(
            [ENVS / mod.interpreter, "-B", "-m", "core.grade"],
            cwd=BASE,
            input=encoded(
                [
                    s.dataset,
                    ref,
                    str(packet(root, s, "answer") / proof["identity"]["run"] / "files"),
                    proof["files"],
                ]
            ),
            capture_output=True,
            timeout=180,
        )
        require(proc.returncode == 0)
        result = json.loads(proc.stdout)
    elif meta["backend"] != "local" and not hasattr(mod, "judge_payload"):
        result = mod.grade(ref, a, files, src=SOURCES, lock=lock)
    elif not a["answer"].strip():
        result = dict(score=0, label="empty")
    elif s.dataset == "nemotron_if" and replay_judge is not None:
        from benchmarks._gym import match_original, paragraph_domain

        if paragraph_domain(ref):
            first = read(root / s.path / "score.json")
            require(
                first["sample"] == vars(s)
                and first["answer_sha256"]
                == sha((root / s.path / "answer.json").read_bytes())
            )
            values = mod.score_answer(
                SOURCES, lock, ref, a["answer"], enumerate_paragraphs=True
            )
            result = match_original(values, first["result"])
        else:
            result = mod.score_answer(SOURCES, lock, ref, a["answer"])
    elif hasattr(mod, "score_answer"):
        result = mod.score_answer(SOURCES, lock, ref, a["answer"])
    elif replay_judge is not None:
        result = replay_judge(root, s, ref, a["answer"])
    else:
        cfg = read(root / "schedule.json")["judge"]
        result = routed_judge(
            material(root, s) / s.path.name / "judge",
            s,
            ref,
            a["answer"],
            cfg,
            proof,
            root.parent / "judge-slots" if "shared_workers" in cfg else None,
        )
    if incomplete:
        return dict(result, incomplete=reason, training_eligible=False)
    if result is not None:
        unit = ref["kind"] if s.dataset == "vqa" else s.dataset
        return metric(result, unit, scoring.get("binary_full_credit", []))
    return result


def routed_judge(folder, s, ref, answer, cfg, proof, pool, *, archived=False):
    from contextlib import nullcontext
    from benchmarks._llm_judge import judge
    from .judge_slots import slot

    with slot(pool, cfg, archived) if pool else nullcontext(provider(cfg)) as route:
        q = quota(cfg)
        return judge(
            folder,
            s.dataset,
            ref,
            answer,
            cfg["model"],
            dict(
                route,
                identity_error=(lambda: freeze(pool / "identity-error", True))
                if pool
                else None,
                stream_recovery=True,
                auth_failure=q.auth_failure,
                audit=dict(
                    service=cfg["service"],
                    **{k: proof["identity"][k] for k in ("run", "session", "task")},
                ),
            ),
            q.paused,
            lambda: q.stop(proof["identity"]["run"], "judge"),
        )


def grade(root, s, meta):
    result = evaluate(root, s, meta, verify=verification)
    if result is not None:
        # Publisher validation messages can echo a private schema or model output.
        if result.get("error_message"):
            details = encoded(result["error_message"])
            freeze(
                material(root, s) / s.path.name / "validation-error.json",
                result["error_message"],
            )
            result = dict(result, error_message_sha256=sha(details))
            del result["error_message"]
        record_score(root, s, result)


if __name__ == "__main__":
    import contextlib, io
    from pathlib import Path

    name, ref, folder, hashes = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        mod, lock, _ = adapter(name)
        mod.load(SOURCES, lock)
        files = {k: (Path(folder) / k).read_bytes() for k in hashes}
        require(all(sha(v) == hashes[k] for k, v in files.items()))
        result = mod.grade(ref, None, files)
    print(json.dumps(result))
