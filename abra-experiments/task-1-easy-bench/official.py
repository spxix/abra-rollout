"""Build Task 1 inputs and apply the three pinned benchmark protocols offline."""
import ast
import contextlib
import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
import tarfile
import types
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "abra-easy-bench-official"
SOURCES = CACHE / "sources"


def read(path):
    return json.loads(path.read_text())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources(prepare=False):
    for name, source in read(HERE / "sources.json").items():
        path = SOURCES / name
        if not prepare and path.suffix == ".parquet":
            continue
        if prepare and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(source["url"], timeout=90) as response:
                data = response.read()
            if digest(data) != source["sha256"]:
                raise ValueError(f"Unexpected download hash: {name}")
            path.write_bytes(data)
        if digest(path.read_bytes()) != source["sha256"]:
            raise ValueError(f"Source checksum mismatch: {name}")


def definitions(path, names):
    """Load unmodified top-level definitions, skipping training / GPU engine imports."""
    selected = []
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.FunctionDef):
            name = node.name
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        else:
            continue
        if name in names:
            selected.append(node)
    if len(selected) != len(names):
        raise ValueError(f"Missing upstream definitions in {path}")
    module = types.ModuleType(path.stem)
    module.__dict__.update(re=re, json=json, random=random.Random(12345))
    exec(compile(ast.Module(selected, type_ignores=[]), str(path), "exec"), module.__dict__)
    return module


def verify_package(package, archive_name, prefix, paths):
    root = Path(package.__file__).parent
    with tarfile.open(SOURCES / archive_name) as archive:
        base = archive.getmembers()[0].name.split("/")[0]
        for path in paths:
            original = archive.extractfile(f"{base}/{prefix}/{path}").read()
            if (root / path).read_bytes() != original:
                raise ValueError(f"Installed source differs from lock: {package.__name__}/{path}")


class Benchmarks:
    def __init__(self):
        import datasets
        import lighteval
        import lm_eval
        import yaml
        from lm_eval.api.task import ConfigurableTask
        from lighteval.tasks.default_tasks import math_500

        verify_package(lm_eval, "lm-eval.tar.gz", "lm_eval", [
            "tasks/gsm8k/gsm8k-cot.yaml", "api/task.py", "api/samplers.py", "api/metrics.py",
            "filters/extraction.py", "filters/selection.py"])
        verify_package(lighteval, "lighteval.tar.gz", "src/lighteval", [
            "tasks/default_tasks.py", "tasks/default_prompts.py", "metrics/metrics.py", "metrics/metrics_sample.py",
            "metrics/utils/extractive_match_utils.py", "metrics/utils/math_comparison.py"])

        class LocalGsm(ConfigurableTask):
            def download(self, dataset_kwargs=None):
                rows = [json.loads(s) for s in (SOURCES / "gsm8k.jsonl").read_text().splitlines()]
                self.dataset = datasets.DatasetDict(test=datasets.Dataset.from_list(rows))

        cfg = yaml.safe_load((Path(lm_eval.__file__).parent / "tasks/gsm8k/gsm8k-cot.yaml").read_text())
        self.gsm = LocalGsm(config=cfg)
        self.math = math_500
        self.math_metric = next(m.sample_level_fn for m in math_500.metric
                                if m.metric_name == "math_pass@1:1_samples")
        self.mmlu = definitions(SOURCES / "evaluate_from_local.py", {
            "choices", "preprocess", "select_by_category", "format_cot_example",
            "generate_cot_prompt", "extract_answer", "extract_again", "extract_final", "save_res"})

    def score_gsm(self, doc, text):
        original = text
        for stop in self.gsm.config.generation_kwargs["until"]:
            text = text.split(stop, 1)[0]
        item = types.SimpleNamespace(doc=doc, resps=[text], filtered_resps={})
        for pipeline in self.gsm._filters:
            pipeline.apply([item])
        metrics = {name: {"extracted": value,
                       "correct": bool(self.gsm.process_results(doc, [value])["exact_match"])}
                for name, value in item.filtered_resps.items()}
        stop = next((s for s in self.gsm.config.generation_kwargs["until"] if original[len(text):].startswith(s)), None)
        return metrics, {"stop": stop, "characters": len(text), "sha256": digest(text.encode())}


def freeze(name, obj):
    path = HERE / name
    data = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()
    if path.exists() and path.read_bytes() != data:
        raise ValueError(f"Refusing to replace frozen {path}")
    if not path.exists():
        path.write_bytes(data)
    return digest(data)


