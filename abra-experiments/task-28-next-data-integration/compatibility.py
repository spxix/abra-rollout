"""Bounded publisher artifact and interface probes. Only counters and digests are exported."""

import ast
import base64
import collections
import csv
import io
import json
import os
import re
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath
import pyarrow.parquet as pq
from admit import HERE, RAW, SOURCE, DATA, guard, release, hf, archive, digest, require
from core.files import read, freeze, encoded, sha
from blacklist import repo_name
from training import reader
from filters import reject

Counter = collections.Counter
OUT = HERE / "checks/compatibility"


def finish(key, stats):
    files = {f.name: digest(f) for f in sorted((SOURCE / key).glob("*.json"))}
    freeze(OUT / (key + ".json"), dict(checks=stats, receipts=files))
    print(key, stats, flush=True)


def records(key, columns=None):
    for path in hf(key):
        if path.suffix == ".parquet":
            for batch in pq.ParquetFile(path).iter_batches(
                batch_size=32, columns=columns
            ):
                yield from batch.to_pylist()


def multiround(n):
    rows = []
    for i in range(n):
        m = {"role": "user", "content": str(i)}
        context = {"messages": [m], "tools": []}
        rows.extend(
            [
                dict(
                    customType="abra.context",
                    data=dict(context, hash=reader.fingerprint(context)),
                ),
                dict(message=m),
                dict(customType="abra.request"),
                dict(
                    customType="abra.response",
                    data={
                        "finish_reason": "stop",
                        "prompt_tokens": 1,
                        "completion_tokens": 1,
                    },
                ),
                dict(message=dict(role="assistant", content="ok", stopReason="stop")),
            ]
        )
    msgs, _, _ = reader.project(rows)
    keep = sum(x["role"] == "user" for x in msgs)
    harness = (
        guard.ROOT.parent
        / ".codex/worktrees/task-28-next-data-integration/AbraNext/packages/pi/abra-core/general/session.ts"
    )
    return dict(
        input_turns=n,
        projected_user=keep,
        projected_assistant=sum(x["role"] == "assistant" for x in msgs),
        prompt_sites=harness.read_text().count("await session.prompt("),
        session_ts=digest(harness),
        reader=digest(Path(reader.__file__)),
    )


def instructions():
    r = list(csv.DictReader(next(hf("multi_if")).open()))
    cn = [x for x in r if x["language"] == "Chinese"]
    finish(
        "multi_if",
        dict(
            total=len(r),
            chinese=len(cn),
            distinct_first=len(set(x["turn_1_prompt"] for x in cn)),
            complete=sum(
                all(
                    x[f"turn_{i}_prompt"] and x[f"turn_{i}_instruction_id_list"]
                    for i in range(1, 4)
                )
                for x in cn
            ),
            **multiround(3),
        ),
    )
    with archive("sequor") as t:
        groups = []
        first = set()
        lengths = []
        for f in t:
            if "/data/testsets/everything/" in f.name and f.name.endswith(".jsonl"):
                rows = [json.loads(x) for x in t.extractfile(f)]
                lengths.append(len(rows))
                groups.append(
                    sum(bool(x["prompt"] and x["constraints_data"]) for x in rows[:50])
                )
                first.add(sha(rows[0]["prompt"].encode()))
        finish(
            "sequor",
            dict(
                everything=len(groups),
                distinct_first=len(first),
                min_available=min(lengths),
                max_available=max(lengths),
                full_50=sum(x == 50 for x in groups),
                **multiround(50),
            ),
        )


def spreadsheets():
    z = zipfile.ZipFile(next(p for p in hf("spreadsheet") if p.suffix == ".zip"))
    c = Counter()
    files = set(z.namelist())
    ids = set()
    for row in records("spreadsheet", ["extra_info"]):
        v = row["extra_info"]
        name = v["id"]
        ids.add(name)
        c["rows"] += 1
        if all(
            name + "/" + k + ".xlsx" in files for k in ["input", "output", "target"]
        ):
            c["triplet"] += 1
            try:
                with zipfile.ZipFile(io.BytesIO(z.read(name + "/input.xlsx"))) as doc:
                    c["initial_package"] += int("xl/workbook.xml" in doc.namelist())
                c["initial_equals_target"] += int(
                    z.read(name + "/input.xlsx") == z.read(name + "/target.xlsx")
                )
            except (ValueError, zipfile.BadZipFile, RuntimeError):
                c["invalid"] += 1
    c["distinct"] = len(ids)
    with archive("spreadsheet") as t:
        raw = t.extractfile(
            next(
                x for x in t if x.name.endswith("reward/async_reward_api/excel_com.py")
            )
        ).read()
        c["excel_com_sha256"] = sha(raw)
        c["native_recalc"] = b"CalculateFullRebuild" in raw
    finish("spreadsheet", c)


