"""Build private candidate pools only after the full blacklist is ready, then rescan."""

import argparse
import collections
import concurrent.futures as cf
import fcntl
import hashlib
import io
import json
import multiprocessing
import os
import re
import runpy
import traceback
from pathlib import Path

from PIL import Image

import ultra
from blacklist import hf, parquet, require, rows
from dedup import Blacklist, windows
from filters import has_tools, original_repo, reject, sensitive
from freeze import HERE, PRIVATE, D, RAW, ROOT, digest, dump

POOL = PRIVATE / "pools"
LANGS = ("py", "go", "rs", "js", "cpp", "java")
SLUGS = (
    "arena",
    "workplace",
    "dr_tulu2",
    "ifevalg",
    "nemotron_if",
    "science_open",
    "swe_smith",
    "deepmath",
    "structured",
    "deepcoder",
    "ultraterminal",
    "finevision",
)
BUCKET4 = ("arena", "ifevalg", "nemotron_if", "structured")
BLOCK = None


def raw(slug):
    if slug == "ultraterminal":
        for split in ("knowledge_work", "hard", "cyber"):
            for i, r in enumerate(
                rows(next(hf(ultra.REPO, "data/" + split, ".jsonl")))
            ):
                yield split, None, i, r
        return
    if slug == "swe_smith":
        sources = [
            (lang, "SWE-bench/SWE-smith-" + lang, "data/train-") for lang in LANGS
        ]
    elif slug == "dr_tulu2":
        sources = [
            (s, "allenai/dr-tulu2-" + s, "questions.jsonl")
            for s in json.loads((HERE.parents[2] / "general-rollout/benchmarks/dr_tulu2/source.json").read_bytes())["active_splits"]
        ]
    elif slug == "deepcoder":
        sources = [
            (s, "agentica-org/DeepCoder-Preview-Dataset", s + "/train-")
            for s in ("primeintellect", "taco", "lcbv5")
        ]
    elif slug == "finevision":
        sources = [
            (s, "HuggingFaceM4/FineVision", s + "/train-")
            for s in ("docvqa", "chartqa", "infographic_vqa", "textvqa")
        ]
    elif slug == "workplace":
        sources = [
            (s, "nvidia/Nemotron-RL-agent-workplace_assistant", s + ".jsonl")
            for s in ("train", "validation")
        ]
    elif slug == "structured":
        sources = [
            (
                s,
                "nvidia/Nemotron-RL-Instruction-Following-Structured-Outputs-v2",
                s + "/train-",
            )
            for s in (
                "direct_generation",
                "diversified_tasks",
                "tool_calling_extraction",
            )
        ]
    else:
        sources = [
            (
                "train",
                *dict(
                    arena=("lmarena-ai/arena-human-preference-140k", "data/train-"),
                    ifevalg=("allenai/IF_multi_constraints_upto5", "data/train-"),
                    nemotron_if=(
                        "nvidia/Nemotron-RL-instruction_following",
                        "instruction_following.jsonl",
                    ),
                    science_open=("nvidia/Nemotron-RL-Science-v1", "so_openq.jsonl"),
                    deepmath=("zwhe99/DeepMath-103K", "data/train-"),
                )[slug],
            )
        ]
    cols = dict(
        deepmath=["question", "final_answer", "difficulty"],
        arena=["id", "conversation_a"],
        finevision=["images", "texts"],
    )
    for split, repo, prefix in sources:
        suffix = ".jsonl" if prefix.endswith(".jsonl") else ".parquet"
        for p in hf(repo, prefix, suffix):
            columns = cols.get(slug)
            if slug == "deepcoder":
                import pyarrow.parquet as pq

                columns = [
                    n
                    for n in pq.ParquetFile(p).schema_arrow.names
                    if n in ("problem", "tests", "starter_code", "metadata")
                ]
            stream = (
                rows(p)
                if suffix == ".jsonl"
                else parquet(
                    p, columns, 2 if slug in ("deepcoder", "finevision") else 32
                )
            )
            for i, r in enumerate(stream):
                yield split, p, i, r


