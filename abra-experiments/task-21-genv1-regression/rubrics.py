"""Break down the published assertion and test results on the exact archived artifacts."""

import contextlib
import io
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO / "general-rollout"))
from benchmarks import adapter
from core.files import encoded, read, sha


def ensure(ok):
    if not ok:
        raise ValueError("invalid replay binding")


def automation():
    os.environ["AUTOMATIONBENCH_STRICT_ASSERTIONS"] = "1"
    os.environ.pop("AUTOMATIONBENCH_DEBUG_ASSERTIONS", None)
    params = json.load(sys.stdin)
    mod, lock, _ = adapter("automation")
    mod.load(REPO / ".data/raw/general-rollout", lock)
    from automationbench.rubric import partial_credit, task_completed_correctly
    from automationbench.rubric.registry import AssertionRegistry
    from automationbench.schema.world import WorldState

    result = []
    for item in params:
        raw = Path(item["artifact"]).read_bytes()
        ref = Path(item["reference"]).read_bytes()
        ensure(sha(raw) == item["artifact_hash"] and sha(ref) == item["reference_hash"])
        task = json.loads(ref)
        checks = task["checks"]
        world = WorldState.model_validate_json(raw)
        initial = task["initial"]
        ensure(checks and world.meta.allowed_services == initial["allowed_services"])
        state = {
            "info": {"assertions": checks},
            "initial_state": initial["initial_state"],
            "world": world,
        }
        partial = partial_credit(state)
        score = int(task_completed_correctly(state))
        ensure(score == int(partial == 1))
        obs = state["_assertion_results"]
        fail = [a["type"] for a in obs if not a["excluded"] and not a["passed"]]
        ensure(all(re.fullmatch("[a-zA-Z0-9_.-]{1,110}", k) for k in fail))
        result.append(
            {
                "score": score,
                "partial": partial,
                "n": sum(not a["excluded"] for a in obs),
                "broken_guards": sum(AssertionRegistry.is_negative(x) for x in fail),
                "failed": fail,
            }
        )
    return result


def automation_driver(lanes, data):
    import subprocess

    from core.prepare import ENVS
    from evidence import CACHE, MAIN, archive, folder, sample_key, samples, save

    records = []
    params = []
    folders = {l: folder(l) for l in lanes}
    for s, meta in samples().items():
        if s.dataset != "automation":
            continue
        k = sample_key(s)
        for l in lanes:
            r = data[l][k]
            folder_ = folders[l][s]
            proof = read(folder_ / s.path / "answer.json")
            ensure(proof["identity"] == r["identity"])
            file = (
                archive.packet(folder_, s, "answer")
                / r["identity"]["run"]
                / "files/world_state.json"
            )
            records.append((k, l))
            params.append(
                {
                    "artifact": str(file),
                    "artifact_hash": proof["artifacts"]["files"]["world_state.json"],
                    "reference": str(archive.material(MAIN, s) / "reference.json"),
                    "reference_hash": meta["reference"],
                }
            )
    p = subprocess.run(
        [ENVS / "automation-env/bin/python", "-I", "-B", Path(__file__), "--worker"],
        input=encoded(params),
        capture_output=True,
        check=False,
        timeout=600,
    )
    if p.returncode:
        raise ValueError("automation interpreter", p.returncode)
    out = {}
    for (k, l), r in zip(records, json.loads(p.stdout), strict=True):
        q = data[l][k]
        ensure(
            q["score"]
            == int(r["score"] and q["label"] not in ("length", "step_limit", "timeout"))
        )
        out.setdefault(k, {})[l] = r
    save(CACHE / "probes/automation.json", out)
    print("automation", len(out), len(records))


