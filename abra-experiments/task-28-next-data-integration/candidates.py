"""Full publisher streams. Emit private attachments as digest-bound references."""

import base64, csv, io, json, re, zipfile
from pathlib import PurePosixPath
from xml.etree import ElementTree
from admit import guard, archive, hf, read, require, sha, encoded, SOURCE, HERE, digest
from compatibility import records, repo_name
from filters import original_repo, reject, sensitive


def dialogs(name):
    if name == "multi_if":
        for r in csv.DictReader(next(hf(name)).open()):
            if r["language"] != "Chinese":
                yield "outside_chinese"
                continue
            turns = [r[f"turn_{i}_prompt"] for i in range(1, 4)]
            checks = []
            for i in range(1, 4):
                ids = json.loads(r[f"turn_{i}_instruction_id_list"])
                kwargs = [json.loads(x) for x in json.loads(r[f"turn_{i}_kwargs"])]
                require(ids and len(ids) == len(kwargs))
                checks.append(dict(instructions=ids, arguments=kwargs))
            yield dialog(turns, checks)
    else:
        with archive(name) as t:
            for f in t:
                if "/data/testsets/everything/" not in f.name or not f.name.endswith(
                    ".jsonl"
                ):
                    continue
                lines = [json.loads(x) for x in t.extractfile(f)]
                require(len(lines) >= 50)
                yield dialog(
                    [x["prompt"] for x in lines[:50]],
                    [x["constraints_data"] for x in lines[:50]],
                )


def dialog(turns, checks):
    if not all(checks) or any(reject(x) for x in turns):
        return "incomplete_or_quarantine"
    if sensitive(json.dumps(checks, ensure_ascii=False)):
        return "sensitive_constraint"
    return dict(
        prompt=turns[0],
        origin=sha(encoded([turns, checks])),
        family=guard.normal(turns[0]),
        turns=turns[1:],
        reference=dict(checks=checks),
        stratum=str(len(turns)),
    ), [*turns[1:], json.dumps(checks, ensure_ascii=False)]


def gym():
    data = {f.name: f for f in hf("swe_gym")}
    extra = {}
    for fp in map(json.loads, data["fp_tests.jsonl"].open()):
        extra.setdefault(fp["instance_id"], []).append(fp)
    base = {x["instance_id"]: x for x in records("swe_original")}
    for r in map(json.loads, data["tasks.jsonl"].open()):
        if not (
            r["in_strict_subset"] and r["in_clean"] and 0 < r["base_resolved_of_8"] < 8
        ):
            yield None
            continue
        x = base[r["instance_id"]]
        require((x["repo"], x["base_commit"]) == (r["repo"], r["base_commit"]))
        x["problem_statement"] += "\n\n" + (r["statement_appendix"] or "")
        x["test_patch"] = r["test_patch_override"] or x["test_patch"]
        x["PASS_TO_PASS"] = [v for v in x["PASS_TO_PASS"] if v not in r["p2p_dropped"]]
        x.update(
            fp=extra.get(x["instance_id"], []),
            mounts=r["test_data_mounts"],
            image=r["image"] + ("@" + r["image_digest"] if r["image_digest"] else ""),
        )
        yield x


def software(name, *, supplemental=False):
    repos = set(read(guard.OUT / "repos.json"))
    for r in gym() if name == "swe_gym" else records(name):
        if supplemental:
            require(name == "swe_gym")
            if r is None or r["PASS_TO_PASS"]:
                continue
        if (
            r is None
            or name == "smith"
            and not re.search(r"\.(func_pm_|lm_rewrite_)", r["instance_id"])
        ):
            yield "outside_subset"
            continue
        repo = original_repo(r["repo"]) if name == "smith" else repo_name(r["repo"])
        if repo in repos or repo.endswith("/fastapi"):
            yield "protected_repo"
            continue
        if (
            not (r["problem_statement"] or "").strip()
            or not r["patch"]
            or not r["FAIL_TO_PASS"]
            or (not supplemental and not r["PASS_TO_PASS"])
        ):
            yield "missing_prompt_patch_or_suite"
            continue
        if name != "swe_gym":
            image = r["image_name"]
            if name == "smith":
                image = "swebench/" + image.replace("__", "_1776_")
            r["image"] = image + ":latest"
        ref = {
            k: r[k]
            for k in (
                "patch",
                "test_patch",
                "PASS_TO_PASS",
                "FAIL_TO_PASS",
                "base_commit",
                "fp",
                "mounts",
                "repo_settings",
                "version",
            )
            if k in r
        }
        ref["repo"] = repo
        if sensitive(r["patch"] + "\n" + (r.get("test_patch") or "")):
            yield "sensitive_change"
            continue
        material = json.dumps(
            {k: v for k, v in ref.items() if k != "repo_settings"}, ensure_ascii=False
        )
        yield (
            dict(
                prompt=r["problem_statement"].strip(),
                origin=r["instance_id"],
                family=repo + ":" + sha(r["patch"].encode()),
                stratum="fp" if ref.get("fp") else "standard",
                image=r["image"],
                reference=ref,
            ),
            [material],
        )