def answer(v):
    return str(v).strip() if v is not None else ""


def first(messages):
    return next((m["content"] for m in messages if m.get("role") == "user"), None)


def code_reference(r):
    tests = json.loads(r["tests"]) if isinstance(r["tests"], str) else r["tests"]
    if not tests:
        return None
    fn = None
    if isinstance(tests, dict):
        args, outputs, fn = (
            tests.get("inputs"),
            tests.get("outputs"),
            tests.get("fn_name"),
        )
    else:
        kinds = {t.get("type", t.get("testtype")) for t in tests}
        if len(kinds) != 1:
            return None
        kind = kinds.pop()
        args = [t["input"] for t in tests]
        outputs = [t["output"] for t in tests]
        if kind == "function_call":
            names = {t.get("fn_name") for t in tests}
            if len(names) != 1 or None in names:
                return None
            fn = names.pop()
        elif kind == "functional":
            md = r["metadata"]
            fn = (json.loads(md) if isinstance(md, str) else md)["func_name"]
            if not fn:
                return None
            args = [
                [json.loads(line) for line in arg.strip().splitlines()] for arg in args
            ]
            outputs = [[json.loads(out)] for out in outputs]
        elif kind not in ("stdin_stdout", "stdin"):
            return None
    if (
        not isinstance(args, list)
        or not isinstance(outputs, list)
        or not args
        or len(args) != len(outputs)
    ):
        return None
    if fn:
        if not fn.isidentifier() or any(not isinstance(arg, list) for arg in args):
            return None
        if any(not isinstance(x, list) or len(x) != 1 for x in outputs):
            return None
        outputs = [x[0] for x in outputs]
    elif any(not isinstance(x, str) for x in args + outputs):
        return None
    return dict(inputs=args, outputs=outputs, fn_name=fn or None)


def exposed(row):
    params = row.get("responses_create_params", {})
    system = row.get("system_prompt", "") or "\n".join(
        m["content"] for m in params.get("input", []) if m["role"] == "system"
    )
    return system + "\n" + row["prompt"]


