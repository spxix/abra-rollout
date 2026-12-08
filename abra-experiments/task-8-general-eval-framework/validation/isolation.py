"""Build an independent temporary checkout with declared sources and one service."""

import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

D = Path(__file__).resolve().parents[1]
root = D.parents[1]
private = root / ".private"
os.umask(0o077)
with tempfile.TemporaryDirectory(dir=private / D.name) as temp:
    work = Path(temp)
    code = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / "general-eval"
    shutil.copytree(
        code,
        work / "general-eval",
        ignore=shutil.ignore_patterns("__pycache__", ".ruff_cache"),
    )
    (work / "examples/deepseek").mkdir(parents=True)
    shutil.copy(root / "examples/deepseek/service.py", work / "examples/deepseek")
    out = work / "abra-experiments/check"
    out.mkdir(parents=True)
    for name in ("config.json", "models.json", "schedule.json"):
        shutil.copy(
            code / name if name == "models.json" else code / "setup" / name, out / name
        )
    schedule = json.loads((out / "schedule.json").read_bytes())
    schedule["prior"] = []
    (out / "schedule.json").write_text(json.dumps(schedule))
    sources = work / ".private/check/sources"
    shutil.copytree(private / D.name / "sources", sources, copy_function=os.link)
    (work / ".private/llm").mkdir()
    service = json.loads((out / "config.json").read_bytes())["service"] + ".env"
    os.link(private / "llm" / service, work / ".private/llm" / service)
    env = dict(
        os.environ,
        PYTHONPATH=str(D / "validation"),
        ABRA_ACCESS_AUDIT=str(work / "access"),
    )

    def run(*args):
        return subprocess.run(
            [sys.executable, "-B", *args],
            cwd=work,
            env=env,
            capture_output=True,
            timeout=180,
        )

    denied = run(
        "-c",
        f"open({str(root / 'abra-experiments/task-5-frontier-bench/results.jsonl')!r})",
    )
    assert b"historical path blocked" in denied.stderr
    ok = run("general-eval/evaluate", "check", out)
    if ok.returncode:
        raise RuntimeError(ok.stderr.decode()[-100:])
    switches = {}
    original = (out / "config.json").read_bytes()
    for name in ("kimi-k31-pro-infron", "kimi-k31-pro-eas"):
        os.link(
            private / "llm" / (name + ".env"), work / ".private/llm" / (name + ".env")
        )
        model = json.loads((out / "models.json").read_bytes())["providers"][name][
            "models"
        ][0]["id"]
        (out / "config.json").write_text(
            json.dumps(
                dict(json.loads(original), service=name, model=model, quota=name)
            )
        )
        check = run("general-eval/evaluate", "check", out)
        if check.returncode:
            raise RuntimeError(check.stderr.decode()[-100:])
        switches[name] = json.loads(check.stdout)
    (out / "config.json").write_bytes(original)
    (sources / "apex.yaml").unlink()
    missing = run("general-eval/evaluate", "check", out)
    assert missing.returncode and b"FileNotFoundError" in missing.stderr
    records = [json.loads(x) for x in (work / "access").read_text().splitlines()]
    assert sum(x["denied"] for x in records) == 1
    print(
        json.dumps(
            dict(
                check=json.loads(ok.stdout),
                switches=switches,
                missing_source_rejected=True,
                negative_control_blocked=True,
                python_access=records,
            ),
            indent=2,
        )
    )