def office():
    c = Counter()
    apps = Counter()
    sizes = []
    rules = Counter()
    for row in records("office_rl", ["extra_info"]):
        c["rows"] += 1
        m = row["extra_info"]["tools_kwargs"]["task"]["metadata"]
        apps[m["app"]] += 1
        if not m["target_name"].lower().endswith((".docx", ".pptx")):
            continue
        c["docx_pptx"] += 1
        definition = json.loads(m["officerl_rules_task_json"])
        groups = definition["rules"][m["app"]]["groups"]
        c["rule_groups"] += bool(groups)
        for g in groups:
            for rule in g["rules"]:
                rules[rule["name"]] += 1
        files = {
            x["name"]: base64.b64decode(x["content_b64"], validate=True)
            for x in m["seed_files"]
        }
        if m["target_name"] not in files:
            continue
        c["has_seed_target"] += 1
        raw = files[m["target_name"]]
        sizes.append(len(raw))
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as doc:
                c["valid_package"] += int(
                    doc.testzip() is None and "[Content_Types].xml" in doc.namelist()
                )
        except zipfile.BadZipFile:
            c["bad_zip"] += 1
    c.update(apps)
    c["distinct_rules"] = len(rules)
    c["max_seed_bytes"] = max(sizes, default=0)
    with archive("office_rl") as t:
        c["engine_files"] = sum(
            "/officerl_rules/" in x.name
            and x.name.endswith(".py")
            and "/tests/" not in x.name
            for x in t
        )
    finish("office_rl", c)


def science():
    c = Counter()
    with zipfile.ZipFile(next(hf("phys"))) as z:
        names = set(z.namelist())
        for n in names:
            if not n.endswith(".json"):
                continue
            r = json.loads(z.read(n))
            c["total"] += 1
            if r["difficulty"] not in ("medium", "difficult"):
                continue
            c["level"] += 1
            c["steps"] += int(bool(r["explanation_steps"] and r["steps_analysis"]))
            imgs = r["question_image_list"]
            c["image_required_candidate"] += bool(imgs)
            c["valid_paths"] += int(
                bool(imgs)
                and all(
                    str(PurePosixPath(n).parent / x) in names
                    for x in imgs
                    if isinstance(x, str)
                )
            )
    finish("phys", c)
    c = Counter()
    names = set()
    for raw in next(hf("mechanics")).open("rb"):
        x = json.loads(raw)
        c["total"] += 1
        if len(x["formula_ids"]) not in (2, 3):
            continue
        c["level"] += 1
        c["valid"] += int(x["validation_result"].get("valid") is True)
        names.add(sha(encoded(sorted(x["formula_ids"]))))
        try:
            value = float(x["execution_result"])
            c["finite_scalar"] += int(abs(value) < float("inf"))
        except (ValueError, TypeError):
            pass
    c["formula_sets"] = len(names)
    finish("mechanics", c)
    meta = read(SOURCE / "scienceworld/pypi.json")
    p = RAW / "scienceworld" / meta["file"]
    require(digest(p) == meta["sha256"])
    with zipfile.ZipFile(p) as z:
        files = [f for f in z.namelist() if f.endswith(".jar")]
        finish(
            "scienceworld",
            dict(
                jars=len(files),
                bytes=sum(z.getinfo(f).file_size for f in files),
                jar_sha256=[sha(z.read(f)) for f in files],
                crc_ok=z.testzip() is None,
            ),
        )


def finance():
    rows = release("tatqa", "dataset_raw/tatqa_dataset_train.json")
    c = Counter()
    for row in rows:
        c["groups"] += 1
        c["questions"] += len(row["questions"])
        fields = (
            set(row)
            | set(row["table"])
            | set().union(*(set(x) for x in row["paragraphs"]))
        )
        c["issuer_or_filename"] += bool(
            fields
            & {"company", "issuer", "ticker", "source", "filename", "report_id", "url"}
        )
        c["url_in_text"] += bool(re.search(r"https?://", json.dumps(row["paragraphs"])))
        c["year_and_issuer_in_text"] += bool(
            re.search(
                r"\b(?:plc|inc\.|corporation|limited|ltd\.)",
                str(row["paragraphs"]),
                re.I,
            )
            and re.search(r"\b20\d\d\b", str(row["paragraphs"]))
        )
    finish("tatqa", c)