class Extract:
    def __init__(self, slug, *, indexing=False, round3=False):
        self.round3 = round3
        self.indexing = indexing
        self.slug = slug
        self.seen = set()
        if slug == "ifevalg":
            script = (
                ROOT / ".local"
                / "general-rollout/omni/official/open-instruct/open_instruct/ifeval_constraints.py"
            )
            require(
                digest(script)
                == "56b67420f7944fdfd6631f5de6cfcadbb0c7fd7c00bbc867319505296703f85f",
                "upstream decoder",
            )
            official = runpy.run_path(str(script))
            self.parse = official["parse_constraint_bundle"]
            self.issues = official["if_training_issues"]
        if slug == "structured" and not indexing:
            import tiktoken

            os.environ["TIKTOKEN_CACHE_DIR"] = str(D / "tokenizer")
            self.tokenizer = tiktoken.get_encoding("o200k_base")
        if slug == "ultraterminal":
            self.archives = json.loads((D / "ultra_manifest.json").read_text())

    def __call__(self, split, p, i, r):
        slug = self.slug
        cid = f"{split}-{p.stem if p else 'row'}-{i}"
        extra = {}
        if slug in BUCKET4 and has_tools(r):
            return "tool_definition"
        if slug == "arena":
            content = first(r["conversation_a"])
            if not content or any(
                c["type"] != "text" or c.get("image") or not isinstance(c["text"], str)
                for c in content
            ):
                return "not_text"
            prompt = "".join(c["text"] for c in content).strip()
            if not self.round3 and len(prompt) < 40:
                return "short"
            ref = {}
        elif slug == "workplace":
            params = r["responses_create_params"]
            prompt = first(params["input"])
            if len(params.get("tools", [])) not in (26, 27) or not isinstance(
                r["ground_truth"], list
            ):
                return "invalid_business_task"
            if any(m["role"] not in ("user", "system") for m in params["input"]):
                return "non_initial_history"
            extra["responses_create_params"] = params
            ref = {
                k: r[k]
                for k in ("ground_truth", "id", "category", "environment_name")
                if k in r
            }
        elif slug == "dr_tulu2":
            prompt = r["question"]
            ref = {k: r[k] for k in ("rubrics", "answer") if k in r}
            if not any(ref.values()):
                return "no_reference"
        elif slug == "ifevalg":
            prompt = first(r["messages"])
            if self.issues(r["ground_truth"]):
                return "official_constraint_issue"
            bundle = self.parse(r["ground_truth"])
            ref = dict(
                instruction_id_list=bundle["instruction_id"], kwargs=bundle["kwargs"]
            )
        elif slug == "nemotron_if":
            prompt = r["prompt"]
            ref = dict(instruction_id_list=r["instruction_id_list"], kwargs=r["kwargs"])
            if not ref["instruction_id_list"] or len(ref["instruction_id_list"]) != len(
                ref["kwargs"]
            ):
                return "invalid_constraints"
        elif slug == "structured":
            params = r["responses_create_params"]
            prompt = first(params["input"])
            if any(m["role"] not in ("user", "system") for m in params["input"]):
                return "non_initial_history"
            system = [m["content"] for m in params["input"] if m["role"] == "system"]
            prompt = "\n\n".join(
                m["content"] for m in params["input"] if m["role"] == "user"
            )
            if system:
                extra["system_prompt"] = "\n".join(system)
            ref = {k: r[k] for k in ("schema_type", "schema_str")}
            if not all(ref.values()):
                return "no_schema"
            if not self.indexing:
                n = len(self.tokenizer.encode_ordinary(prompt))
                extra.update(
                    tokenizer="o200k_base",
                    token_count=n,
                    long_document=32768 <= n <= 131072,
                )
        elif slug in ("deepmath", "science_open"):
            if slug == "deepmath":
                if not float(r["difficulty"]) >= (7 if self.round3 else 5):
                    return "difficulty"
                extra["difficulty"] = r["difficulty"]
                prompt = r["question"]
                value = r["final_answer"]
            else:
                messages = r["responses_create_params"]["input"]
                prompt = first(messages)
                systems = [m["content"] for m in messages if m["role"] == "system"]
                if systems:
                    extra["system_prompt"] = "\n\n".join(systems)
                value = r["expected_answer"]
            ref = dict(answer=answer(value))
            if slug == "science_open":
                ref.update(input=messages, template_metadata=r["template_metadata"])
            if not ref["answer"]:
                return "no_reference"
        elif slug == "swe_smith":
            cid = r["instance_id"]
            prompt = r["problem_statement"]
            if original_repo(r["repo"]) in BLOCK.repos:
                return "repository_overlap"
            extra.update(repo=r["repo"], image_name=r["image_name"])
            ref = {k: r[k] for k in ("patch", "FAIL_TO_PASS", "PASS_TO_PASS")}
            if not ref["patch"] or not ref["FAIL_TO_PASS"]:
                return "invalid_tests"
        elif slug == "ultraterminal":
            why = ultra.reason(r, BLOCK.tasks)
            if why:
                return why
            cid = r["task_id"]
            prompt = r["instruction"]
            archive = self.archives.get(cid, {})
            if "sha256" not in archive:
                raise RuntimeError("task archive pending")
            require(digest(D / "ultra" / (cid + ".tar")) == archive["sha256"])
            import tarfile

            with tarfile.open(D / "ultra" / (cid + ".tar")) as tar:
                prompt = tar.extractfile("instruction.md").read().decode()
            require(
                prompt.strip().splitlines() == r["instruction"].strip().splitlines(),
                "instruction mismatch",
            )
            ref = dict(archive_sha256=archive["sha256"])
            extra.update(pool=r["pool"], docker_image=r["docker_image"])
        elif slug == "deepcoder":
            prompt = r["problem"]
            if not self.indexing and re.search("interactive", prompt, re.I):
                return "interactive"
            try:
                ref = code_reference(r)
            except (ValueError, TypeError, KeyError):
                return "invalid_tests"
            if not ref:
                return "invalid_tests"
            tests = (
                json.loads(r["tests"]) if isinstance(r["tests"], str) else r["tests"]
            )
            if split == "lcbv5" and ref["fn_name"]:
                tests = [
                    dict(t, metadata=dict(func_name=ref["fn_name"])) for t in tests
                ]
            ref = dict(source=split, tests=tests, fn_name=ref["fn_name"])
            if r.get("starter_code"):
                prompt += "\n\n" + r["starter_code"]
        elif slug == "finevision":
            if not r["texts"] or len(r["images"] or []) != 1:
                return "not_single_image"
            image = r["images"][0]["bytes"]
            with Image.open(io.BytesIO(image)) as im:
                if min(im.size) < 256:
                    return "small_image"
            first_pair = r["texts"][0]
            prompt = first_pair["user"]
            ref = dict(answer=answer(first_pair["assistant"]))
            if not ref["answer"]:
                return "no_reference"
            extra.update(
                image_path=str(Path("data/raw") / p.relative_to(RAW)),
                image_row=i,
                image_sha256=hashlib.sha256(image).hexdigest(),
            )
        else:
            raise ValueError("unknown source")
        if not isinstance(prompt, str) or not prompt.strip():
            return "empty"
        # The restricted alignment index is input to classification only. No
        # entry becomes a rollout candidate until semantic review, including
        # removal of actionable weapons and high-risk biological workflows.
        if not self.indexing:
            why = reject(prompt)
            if why:
                return why
            if sensitive(
                json.dumps([ref, extra.get("system_prompt", "")], ensure_ascii=False)
            ):
                return "safety_quarantine"
        if slug in ("arena", "workplace", "finevision"):
            key = extra.get("image_sha256") or hashlib.sha256(prompt.encode()).digest()
            if key in self.seen:
                return "duplicate"
            self.seen.add(key)
        row = dict(id=cid, prompt=prompt, reference=ref, split=split, **extra)
        if BLOCK.hits(exposed(row)):
            return "blacklist"
        return row