def patch_size(patch):
    changes = Counter()
    part = "src"
    for line in patch.splitlines():
        if line.startswith(b"diff --git "):
            path = line.split(b" b/")[-1].lower()
            part = (
                "test"
                if re.search(
                    rb"(^|[/_.-])(?:specs?|__tests__|tests?|testdata)(?:[/_.-]|$)", path
                )
                else "src"
            )
            changes[part + "_files"] += 1
        if line.startswith((b"+", b"-")) and not line.startswith((b"+++", b"---")):
            what = "_plus" if line[0] == 43 else "_minus"
            changes[part + what] += 1
            if (
                part == "test"
                and what == "_minus"
                and re.search(rb"(?i)assert|expect|should|equal|check|\btest", line)
            ):
                changes["test_removed_check"] += 1
    return changes


def repr_checks(patch):
    """Static scope probe on added test lines. Do not instantiate or run any generated code."""
    import ast
    import datetime
    from textwrap import dedent

    def call(n, f):
        return (
            isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == f
        )

    checks = []
    for file in patch.decode(errors="ignore").split("diff --git ")[1:]:
        lines = file.splitlines()
        if not re.search(
            r"(?i)(^|[/_.-])(tests?|specs?|__tests__|testdata)([/_.-]|$)", lines[0]
        ):
            continue
        added = "\n".join(
            z[1:] for z in lines if z.startswith("+") and not z.startswith("+++")
        )
        if "eval(" not in added:
            continue
        try:
            tree = ast.parse(dedent(added))
        except (SyntaxError, ValueError):
            raise ValueError("unparseable test addition") from None
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("test"):
                continue
            nodes = list(ast.walk(fn))
            bindings = {
                t.id: a.value
                for a in nodes
                if isinstance(a, ast.Assign)
                for t in a.targets
                if isinstance(t, ast.Name)
            }
            for n in nodes:
                if not call(n, "eval") or not n.args:
                    continue
                first = n.args[0]
                value = bindings.get(first.id) if isinstance(first, ast.Name) else first
                checks.append(
                    {
                        "eval_default_scope": len(n.args) == 1 and not n.keywords,
                        "reads_repr": call(value, "repr"),
                        "bare_datetime_calls": sum(call(a, "datetime") for a in nodes),
                        "try_blocks": sum(isinstance(a, ast.Try) for a in nodes),
                        "module_callable": callable(datetime),
                        "class_callable": callable(datetime.datetime),
                    }
                )
    return checks


def signatures(prefix, raw):
    """Case-local structural corroboration only. Never run the generated code."""
    patterns = {
        "aa4cba3e": {
            "omit": r"\bStartOmitted\b",
            "literal": r"\bNumberLiteral\b",
            "explicit": r"\[0:3",
            "implicit": r"\[:3",
        },
        "809e3c8e": {
            "close": r"\bself\.a?close\(\)",
            "cleanup": r"\bfinally:",
            "check": r"\bis_closed\b",
        },
        "d27c3b13": {
            "repr": r"\b__repr__\b",
            "eval_call": r"\beval\(",
            "round_trip": r"\beval\(repr\(",
            "qualified": r"\bdatetime\.datetime\(",
            "short": r"(?<!\.)\bdatetime\(",
            "import_class": r"""__import__\(['"]datetime['"]\)\.datetime\(""",
            "unqualified": r"""return ['"]datetime\(%s\)""",
        },
        "b1089797": {
            "direct": r"value \+ line",
            "separator": r'b" " \+',
            "strip": r'line\.strip\(b" \\t"\)',
        },
    }
    found = Counter()
    test = False
    for line in raw.decode(errors="ignore").splitlines():
        if line.startswith("diff --git "):
            test = bool(
                re.search(
                    r"(?i)(?:^|[/_.-])(?:tests?|specs?|__tests__|testdata)(?:[/_.-]|$)",
                    line,
                )
            )
        if not line.startswith(("+", "-")) or line.startswith(("+++", "---")):
            continue
        for tag, pattern in patterns.get(prefix, {}).items():
            if re.search(pattern, line):
                found[("test" if test else "source") + line[0] + tag] += 1
    return found