def office():
    for i, row in enumerate(records("office_rl", ["extra_info"])):
        task = row["extra_info"]["tools_kwargs"]["task"]
        m = task["metadata"]
        dest = m["target_name"]
        if not dest.lower().endswith((".docx", ".pptx")):
            yield "outside_docx_pptx"
            continue
        definition = m["officerl_rules_task_json"]
        groups = json.loads(definition)["rules"][m["app"]]["groups"]
        prompt = "\n".join(x["content"] for x in task["prompt"] if x["role"] == "user")
        seeds = {}
        texts = []
        valid = True
        for data in m["seed_files"]:
            leaf = data["name"]
            if leaf in seeds or PurePosixPath(leaf).name != leaf or leaf in (".", ".."):
                valid = False
                break
            raw = base64.b64decode(data["content_b64"], validate=True)
            seeds[leaf] = sha(raw)
            if not leaf.lower().endswith((".docx", ".pptx")):
                continue
            with zipfile.ZipFile(io.BytesIO(raw)) as doc:
                if doc.testzip() or "[Content_Types].xml" not in doc.namelist():
                    valid = False
                for part in doc.namelist():
                    if part.endswith(".xml"):
                        root = ElementTree.fromstring(doc.read(part))
                        texts.append(" ".join(root.itertext()))
        if (
            not valid
            or dest not in seeds
            or not groups
            or not all(x["rules"] for x in groups)
        ):
            yield "invalid_package_or_rules"
            continue
        if sensitive(" ".join(texts + [definition])):
            yield "sensitive_document"
            continue
        yield (
            dict(
                prompt=prompt,
                origin=m["instance_id"],
                family=seeds[dest],
                stratum=m["app"],
                row=i,
                seeds=seeds,
                target=dest,
                reference=dict(app=m["app"], definition=definition),
            ),
            [*texts, definition],
        )


def contests():
    from contests import Remote, COLUMNS, HUB
    import pyarrow.parquet as pq

    for manifest in sorted((SOURCE / "contests").glob("part-*.json")):
        s = read(manifest)
        f = Remote(
            HUB["contests"],
            s["revision"],
            dict(
                size=max(int(x.split("-")[-1]) for x in s["ranges"]),
                rfilename=s["file"],
            ),
        )
        pf = pq.ParquetFile(f, pre_buffer=False)
        item = 0
        for batch in pf.read(columns=COLUMNS, use_threads=False).to_batches(
            max_chunksize=32
        ):
            for r in batch.to_pylist():
                loc = item
                item += 1
                if (
                    min(
                        len(r[k] or [])
                        for k in ("correct_submissions", "incorrect_submissions")
                    )
                    < 10
                    or min(
                        r[k] or 0 for k in ("true_positive_rate", "true_negative_rate")
                    )
                    < 0.9
                ):
                    yield "outside_hq"
                    continue
                if "interactive" in r["description"].lower() or not r["checker"]:
                    yield "interactive_or_missing"
                    continue
                if sensitive(r["checker"]):
                    yield "sensitive_checker"
                    continue
                yield (
                    dict(
                        prompt=r["description"],
                        origin=[s["sha256"], loc],
                        family=guard.normal(r["description"]),
                        stratum="testlib",
                        reference=dict(
                            shard=s["sha256"],
                            row=loc,
                            checker_sha256=sha(r["checker"].encode()),
                        ),
                    ),
                    [r["checker"]],
                )
        require(
            item == s["rows"] and all(s["ranges"][k] == v for k, v in f.files.items())
        )