def audit_row(slug, row):
    require(
        not reject(row["prompt"]) and not BLOCK.hits(exposed(row)),
        "text overlap or exclusion",
    )
    if slug == "swe_smith":
        require(original_repo(row["repo"]) not in BLOCK.repos)
    if slug == "ultraterminal":
        require(
            row["id"] not in BLOCK.tasks
            and row["split"] in ("hard", "cyber", "knowledge_work")
        )
    if slug in BUCKET4:
        require(not has_tools(row))


def document_filter(slug, source, tmp, out, kept=None):
    """Apply the full-input pass separately so historical Arena screening IDs stay stable."""
    hits = []
    with tmp.open("wb") as dst, source.open("rb") as src:
        for line in src:
            row = json.loads(line)
            hit = not BLOCK.documents.isdisjoint(windows(exposed(row)))
            if hit:
                hits.append(row["id"])
            if kept is not None:
                if row["id"] not in kept:
                    continue
                kept.remove(row["id"])
            if not hit:
                dst.write(line)
    if kept is not None:
        require(not kept, "unknown screening id")
    if slug == "arena":
        exclusions = D / "arena_document_exclusions.json"
        if exclusions.exists():
            require(json.loads(exclusions.read_text()) == hits, "exclusion drift")
        else:
            dump(exclusions, hits)
        out["document_exclusions_sha256"] = digest(exclusions)
    out.update(aa_lcr_full_input=BLOCK.document_proof, document_excluded=len(hits))


def publish(slug, tmp, target, *, pending=False):
    seen = set()
    for row in rows(tmp):
        require(row["id"] not in seen, "duplicate id")
        seen.add(row["id"])
        audit_row(slug, row)
        if not pending:
            require(
                BLOCK.documents.isdisjoint(windows(exposed(row))), "document overlap"
            )
    sha = digest(tmp)
    if target.exists():
        require(digest(target) == sha, "published pool drift")
    if target.exists():
        tmp.unlink()
    else:
        tmp.replace(target)
    result = dict(count=len(seen), sha256=sha, rescan_hits=0, choice_filter_hits=0)
    if not pending:
        result["document_rescan_hits"] = 0
    if slug in BUCKET4:
        result["tool_definition_hits"] = 0
    if slug == "swe_smith":
        result["blocked_repository_hits"] = 0
    if slug == "ultraterminal":
        result.update(blocked_task_hits=0, coding_hits=0)
    return result


