"""Isolated comparison only. Never import this module from the runner."""

import contextlib
import hashlib
import io
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OLD = HERE.parent / "task-5-frontier-bench"
P = ROOT / ".private" / OLD.name
sys.path.insert(0, str(ROOT / "general-eval"))
import scoring


def read(p):
    return json.loads(p.read_bytes())


def checked(data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("digest")
    return data


def lines(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def prepare(b):
    if b == "math":
        import pyarrow.parquet as pq
        import yaml

        src = read(OLD / "g1/sources.json")
        cache = Path.home() / ".cache/abra-leaderboard-official/sources"
        for name, meta in read(
            HERE.parent / "task-2-math-knowledge/sources.json"
        ).items():
            if name.startswith("matharena/"):
                checked((cache / name).read_bytes(), meta["sha256"])
        refs = {}
        for name, cfg in zip(
            ("arxiv", "arxiv_june", "apex"), src["math_templates"], strict=True
        ):
            (item,) = src[name]
            config = yaml.safe_load(
                checked(
                    (P / "math_templates" / Path(cfg["path"]).name).read_bytes(),
                    cfg["sha256"],
                )
            )
            data = checked(
                (P / name / Path(item["path"]).name).read_bytes(), item["sha256"]
            )
            for i, r in enumerate(pq.read_table(io.BytesIO(data)).to_pylist(), 1):
                refs[name.replace("_", "-") + f"-{i:04}"] = (config, str(r["answer"]))
        return cache, refs
    if b in ("office", "automation"):
        src = read(OLD / "g3" / b / "sources.json")
        if b == "office":
            path = P / "verification/g3/office/reward.py"
            checked(path.read_bytes(), src["grader_sha256"])
            sys.path.insert(0, str(path.parent))
            import reward

            return src, reward
        path = P / "automationbench-src"
        for name, oid in src["git_blobs"].items():
            data = (path / name).read_bytes()
            if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != oid:
                raise ValueError("source")
        sys.path.insert(0, str(path))
        return src, {
            r["id"]: r
            for r in lines(HERE.parent / "task-6-eval-calibration/cases.jsonl")
        }


def grade(b, r, ctx):
    cid = r["id"]
    if b in ("math", "judge"):
        folder = P / r["benchmark"]
        a = read(folder / "answers" / (cid + ".json"))
        h = r["sha256"]
        checked(a["answer"].encode(), h)
        if any(
            a[k] != r[k]
            for k in (
                "id",
                "sample",
                "run_id",
                "session_id",
                "task_id",
                "output_tokens",
                "stop_reason",
            )
        ):
            raise ValueError("identity")
        if b == "judge":
            j = read(folder / "judge" / (cid + ".json"))
            if j["response_sha256"] != h:
                raise ValueError("response")
            result = scoring.verdict(r["benchmark"], j["raw_judge_content"])
            saved = j["grader_output"]
            if result["label"] != (
                saved if isinstance(saved, str) else saved["correct"]
            ):
                raise ValueError("label")
            return h, result
        cache, refs = ctx
        return h, scoring.math(cache, *refs[cid], a["answer"], a["output_tokens"])
    folder = P / "verification" / ("g2/formal" if b == "patch" else "g3/" + b)
    name = {
        "office": "answer.txt",
        "automation": "world_state.json",
        "patch": "model.patch",
    }[b]
    (path,) = folder.glob("*/" + cid + "/" + name)
    h = r["files"][name]
    data = checked(path.read_bytes(), h)
    if b == "patch":
        return h, {}
    src, ref = ctx
    task = json.loads(
        checked((folder / "tasks" / (cid + ".json")).read_bytes(), src["tasks"][cid])
    )
    if b == "office":
        return h, scoring.office(ref, task["truth"], data.decode(), r["length"])
    if ref[cid]["sha256"] != h or ref[cid]["strict"] != r["score"]:
        raise ValueError("calibration")
    return h, scoring.automation(task, data, r["length"])


def main(b):
    ctx = prepare(b)
    if b in ("math", "judge"):
        rows = [
            r
            for r in lines(OLD / "g1/results.jsonl")
            if (r["benchmark"] in ("aa", "hle_diamond")) == (b == "judge")
        ]
    else:
        rows = read(OLD / ("g2" if b == "patch" else "g3/" + b) / "results.json")
    if (
        len(rows) != len({r["id"] for r in rows})
        or len(rows)
        != dict(math=163, judge=1300, patch=113, office=133, automation=600)[b]
    ):
        raise ValueError("coverage")
    out = []
    for r in rows:
        item = {k: r[k] for k in ("id", "sample", "run_id", "session_id", "task_id")}
        item.update(
            benchmark=r.get("benchmark", b),
            old={k: r[k] for k in ("score", "exact") if k in r},
        )
        try:
            h, result = grade(b, r, ctx)
            item.update(
                sha256=h,
                result=result,
                match=all(result[k] == v for k, v in item["old"].items())
                if result
                else None,
            )
        except Exception as exc:
            item.update(error=type(exc).__name__)
        out.append(item)
    path = HERE / (b + ".jsonl")
    data = "".join(json.dumps(r) + "\n" for r in out)
    if path.exists() and path.read_text() != data:
        raise ValueError("preserve previous evidence")
    if not path.exists():
        with path.open("x") as stream:
            stream.write(data)
    return (
        len(out),
        sum("error" in r for r in out),
        sum(r.get("match") is False for r in out),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (
            open(os.devnull, "w") as sink,
            contextlib.redirect_stdout(sink),
            contextlib.redirect_stderr(sink),
        ):
            counts = main(sys.argv[1])
    except Exception as exc:
        sys.exit(
            f"{type(exc).__name__} at line {__import__('traceback').extract_tb(exc.__traceback__)[-1].lineno}"
        )
    print("rows, errors, differences", counts)
