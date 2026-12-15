"""Check a failed subprocess separately from a pytest collection or runner error."""

import inspect
import json
import re
import shlex

from backends import analysis_host
from backends.abra import require
from core.errors import InconclusiveVerifier
from core.files import sha, read
from core import grade


def trace_edits(reader, record):
    source, _ = reader.source_rows(record["source"])
    targets = record["targets"]
    calls = {}
    result = [[] for _ in targets]
    t = 0
    for row in source:
        msg = row.get("message") or {}
        if msg.get("role") == "assistant":
            t += 1
            for part in msg["content"]:
                if part["type"] == "toolCall" and part["name"] in ("write", "edit"):
                    path = part["arguments"].get("path", "")
                    h = reader.digest(path.encode())
                    if h in targets:
                        calls[part["id"]] = targets.index(h), part["name"], t
        if msg.get("role") == "toolResult" and msg.get("isError") is False:
            if msg["toolCallId"] in calls:
                index, kind, turn = calls[msg["toolCallId"]]
                result[index].append([kind, turn])
    return dict(operations=result)


def traceback_targets(log, cwd=None):
    # Only a single failed assertion in a completed pytest run, with a nested
    # unittest traceback from the subprocess under test, can reach this branch.
    summary = re.findall(rb"(?m)^[= ]*1 failed, ([1-9][0-9]*) passed\b", log)
    collected = re.findall(rb"(?m)^collected ([0-9]+) items\b", log)
    require(
        len(summary) == len(collected) == 1 and int(collected[0]) >= 1 + int(summary[0])
    )
    require(
        int(collected[0]) == 1 + int(summary[0]) or b"stopping after 1 failure" in log
    )
    require(
        not re.search(
            rb"(?i)ERROR collecting|command not found|errors? during collection", log
        )
    )
    require(len(re.findall(rb"(?m)^E\s+AssertionError\b", log)) == 1)
    require(
        len(re.findall(rb"(?m)^E\s+(?:ImportError|ModuleNotFoundError)\b", log)) == 2
    )
    require(
        re.search(rb"assert\s+\w+\.returncode\s*==\s*0", log)
        and b"CompletedProcess" in log
        and b"unittest" in log
    )
    first = log.index(b"AssertionError")
    middle = log.index(b"ImportError: Failed to import test module", first)
    last = log.index(b"ModuleNotFoundError: No module named", middle)
    paths = re.findall(rb'File "(/[^"\r\n]+\.py)"', log[middle:last])
    if len(paths) == 1 and paths[0].endswith(b"/unittest/loader.py"):
        # An absolute filename outside the working directory can be treated
        # as a module name. The loader fails before running the submitted file.
        name = log[middle:last].splitlines()[0].split(b"module: ")[-1].strip()
        require(
            cwd == "/app"
            and re.fullmatch(rb"/home/(?:[\w-]+/)*[\w-]+", name)
            and b"(unittest.loader._FailedTest)" in log
            and log[last:].startswith(
                b"ModuleNotFoundError: No module named '" + name + b"'"
            )
            and b"CompletedProcess(args=['python3', '-m', 'unittest', '"
            + name
            + b".py'], returncode=1"
            in log
        )
        return [sha(name + b".py")]
    require(len(paths) == 3 and paths[0].endswith(b"/unittest/loader.py"))
    require(
        len(set(paths)) == 3
        and not any(p.startswith((b"/tests/", b"/usr/", b"/logs/")) for p in paths[1:])
    )
    return [sha(path) for path in paths[1:]]


def failed_subprocess(batch, s):
    import training

    incident = read(batch / "quarantine" / s.path / "incident.json")
    require(
        incident["sample"] == vars(s)
        and incident["incident"]["stage"] == "grade"
        and s.dataset == "tmax"
    )
    proof = read(batch / s.path / "answer.json")["artifacts"]
    a, files = grade.original(batch, s, proof, "answer")
    require(a["receipt"]["command_exit"] == 0 and not a["receipt"]["verifier_issues"])
    require(
        files["reward.txt"].strip() == b"0"
        and a["ready_matches"]
        and proof["platform"] == "completed"
    )
    targets = traceback_targets(files["test.log"], a["receipt"].get("task_cwd"))
    boot = (
        inspect.getsource(trace_edits)
        + "\n"
        + training.BOOT.replace(
            "output=post_scan.inspect(reader,item)", "output=trace_edits(reader,item)"
        )
    )
    result = json.loads(
        analysis_host.ssh(
            "umask 077; python3 -B -c " + shlex.quote(boot),
            json.dumps(
                dict(
                    bundle=training.bundle(screen=True),
                    screen=True,
                    jobs=[dict(source=proof["source"], targets=targets)],
                )
            ).encode(),
            timeout=120,
        )
    )
    if len(targets) == 1:
        (test,) = result["operations"]
        require(any(k == "write" for k, _ in test))
        raise InconclusiveVerifier("test_collection_error")
    test, program = result["operations"]
    require(any(k == "write" for k, _ in test) and program)
    return dict(
        origin="independent_replay",
        score=0,
        label="fail",
        failure="submitted_subprocess",
        log_sha256=sha(files["test.log"]),
        test_edits=test,
        program_edits=program,
    )