def checked_screen(pending):
    path = HERE.parent / "checks/screen-final.json"
    proof = json.loads(path.read_text())
    decisions = D / "arena_kept.json"
    ids = json.loads(decisions.read_text())
    counts = proof["counts"]
    require(
        isinstance(ids, list)
        and ids == sorted(set(ids))
        and proof["source"] == pending["sha256"]
        and proof["kept_sha256"] == digest(decisions)
        and sum(counts.values()) == pending["count"]
        and counts.get("KEEP", 0) == len(ids),
        "screen evidence mismatch",
    )
    return set(ids), digest(path)


def build(slug):
    require(slug != "dr_tulu2", "use data/active.py for DR")
    POOL.mkdir(exist_ok=True)
    target = POOL / (slug + ".jsonl")
    pending = D / "arena_pending.jsonl"
    stats = collections.defaultdict(collections.Counter)
    out = dict(blacklist_sha256=digest(HERE / "blacklist.json"), splits=stats)
    try:
        extract = Extract(slug)
        tmp = D / (slug + ".part")
        with tmp.open("w") as f:
            for split, p, i, r in raw(slug):
                count = stats[split]
                count["raw"] += 1
                obj = extract(split, p, i, r)
                if isinstance(obj, str):
                    count[obj] += 1
                    continue
                try:
                    encoded = json.dumps(
                        obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                    )
                    encoded.encode("utf-8")
                except (ValueError, UnicodeError):
                    if slug != "deepcoder":
                        raise
                    count["invalid_test_encoding"] += 1
                    continue
                print(encoded, file=f)
                count["eligible"] += 1
        if slug == "deepcoder":
            require(
                {s: c["raw"] for s, c in stats.items()}
                == {"primeintellect": 16252, "taco": 7436, "lcbv5": 599},
                "source count",
            )
        if slug == "finevision":
            require(
                {s: c["raw"] for s, c in stats.items()}
                == {
                    "chartqa": 18265,
                    "docvqa": 10189,
                    "infographic_vqa": 4394,
                    "textvqa": 21943,
                },
                "source count",
            )
        if slug in ("dr_tulu2", "deepmath"):
            require(
                sum(x["raw"] for x in stats.values())
                == {"dr_tulu2": 1331, "deepmath": 103022}[slug],
                "source count",
            )
        final = D / (slug + ".filtered")
        if slug == "arena":
            out["pending"] = publish(slug, tmp, pending, pending=True)
            decisions = D / "arena_kept.json"
            if not decisions.exists():
                document_filter(slug, pending, final, out, set())
                final.unlink()
                return dict(out, status="screen_pending")
            keep, out["screen_receipt_sha256"] = checked_screen(out["pending"])
            out["decisions_sha256"] = digest(decisions)
            out["screen_not_kept"] = out["pending"]["count"] - len(keep)
            document_filter(slug, pending, final, out, keep)
        else:
            document_filter(slug, tmp, final, out)
            tmp.unlink()
        result = publish(slug, final, target)
        return dict(out, **result, status="accepted" if result["count"] else "empty")
    except Exception as exc:
        stack = traceback.extract_tb(exc.__traceback__)
        return dict(
            out,
            status="blocked",
            error=type(exc).__name__,
            location=[f"{Path(s.filename).name}:{s.lineno}" for s in stack[-4:]],
        )