def deepswe_driver(lanes, data):
    from evidence import CACHE, archive, folder, sample_key, samples, save

    out = {}
    folders = {l: folder(l) for l in lanes}
    for s in samples():
        if s.dataset != "deepswe":
            continue
        k = sample_key(s)
        for lane in lanes:
            root = folders[lane][s]
            r = data[lane][k]
            path = (
                archive.packet(root, s, "answer")
                / r["identity"]["run"]
                / "files/model.patch"
            )
            profile = {}
            if path.exists():
                raw = path.read_bytes()
                ensure(
                    sha(raw)
                    == read(root / s.path / "answer.json")["artifacts"]["files"][
                        "model.patch"
                    ]
                )
                profile["patch"] = patch_size(raw)
                profile["signatures"] = signatures(r["case"][:8], raw)
                if r["case"].startswith("d27c3b13") and lane == "genv1":
                    profile["local_context"] = repr_checks(raw)
            if "verify" in r["patch"]:
                v = read(root / s.path / "verification.json")
                target = (
                    archive.packet(root, s, "verify") / v["identity"]["run"] / "files"
                )
                ensure(v["identity"] == r["patch"]["verify"])
                profile["diagnostic"] = False
                if (target / "test-stdout.txt").is_file():
                    raw = (target / "test-stdout.txt").read_bytes()
                    ensure(sha(raw) == v["files"]["test-stdout.txt"])
                    profile["build_failure"] = bool(
                        re.search(rb"(?i)\bbuild failed\b|failed to compile", raw)
                    )
                    profile["ts2578"] = len(re.findall(rb"error TS2578:", raw))
                    profile["module_not_callable"] = bool(
                        re.search(rb"module.{0,4}object is not callable", raw)
                    )
                    if r["case"].startswith("d27c3b13"):
                        profile["unpack_repr"] = bool(
                            re.search(rb"\beval\(repr\(", raw)
                        )
                        profile["rebuild_call"] = bool(re.search(rb"\beval\(", raw))
                    profile["closed_failure"] = bool(re.search(rb"\bis_closed\b", raw))
                    profile["exit_zero"] = (
                        (target / "exit-code").read_bytes().strip() == b"0"
                        if (target / "exit-code").exists()
                        else None
                    )
                if (target / "ctrf.json").is_file():
                    raw = (target / "ctrf.json").read_bytes()
                    ensure(sha(raw) == v["files"]["ctrf.json"])
                    test = json.loads(raw)["results"]["tests"]
                    fail = [case for case in test if case["status"] == "failed"]
                    msg = [(case.get("message") or "") for case in fail]
                    if r["case"].startswith("d27c3b13"):
                        profile["callability_failures"] = sum(
                            bool(re.search(r"module.{0,5}object is not callable", m))
                            for m in msg
                        )
                    if r["case"].startswith("809e3c8e"):
                        profile["unclosed_assertions"] = sum(
                            "is_closed" in m and "False" in m for m in msg
                        )
                    counts = Counter()
                    for m in msg:
                        if "missing from report" in m.lower():
                            counts["missing"] += 1
                        elif re.search(
                            r"AssertionError|\bassert\b|expected|expect\(|should be|\bFAIL\b",
                            m,
                            re.IGNORECASE,
                        ):
                            counts["assertion"] += 1
                        elif re.search(
                            r"TypeError|KeyError|ValueError|AttributeError|IndexError|NotFoundError",
                            m,
                        ):
                            counts["exception"] += 1
                        else:
                            counts["other"] += 1
                    miss = sum(
                        r["patch"][kind][1] - r["patch"][kind][0]
                        for kind in ("f2p", "p2p")
                        if kind in r["patch"]
                    )
                    profile.update(
                        diagnostic=True,
                        expected_missed=miss,
                        failed=len(fail),
                        messages=counts,
                    )
            out.setdefault(k, {})[lane] = profile
    save(CACHE / "probes/deepswe.json", out)
    print("deepswe", len(out), len(lanes))


if __name__ == "__main__":
    os.umask(0o077)
    if "--worker" in sys.argv:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            result = automation()
        sys.stdout.buffer.write(encoded(result))
    else:
        from evidence import LANES, by_lane

        data = by_lane(LANES[:3])
        deepswe_driver(LANES[:3], data)
        automation_driver(LANES[:3], data)
