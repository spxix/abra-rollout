"""Use the pinned publisher renderer and the report produced by its grader."""

import importlib.util, json, re, tomllib
from .._closed import LOCAL, raw_path, digest
from .._harbor import image, material, output, selected
from core.errors import InconclusiveVerifier

backend = "dind"
dependencies = ("_closed.py", "_harbor.py")


def publisher(lock):
    root = LOCAL / "upstream/SWE-rebench-V2/lib/harbor_tasks"
    for name, h in lock["code"].items():
        if digest(root / name) != h:
            raise ValueError("renderer mismatch")
    spec = importlib.util.spec_from_file_location(
        "harbor_task_files", root / "task_files.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def source(row, lock):
    import pyarrow.parquet as pq

    path = raw_path(row["source"])
    if digest(path) != lock["shards"][path.name]:
        raise ValueError("source mismatch")
    i = row["row"]
    for batch in pq.ParquetFile(path).iter_batches(batch_size=32):
        if i < len(batch):
            r = batch.slice(i, 1).to_pylist()[0]
            if (r["instance_id"], r["problem_statement"], r["image_name"]) != (
                row["id"],
                row["prompt"],
                row["image"],
            ):
                raise ValueError("row mismatch")
            return r
        i -= len(batch)
    raise ValueError("missing source row")


def prepare(src, lock, wanted=None):
    mod = publisher(lock)
    for row in selected(lock, wanted):
        r = source(row, lock)
        cfg = tomllib.loads(mod.task_toml(r))
        tests = {k: v.encode() for k, v in mod.verifier_files(r).items()}
        outputs = {
            k: output(k) for k in ("reward.txt", "report.json", "test_results.json")
        }
        for k in ("test_output.log", "test_patch_apply.log"):
            outputs[k] = output(k, False, True)
        yield (
            row["id"],
            material(row, cfg, tests, outputs, json.loads(mod.config_json(r)), allow_internet=False),
        )


def publisher_verdict(ref, files):
    # test.sh initializes reward to zero even when patching or launching the
    # grader fails. Only the completed official report can establish a verdict.
    if not {"reward.txt", "report.json", "test_results.json"} <= files.keys():
        if re.search(rb"(?i)patch (?:does not apply|failed)|error: corrupt patch", files.get("test_patch_apply.log", b"")):
            raise InconclusiveVerifier("test_patch_conflict")
        raise InconclusiveVerifier("missing_official_files")
    report = json.loads(files["report.json"])
    tests = json.loads(files["test_results.json"])
    if not isinstance(tests, dict) or not all(isinstance(names, list) for names in tests.values()):
        raise InconclusiveVerifier("invalid_test_results")
    counts = {key: len(names) for key, names in tests.items()}
    log = files.get("test_output.log", b"")
    # Go may fail during compilation of the publisher tests before emitting
    # any test events when the proposed implementation lacks the tested API.
    missing_api = (
        report.get("log_parser") == "parse_log_gotest"
        and b"[build failed]" in log
        and bool(
            re.search(
                rb"(?m)^[^\n:]+_test\.go:\d+:\d+: (?:"
                rb"\S+ undefined \(type .+ has no field or method \S+\)"
                rb"|undefined: [A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?\r?$)",
                log,
            )
        )
    )
    # Cargo records compilation failures as one ERROR. Distinguish compiler
    # diagnostics in the tested code from setup failures such as dependency downloads.
    cargo_compile = (
        report.get("log_parser") == "parse_log_cargo"
        and b"could not compile" in log
        and re.search(rb"error\[E[0-9]{4}\]", log) is not None
    )
    ran = counts.get("PASSED", 0) + counts.get("FAILED", 0)
    if counts != report["parsed_counts"]:
        raise InconclusiveVerifier("inconsistent_test_counts")
    if not (ran or missing_api or cargo_compile):
        raise InconclusiveVerifier("no_test_execution")
    outcomes = []
    for key in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        got = report[key.lower()]
        if set(got) != set(ref[key]) or any(type(v) != bool for v in got.values()):
            raise InconclusiveVerifier("test_target_mismatch")
        outcomes.extend(got.values())
    resolved = report["resolved"]
    if (
        (not ran and any(outcomes))
        or not outcomes
        or resolved is not all(outcomes)
        or files["reward.txt"].strip() != str(int(resolved)).encode()
    ):
        raise InconclusiveVerifier("inconsistent_publisher_verdict")
    return dict(
        score=int(resolved),
        label="resolved" if resolved else "unresolved",
        parsed_counts=counts,
        **(
            {"failure": "missing_go_api" if missing_api else "cargo_compile"}
            if not ran
            else {}
        ),
    )


def grade(ref, a, files, *, src, lock):
    try:
        return publisher_verdict(ref, files)
    except InconclusiveVerifier:
        raise
    except (KeyError, UnicodeError, json.JSONDecodeError, AttributeError, TypeError):
        raise InconclusiveVerifier("malformed_publisher_evidence") from None


def verifier_observation(ref, receipt, files):
    """An in-place test has its own verdict even when the answer is truncated."""
    try:
        result = grade(ref, {}, files, src=None, lock=None)
    except InconclusiveVerifier as exc:
        score, failure = None, exc.tag
    else:
        score = result["score"]
        failure = result.get("failure") or ("failed_tests" if score == 0 else None)
    return dict(network=receipt.get("network"), score=score, failure=failure,
                transport=receipt.get("post_verify_status"), exit=receipt.get("command_exit"))