def prepare():
    import duckdb

    sources(prepare=True)
    api = Benchmarks()
    items = read(HERE / "references.json").values()
    gsm = [json.loads(line) for line in (SOURCES / "gsm8k.jsonl").read_text().splitlines()]
    math = {r["unique_id"]: r for r in map(json.loads, (SOURCES / "math500.jsonl").read_text().splitlines())}
    mirror = {r["unique_id"]: r for r in map(json.loads, (SOURCES / "lighteval-math500.jsonl").read_text().splitlines())}
    with duckdb.connect() as con:
        def records(name):
            rows = con.execute("SELECT * FROM read_parquet(?)", [str(SOURCES / name)])
            fields = [col[0] for col in rows.description]
            return api.mmlu.preprocess([dict(zip(fields, row)) for row in rows.fetchall()])

        test = {str(r["question_id"]): r for r in records("test.parquet")}
        validation = records("validation.parquet")
    refs, cases = {}, []
    for item in items:
        sid, bench = item["source_id"], item["benchmark"]
        ref = {key: item[key] for key in ("id", "benchmark", "group", "source_id", "gold")}
        if bench == "gsm8k":
            row = gsm[int(sid) - 1]
            query = api.gsm.fewshot_context(row, num_fewshot=8)
            ref["answer"] = row["answer"]
            gold = api.gsm.doc_to_target(row)
        elif bench == "math500":
            row = math[sid]
            if any(row[k] != mirror[sid][k] for k in ("problem", "solution", "answer", "unique_id")):
                raise ValueError(f"MATH-500 mirror mismatch: {sid}")
            doc = api.math.prompt_function(row, "math_500")
            query = doc.query
            ref["solution"] = doc.choices[0]
            gold = row["answer"]
        else:
            row = test[sid]
            if row["category"] != item["group"] or row["options"] != item["options"]:
                raise ValueError(f"MMLU-Pro source changed: {sid}")
            with contextlib.chdir(SOURCES):
                query = api.mmlu.generate_cot_prompt(validation, row, 5)
            ref.update(options=row["options"], answer_index=row["answer_index"],
                       validation_ids=[v["question_id"] for v in validation if v["category"] == row["category"]][:5])
            assert len(ref["validation_ids"]) == 5 and chr(65 + ref["answer_index"]) == row["answer"]
            gold = row["answer"]
        if gold != item["gold"]:
            raise ValueError(f"Reference mismatch: {sid}")
        cases.append({"id": item["id"], "query": query})
        refs[item["id"]] = ref

    hashes = {"cases": freeze("cases.json", cases), "references": freeze("references.json", refs)}
    config = api.gsm.config
    hashes["protocols"] = {
        "gsm8k": {"task": config.task, "version": config.metadata["version"], "fewshot": config.num_fewshot,
                  "sampler": config.fewshot_config["sampler"],
                  "ordered_demo_sha256": [digest(json.dumps(sample, sort_keys=True, ensure_ascii=False).encode())
                                          for sample in config.fewshot_config["samples"]],
                  "generation_kwargs": config.generation_kwargs, "primary": "exact_match,flexible-extract",
                  "secondary": "exact_match,strict-match", "source": "lm-eval.tar.gz"},
        "math500": {"task": api.math.name, "version": api.math.version, "fewshot": 0,
                    "metric": "math_pass@1:1_samples", "generation_size": api.math.generation_size,
                    "gold_field": "solution", "source": "lighteval.tar.gz"},
        "mmlu-pro": {"fewshot": 5, "order": "validation file, same category",
                     "prompt": "generate_cot_prompt", "extract": "extract_answer",
                     "metric": "save_res", "fallback_seed": 12345, "source": "evaluate_from_local.py"},
    }
    freeze("hashes.json", hashes)


def score(rows, refs, api):
    if [r["id"] for r in rows] != list(refs):
        raise ValueError("Expected one row per frozen case, in manifest order")
    grades, subjects = [], {}
    for row in rows:
        ref = refs[row["id"]]
        text = row.get("answer")
        ready = row["answer_status"] == "ready" and isinstance(text, str) and bool(text.strip())
        result = {k: row[k] for k in ("id", "sample", "runId", "sessionId", "taskId", "state", "model_ids", "providers", "thinking_blocks", "tool_calls")}
        result.update(benchmark=ref["benchmark"], gold=ref["gold"], ready=ready,
                      answer_sha256=digest(text.encode()) if isinstance(text, str) else None,
                      extracted=None, correct=False)
        if ready:
            if ref["benchmark"] == "gsm8k":
                metrics, result["verifier_input"] = api.score_gsm({"answer": ref["answer"]}, text)
                primary = metrics["flexible-extract"]
                result["filters"] = metrics
                result["extracted"] = None if primary["extracted"] == "[invalid]" else primary["extracted"]
                result["correct"] = primary["correct"]
            elif ref["benchmark"] == "math500":
                gold = ref["solution"]
                normalized = api.math_metric.__self__.get_processed_pred(text)
                result["extracted"] = [str(value) for value in normalized] or None
                result["correct"] = bool(api.math_metric(golds=[gold], predictions=[text]))
            else:
                visible, stop, _ = text.partition("Question:")
                result["verifier_input"] = {"stop": stop or None, "characters": len(visible), "sha256": digest(visible.encode())}
                with contextlib.redirect_stdout(io.StringIO()):
                    result["extracted"] = api.mmlu.extract_answer(visible)
                item = dict(pred=result["extracted"], options=ref["options"], answer=ref["gold"],
                            answer_index=ref["answer_index"])
                subjects.setdefault(ref["group"], []).append((item, result))
        grades.append(result)

    # eval_cot calls save_res twice per subject and returns the second counts.
    # Replay that pass row-wise with the identical RNG state to attribute each point.
    rng = api.mmlu.random
    rng.seed(12345)
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "predictions.json"
        for subject in sorted(subjects):
            pairs = sorted(subjects[subject], key=lambda p: int(refs[p[1]["id"]]["source_id"]))
            items = [item for item, _ in pairs]
            api.mmlu.save_res(items, output)
            state = rng.getstate()
            _, correct, _ = api.mmlu.save_res(items, output)
            rng.setstate(state)
            for item, grade in pairs:
                _, point, _ = api.mmlu.save_res([item], output)
                grade["correct"] = bool(point)
                grade["random_fallback"] = item["pred"] is None
            assert correct == sum(grade["correct"] for _, grade in pairs)
    summary = {}
    for bench in ("gsm8k", "math500", "mmlu-pro"):
        group = [r for r in grades if r["benchmark"] == bench]
        summary[bench] = dict(planned=len(group), completed=sum(r["state"] == "completed" for r in group),
                              ready=sum(r["ready"] for r in group), correct=sum(r["correct"] for r in group),
                              no_extraction=sum(r["ready"] and r["extracted"] is None for r in group),
                              random_fallbacks=sum(r.get("random_fallback", False) for r in group))
    return grades, summary
