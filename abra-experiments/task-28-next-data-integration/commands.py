"""Replay deterministic, read-only text transforms and the original cmp verifier."""

import json, os, base64, re, shlex, collections, sys
from terminal_audit import source
from admit import (
    DATA,
    HERE,
    RAW,
    require,
    read,
    digest,
    build,
    freeze,
    sha,
    encoded,
    guard,
)
from filters import reject, sensitive
from probe import verify


def sample():
    c = collections.Counter()
    panel = []
    for files in source("openthoughts"):
        c["raw"] += 1
        m = json.loads(
            next(b for n, b in files.items() if n.endswith("task_manifest.json"))
        )
        cmd = m["mutated_bash"].strip()
        if (
            not re.fullmatch(
                r"(?:grep|cat|sort|wc|head|tail|cut|uniq|tr)\b[^\n;$<>\x60&]{1,260}",
                cmd,
            )
            or cmd.encode() not in files["solution/solve.sh"]
        ):
            continue
        if re.search(
            r"(?i)(?:\b(?:exec|system|bash|sh|curl|wget|python|perl|ruby|ssh|eval|chmod|chown|env|sudo|rm|cd|ls|id|whoami|history|ps|apt|pip|strings|docker|mount)\b|\.\.|/(?!workspace/)[a-z]+/)",
            cmd,
        ):
            continue
        c["restricted_command"] += 1
        expected = files["tests/expected_output.txt"]
        q = files["instruction.md"].decode()
        if not (
            18 <= len(expected.strip()) <= 32768
            and expected.strip() not in q.encode()
            and m["target_output_file"] == "command_capture.txt"
            and not reject(q)
        ):
            continue
        c["output"] += 1
        seeds = {
            k.removeprefix("environment/seeds/"): v
            for k, v in files.items()
            if k.startswith("environment/seeds/")
        }
        if (
            not seeds
            or sum(map(len, seeds.values())) > 48000
            or not any(k in cmd for k in seeds)
            or any(not re.fullmatch(r"[\w.-]+", k) or ".." in k for k in seeds)
        ):
            continue
        try:
            extra = [b.decode() for b in seeds.values()] + [
                expected.decode(),
                cmd,
                m["original_nl"],
                files["solution/solve.sh"].decode(),
            ]
        except UnicodeDecodeError:
            continue
        if sensitive("\n".join(extra)) or guard.CODE.search("\n".join(extra)):
            continue
        if not all(
            re.match(r"^(grep|cat|sort|wc|head|tail|cut|uniq|tr)\b", x.strip())
            for x in cmd.split("|")
        ):
            continue
        c["candidates"] += 1
        panel.append(
            dict(
                origin=sha(encoded(m)),
                family=guard.normal(m["original_nl"]),
                stratum=cmd.split()[0],
                prompt=q,
                seeds={k: base64.b64encode(v).decode() for k, v in seeds.items()},
                reference=dict(output=base64.b64encode(expected).decode()),
                command=cmd,
                extra=extra,
            )
        )
        test = files["tests/test.sh"]
    require(panel and b"cmp -s" in test)
    freeze(DATA / "commands.json", panel)
    freeze(
        HERE / "checks/openthoughts.scope.json",
        dict(counts=c, sha256=digest(DATA / "commands.json"), test=sha(test)),
    )
    print(c, flush=True)
    return panel, test


RUNNER = b"""import json,os,pathlib,subprocess,base64,shutil,bridge,sys
from pathlib import Path
out=Path("/logs/verifier/result.json")
out.parent.mkdir(exist_ok=True,parents=True)
result={"controls":[],"platform":Path("/etc/os-release").read_text().splitlines()[0].split("=")[-1]}
try:
    os.umask(0o022)
    rows=json.loads(Path("/tests/input.json").read_bytes())
    dest=Path("/tmp/grade")
    dest.mkdir(mode=0o700)
    shutil.copyfile("/tests/wrapper.sh",dest/"test.sh")
    reward=out.parent/"reward.txt"
    def grade():
        reward.unlink(missing_ok=True)
        p=subprocess.run(["bash",dest/"test.sh"],cwd=bridge.WORK,timeout=15,capture_output=True)
        return [p.returncode,int(reward.read_text().strip()) if reward.exists() else -1]
    for row in rows:
        bridge.initialize(row["seeds"])
        expected=base64.b64decode(row["reference"]["output"])
        (dest/"expected_output.txt").write_bytes(expected)
        nop=grade()
        action=bridge.execute("("+row["command"]+") > /output/command_capture.txt")
        original=bridge.collect()
        gold=grade()
        if original:bridge.TARGET.write_bytes(original+b" ")
        wrong=grade()
        result["controls"].append(dict(nop=nop,exit=action["status"],equal=original==expected,gold=gold,wrong=wrong))
        for p in (bridge.OUT,bridge.WORK):
            for f in p.iterdir():f.unlink()
except Exception as exc:
    result["error"]=type(exc).__name__
out.write_text(json.dumps(result))
"""


def loader():
    panel = read(DATA / "commands.json")
    valid = read(HERE / "checks/openthoughts.publisher.json")["valid"]
    for row, ok in zip(panel, valid, strict=True):
        if not ok:
            yield "control_failure"
            continue
        del row["command"]
        extra = row.pop("extra")
        yield row, extra


if __name__ == "__main__":
    os.umask(0o077)
    panel, test = sample()
    if len(sys.argv) > 1:
        bridge = HERE.parents[1] / "general-rollout/benchmarks/openthoughts/bridge.py"
        if not bridge.exists():
            bridge = DATA / "staging/openthoughts/bridge.py"
        data = {
            "runner.py": RUNNER,
            "bridge.py": bridge.read_bytes(),
            "input.json": encoded(panel),
            "wrapper.sh": test,
        }
        result = verify("short-" + sys.argv[1], data)
        flags = [
            r["equal"]
            and not r["exit"]
            and r["gold"] == [0, 1]
            and r["nop"][1] == 0
            and r["wrong"][1] == 0
            for r in result["controls"]
        ]
        freeze(
            HERE / ("checks/openthoughts." + sys.argv[1] + ".json"),
            dict(valid=flags, result=result, bridge=digest(bridge)),
        )
        print(len(flags), sum(flags), result.get("error"), flush=True)
        if any(flags) and len(flags) == len(panel):
            freeze(
                HERE / "checks/openthoughts.publisher.json",
                dict(valid=flags, result=result, bridge=digest(bridge)),
            )
            build("openthoughts", loader, "openthoughts")
            freeze(
                HERE / "checks/openthoughts.controls.json",
                dict(
                    sha256=read(HERE / "checks/openthoughts.json")["sha256"],
                    publisher=digest(HERE / "checks/openthoughts.publisher.json"),
                ),
            )
