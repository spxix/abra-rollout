"""Non-scoring observer for the pinned Task-29 verifier. One arm per fresh sandbox."""
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path("/tests")
arm = sys.argv[1]
assert arm in ("nop", "oracle", "model")
source = (ROOT / "runner.py").read_bytes()
assert hashlib.sha256(source).hexdigest() == "96be1b0ecbf737e962badc28d0f7c16cc761e3b50b370c72b76971044f125895"
# Load the exact functions up to the original multi-mode dispatcher.
definitions, boundary, _ = source.partition(b'\nout = Path("/logs/verifier")')
assert boundary
ns = {"__name__": "__main__"}
exec(compile(definitions, "runner.py", "exec"), ns)
fixture = ns["data"]
assert fixture["kind"] == "swe_gym" and ("patch" in fixture) == (arm == "oracle")
seen = {}
diagnosis = {}
def observe(frame, event, ret):
    if event != "return":
        return
    if frame.f_code == ns["tests"].__code__ and ret is not None:
        seen["status"] = ret[0]
        seen["raw"] = frame.f_locals["raw"]
    if frame.f_code == ns["cmd"].__code__ and ret is not None and ret.returncode:
        if "apply" in frame.f_locals["argv"]:
            seen["apply"] = ret.stdout.decode(errors="replace")
    if frame.f_code == ns["run"].__code__:
        seen["restore"] = set(frame.f_locals.get("restore", []))
        seen["suite_files"] = set(frame.f_locals.get("testfiles", []))

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def paths(diff):
    return set(re.findall(r"^diff --git a/(.+?) b/", diff, re.M))

def measure():
    statuses = seen["status"]
    wanted = fixture["PASS_TO_PASS"]
    missing = [x for x in wanted if x not in statuses]
    # Compare the exact-key protocol with the publisher's whitespace-token
    # convention. Neither the parsed statuses nor the verdict is changed.
    tokens = collections.defaultdict(dict)
    for name, status in statuses.items():
        tokens[name.split()[0]][name] = status
    summary = collections.Counter()
    outcomes = collections.Counter()
    raw_tokens = set()
    for line in seen["raw"].splitlines():
        m = re.match(r"^(PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\s+(\S+)", line.strip())
        if m:
            raw_tokens.add(m.group(2))
        m = re.match(r"^(\S+::\S*)\s+(PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\b", line.strip())
        if m:
            raw_tokens.add(m.group(1))
    audit = []
    for key in missing:
        hits = tokens[key]
        counts = collections.Counter(hits.values())
        summary["unclosed"] += int(key.count("[") > key.count("]"))
        summary["raw_token"] += int(key in raw_tokens)
        summary["unique"] += int(len(hits) == 1)
        summary["ambiguous"] += int(len(hits) > 1)
        summary["no_token"] += int(not hits)
        summary["complete_parameter"] += int(any(n.endswith("]") for n in hits))
        summary["mixed_outcome"] += int(len(counts) > 1)
        summary["nonpass"] += int(any(k not in ("PASSED", "XFAIL") for k in counts))
        outcomes.update(counts)
        audit.append((digest(key), digest(json.dumps(sorted(hits))), dict(counts)))
    diagnosis.update(missing=sorted(audit), classes=dict(summary), matched_status=dict(outcomes),
                     failed_statuses=sum(v in ("FAILED", "ERROR") for v in statuses.values()),
                     raw_sha256=digest(seen["raw"]))

def conflict():
    raw = seen["apply"]
    incoming = paths(fixture["test_patch"])
    changed = paths((ROOT / "model.patch").read_text()) if arm == "model" else (
        paths(fixture["patch"]) if arm == "oracle" else set())
    failures = []
    for p in sorted(incoming):
        errors = [line for line in raw.splitlines() if line.startswith("error:") and p in line]
        if not errors:
            continue
        text = "\n".join(errors)
        reason = next((k for k in ("already exists", "does not apply", "No such file",
                    "patch failed", "does not match", "not in index") if k in text), "other")
        failures.append(dict(file=digest(p), touched=p in changed, restored=p in seen["restore"],
                             in_suite=p in seen["suite_files"], reason=reason,
                             test_file="test" in p.lower(), added=("+++ b/" + p) in fixture["test_patch"]
                             and ("--- /dev/null\n+++ b/" + p) in fixture["test_patch"]))
    diagnosis.update(git_error_sha256=digest(raw), conflicts=failures)

sys.setprofile(observe)
try:
    result = ns["run"](arm)
finally:
    sys.setprofile(None)
if "status" in seen:
    measure()
if "apply" in seen:
    conflict()
out = Path("/logs/verifier")
out.mkdir(parents=True, exist_ok=True)
(out / "result.json").write_text(json.dumps(dict(arm=arm, result=result, diagnostics=diagnosis),
                                            separators=(",", ":")))