def swe():
    excluded = set(read(guard.OUT / "repos.json"))
    originals = {x["instance_id"]: x for x in records("swe_original")}
    paths = {p.name: p for p in hf("swe_gym")}
    checks = {json.loads(x)["instance_id"] for x in paths["fp_tests.jsonl"].open("rb")}
    c = Counter()
    images = set()
    for line in paths["tasks.jsonl"].open("rb"):
        row = json.loads(line)
        c["audited"] += 1
        if not (
            row["in_strict_subset"]
            and row["in_clean"]
            and 0 < row["base_resolved_of_8"] < 8
        ):
            continue
        c["selected"] += 1
        if repo_name(row["repo"]) in excluded:
            c["deep_swe"] += 1
            continue
        base = originals.get(row["instance_id"])
        c["original_join"] += int(
            bool(
                base
                and base["repo"] == row["repo"]
                and base["base_commit"] == row["base_commit"]
            )
        )
        c["fp_tests"] += int(row["instance_id"] in checks)
        c["digest"] += bool(row["image_digest"])
        images.add(row["image"])
    c["images"] = len(images)
    c["upstream"] = len(originals)
    c["upstream_metadata"] = digest(SOURCE / "swe_original/data.json")
    finish("swe_gym", c)
    for k in ("feature", "smith"):
        c = Counter()
        images = set()
        repos = set()
        for x in records(
            k,
            [
                "instance_id",
                "repo",
                "patch",
                "FAIL_TO_PASS",
                "PASS_TO_PASS",
                "image_name",
                "base_commit",
                "problem_statement",
            ],
        ):
            c["total"] += 1
            if k == "smith" and not re.search(
                r"\.(func_pm_|lm_rewrite_)", x["instance_id"]
            ):
                continue
            c["selected"] += 1
            repo = repo_name(x["repo"])
            if repo in excluded or repo.endswith("/fastapi"):
                c["deep_swe"] += 1
                continue
            if reject(x["problem_statement"]) or guard.CODE.search(
                x["problem_statement"]
            ):
                c["quarantine"] += 1
                continue
            images.add(x["image_name"])
            repos.add(repo)
            c["failure_tests"] += bool(x["FAIL_TO_PASS"])
            c["regression_tests"] += bool(x["PASS_TO_PASS"])
            c["immutable"] += int("@sha256:" in x["image_name"])
        c["images"] = len(images)
        c["repos"] = len(repos)
        finish(k, c)


def terminals():
    for k in ("openthoughts", "endless"):
        c = Counter()
        images = set()
        for row in records(k):
            c["total"] += 1
            if k == "endless" and row["execution_lane"] != "strict_isolated":
                continue
            c["eligible_lane"] += 1
            with tarfile.open(fileobj=io.BytesIO(row["task_binary"])) as tar:
                files = {PurePosixPath(x.name).name: x for x in tar if x.isfile()}
                if (
                    not {
                        "Dockerfile",
                        "instruction.md",
                        "test.sh",
                        "solve.sh",
                        "task.toml",
                    }
                    <= files.keys()
                ):
                    continue
                c["assets"] += 1
                build = (
                    tar.extractfile(files["Dockerfile"]).read().decode(errors="replace")
                )
                tests = (
                    tar.extractfile(files["test.sh"]).read().decode(errors="replace")
                )
                c["pytest"] += int("pytest" in tests)
                c["online_test_setup"] += bool(
                    re.search(r"https?://|pip install|uvx ", tests)
                )
                c["requires_build_run"] += bool(re.search(r"(?im)^\s*RUN\s", build))
                c["needs_no_install"] += not bool(
                    re.search(
                        r"(?i)apt(-get)?\s|pip\s+install|curl\s|wget\s", build + tests
                    )
                )
                images.add(sha(build.encode()))
        c["recipes"] = len(images)
        finish(k, c)


if __name__ == "__main__":
    os.umask(0o077)
    for fn in sys.argv[1:]:
        try:
            globals()[fn]()
        except Exception as exc:
            import traceback

            print(
                fn,
                type(exc).__name__,
                traceback.extract_tb(exc.__traceback__)[-1].lineno,
                flush=True,
            )