def locked_build(slug):
    with (D / (slug + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        entry = build(slug)
        path = HERE / "audit.json"
        with (D / "audit.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            status = json.loads(path.read_text()) if path.exists() else {}
            dump(path, status | {slug: entry})
        return entry["status"]


def length_profile():
    """Count input tokens before any filtering, including historical turns as an upper-bound check."""
    import tiktoken

    os.environ["TIKTOKEN_CACHE_DIR"] = str(D / "tokenizer")
    encoding = tiktoken.get_encoding("o200k_base")
    pool = POOL / "structured.jsonl"
    proof = {"tokenizer": "o200k_base", "pool_sha256": digest(pool), "raw": {}}

    def record(stats, n):
        stats["count"] += 1
        stats["max_tokens"] = max(stats["max_tokens"], n)
        stats["32k_to_128k"] += int(32768 <= n <= 131072)

    for split, _, _, r in raw("structured"):
        stats = proof["raw"].setdefault(split, collections.Counter())
        text = "\n\n".join(m["content"] for m in r["responses_create_params"]["input"])
        record(stats, len(encoding.encode_ordinary(text)))
    proof["retained"] = collections.Counter()
    for row in rows(pool):
        text = "\n\n".join(x for x in (row.get("system_prompt"), row["prompt"]) if x)
        record(proof["retained"], len(encoding.encode_ordinary(text)))
    dump(HERE / "lengths.json", proof)


def verify_delivery():
    """Reconcile immutable pool, sample, archive and source receipts without model calls."""
    import unittest

    import test_data
    from blacklist import sample
    from clean import verify_clean
    from freeze import RAW, SOURCES, include, metadata, verify

    results = unittest.TextTestRunner().run(
        unittest.defaultTestLoader.loadTestsFromModule(test_data)
    )
    require(results.wasSuccessful())
    receipt = dict(
        controls=results.testsRun,
        question_windows=len(BLOCK.grams),
        document_windows=len(BLOCK.documents),
        deep_repositories=len(BLOCK.repos),
        terminal_tasks=len(BLOCK.tasks),
        verified_files=0,
        verified_bytes=0,
        pools={},
        pending=[],
    )
    manifest = json.loads((HERE / "blacklist.json").read_text())
    for slug, n, strata in [
        ("automation", 20, 6),
        ("mmmu_pro", 10, 30),
        ("browsecomp", 150, 1),
    ]:
        groups = collections.defaultdict(list)
        for r in rows(D / "blacklist" / (slug + ".jsonl")):
            groups[r["group"]].append(r["id"])
        require((D / "samples" / (slug + ".json")).is_file())
        require(sample(slug, groups, n, strata) == manifest[slug]["sample"])
    require(
        digest(D / "browsecomp.jsonl") == manifest["browsecomp"]["decrypted_sha256"]
    )
    downloads = json.loads((HERE / "downloads.json").read_text())
    complete = 0
    for repo, prefix in SOURCES.items():
        item = downloads.get(repo, {})
        if (
            not item.get("expected")
            or item.get("verified") != item["expected"]
            or item.get("failed")
        ):
            receipt["pending"].append(repo)
            continue
        require(item["revision"].startswith(prefix))
        require(
            digest(D / "manifests" / repo.replace("/", "__")) == item["manifest_sha256"]
        )
        files = json.loads((D / "manifests" / repo.replace("/", "__")).read_text())
        meta = metadata(repo)
        require(meta["sha"] == item["revision"])
        selected = {
            x["rfilename"]: x for x in meta["siblings"] if include(repo, x["rfilename"])
        }
        require(len(selected) == item["expected"] and set(files) == set(selected))
        for name, raw_file in selected.items():
            path = RAW / repo / name
            require(
                files[name]["bytes"] == raw_file["size"]
                and path.stat().st_mode & 0o777 == 0o600
                and verify(path, raw_file) == files[name]["sha256"]
            )
            receipt["verified_files"] += 1
            receipt["verified_bytes"] += raw_file["size"]
        complete += 1
    receipt["verified_repositories"] = complete
    audit = json.loads((HERE / "audit.json").read_text())
    for slug in SLUGS:
        entry = audit.get(slug, {})
        if entry.get("status") != "accepted" or entry.get("document_rescan_hits") != 0:
            receipt["pending"].append(slug)
            continue
        require(entry["blacklist_sha256"] == digest(HERE / "blacklist.json"))
        require(
            entry["aa_lcr_full_input"] == BLOCK.document_proof
            and entry["rescan_hits"] == entry["choice_filter_hits"] == 0
        )
        if slug in BUCKET4:
            require(entry["tool_definition_hits"] == 0)
        if slug == "ultraterminal":
            packed = json.loads((HERE / "ultra.json").read_text())
            require(
                not packed["errors"]
                and packed["packed"]
                == sum(s.get("eligible", 0) for s in packed["splits"].values())
            )
            require(digest(D / "ultra_manifest.json") == packed["manifest_sha256"])
        if slug == "structured":
            require(
                json.loads((HERE / "lengths.json").read_text())["pool_sha256"]
                == entry["sha256"]
            )
        p = POOL / (slug + ".jsonl")
        require(digest(p) == entry["sha256"] and p.stat().st_mode & 0o777 == 0o600)
        counts = collections.Counter()
        for row in rows(p):
            label = row["split"]
            if slug == "structured":
                label = row["reference"]["schema_type"] + (
                    "-32k-128k" if row["long_document"] else "-other"
                )
            if slug == "deepcoder":
                label += "-function" if row["reference"]["fn_name"] else "-stdio"
            if slug == "swe_smith":
                require(original_repo(row["repo"]) not in BLOCK.repos)
                require(
                    row["repo"].split("/")[1].replace("__", "_1776_", 1).lower()
                    in row["image_name"].lower()
                )
            if slug == "ultraterminal":
                require(row["id"] not in BLOCK.tasks and label != "coding")
                require(
                    digest(D / "ultra" / (row["id"] + ".tar"))
                    == row["reference"]["archive_sha256"]
                )
            counts[label] += 1
        require(sum(counts.values()) == entry["count"])
        for split in entry["splits"].values():
            require(sum(split.values()) == 2 * split["raw"])
        if slug != "arena":
            require(
                sum(c.get("eligible", 0) for c in entry["splits"].values())
                - entry["document_excluded"]
                == entry["count"]
            )
        else:
            keep, screen_digest = checked_screen(entry["pending"])
            require(screen_digest == entry["screen_receipt_sha256"])
            require(digest(D / "arena_kept.json") == entry["decisions_sha256"])
            require(digest(D / "arena_pending.jsonl") == entry["pending"]["sha256"])
            require(
                digest(D / "arena_document_exclusions.json")
                == entry["document_exclusions_sha256"]
            )
            excluded = set(
                json.loads((D / "arena_document_exclusions.json").read_text())
            )
            require({r["id"] for r in rows(p)} == keep - excluded)
        receipt["pools"][slug] = dict(
            count=entry["count"], coverage=counts, sha256=entry["sha256"]
        )
    receipt["historical_pools"] = receipt.pop("pools")
    verify_clean(receipt)
    receipt["receipts"] = {
        name: digest(HERE / name)
        for name in (
            "blacklist.json",
            "audit.json",
            "downloads.json",
            "ultra.json",
            "lengths.json",
            "clean.json",
        )
    }
    dump(HERE / "delivery.json", receipt)
    return not receipt["pending"]


def run():
    global BLOCK
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("slugs", nargs="*")
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=5)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--lengths", action="store_true")
    args = parser.parse_args()
    if args.lengths:
        length_profile()
        return True
    names = args.slugs or [s for s in SLUGS if s != "dr_tulu2"]
    require(len(names) == len(set(names)) and set(names) <= set(SLUGS))
    BLOCK = Blacklist()
    if args.verify:
        return verify_delivery()
    status = {}
    with cf.ProcessPoolExecutor(
        min(args.workers, len(names)), mp_context=multiprocessing.get_context("fork")
    ) as ex:
        jobs = {ex.submit(locked_build, slug): slug for slug in names}
        for job in cf.as_completed(jobs):
            slug = jobs[job]
            status[slug] = job.result()
            print(slug, status[slug], flush=True)
    return all(status[s] == "accepted" for s in names)


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(not run())
