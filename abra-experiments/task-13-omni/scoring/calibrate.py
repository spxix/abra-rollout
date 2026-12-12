"""Run aggregate-only checks. No model calls or private examples in the output."""

from pathlib import Path
import concurrent.futures as cf, hashlib, json, sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "general-rollout"))
from benchmarks import adapter, _validators
from benchmarks._closed import score_answer, clean_answer, RAW, ENV
from core.files import encoded


def pairs():
    yield (
        "ifbench",
        "word_range",
        dict(
            key=1,
            prompt="p",
            instruction_id_list=["count:word_count_range"],
            kwargs=[dict(min_words=2, max_words=2)],
        ),
        "red blue",
        "red",
    )
    yield (
        "deepmath",
        "equivalence",
        dict(answer=r"\frac{1}{2}"),
        r"\boxed{0.5}",
        r"\boxed{2}",
    )
    for i, k in enumerate("ABCDEFGHIJ"):
        yield (
            "mmmu_pro",
            k,
            dict(answer=k, options=[f"option {j}" for j in range(10)]),
            "Answer: " + k,
            "Answer: " + "ABCDEFGHIJ"[(i + 1) % 10],
        )
    for n, k in ((2, "B"), (12, "K"), (12, "L")):
        yield (
            "mmmu_pro",
            f"{n}-{k}",
            dict(answer=k, options=[f"option {j}" for j in range(n)]),
            "Answer: " + k,
            "Answer: A",
        )
    schema = dict(type="object", properties=dict(n=dict(type="integer")))
    for fmt, yes, no in [
        ("json", '{"n":1}', '{"n":"a"}'),
        ("yaml", "n: 1", "n: x"),
        ("xml", "<n>1</n>", "<n>x</n>"),
        ("toml", "n=1", 'n="x"'),
        ("csv", "n\n1", "n\nx"),
    ]:
        target = (
            dict(type="array", items=schema, minItems=1) if fmt == "csv" else schema
        )
        yield (
            "structured",
            fmt,
            dict(schema_type=fmt, schema_str=json.dumps(target)),
            yes,
            no,
        )
    fixtures = json.loads((HERE / "constraints.json").read_text())
    for name, (kwargs, yes, no) in fixtures.items():
        yield (
            "ifevalg",
            name,
            dict(instruction_id_list=[name], kwargs=[kwargs]),
            yes,
            no,
        )
    ids = set()
    with (
        RAW / "nvidia/Nemotron-RL-instruction_following/instruction_following.jsonl"
    ).open() as f:
        for line in f:
            ids.update(json.loads(line)["instruction_id_list"])
    for name in sorted(ids):
        kwargs, yes, no = fixtures[name]
        # NVIDIA counts all lowercase words together. AI2 counts repetitions per word.
        if name == "count:lowercase_counting":
            yes = "red"
        yield (
            "nemotron_if",
            name,
            dict(instruction_id_list=[name], kwargs=[kwargs]),
            yes,
            no,
        )


def test(pair):
    kind, name, ref, yes, no = pair

    def score(answer):
        return score_answer(None, dict(kind=kind), ref, answer)

    a = score("<think>" + no + "</think>\n" + yes)
    b = score("<reasoning_content>" + yes + "</reasoning_content>\n" + no)
    if (a["score"], b["score"]) != (1, 0):
        raise AssertionError((kind, name, a, b))
    if kind == "ifbench":
        if (a["strict"], b["strict"]) != (1, 0) or score("intro\nred blue") != {
            "score": 1,
            "strict": 0,
            "label": "pass",
        }:
            raise AssertionError("loose vs strict")
    if kind == "mmmu_pro" and score("unparseable")["label"] != "extraction_failed":
        raise AssertionError("random fallback")
    return kind, name


def vision():
    import ast, collections
    import pyarrow.parquet as pq
    from benchmarks._closed import source

    mod, lock, _ = adapter("mmmu_pro")
    counts = collections.Counter()
    selected = collections.Counter()
    ids = set()
    h = hashlib.sha256()
    for name in lock["files"]:
        for row in pq.read_table(
            source(lock, name), columns=["options", "answer"]
        ).to_pylist():
            options = row["options"]
            if isinstance(options, str):
                options = ast.literal_eval(options)
            assert 2 <= len(options) <= 12 and row["answer"] in list(
                "ABCDEFGHIJKL"[: len(options)]
            )
            counts[len(options)] += 1
    for cid, (files, spec, ref) in mod.prepare(None, lock):
        assert cid not in ids and spec["tools"] == []
        ids.add(cid)
        (pic,) = spec["images"]
        digest = hashlib.sha256(files[pic["filename"]]).digest()
        assert digest.hex() == pic["sha256"]
        h.update(digest)
        selected[len(json.loads(ref)["options"])] += 1
    assert len(ids) == 300 and sum(counts.values()) == 1730
    (HERE / "vision.json").write_bytes(
        encoded(
            dict(
                full_options=dict(sorted(counts.items())),
                sample_options=dict(sorted(selected.items())),
                sample_sha256=lock["sample_sha256"],
                image_chain=h.hexdigest(),
            )
        )
    )


def check_pool(name):
    """Replay the selected material boundary without calling a model or running candidate code."""
    import base64
    from core.files import freeze, read, sha
    from benchmarks._closed import clean_pool

    sys.path.insert(0, str(HERE.parent))
    import select_cases

    mod, lock, _ = adapter(name)
    path = clean_pool(name, lock.get("pool_sha256"))
    if name == "deepcoder":
        selected = {}
        with path.open() as f:
            for line in f:
                row = json.loads(line)
                selected.setdefault(
                    bool(row["reference"].get("fn_name")), str(row["id"])
                )
                if len(selected) == 2:
                    break
        assert len(selected) == 2
        ids = set(selected.values())
    else:
        ids = set(select_cases.training(name))
    with path.open() as f:
        rows = {str(r["id"]): r for r in map(json.loads, f) if str(r["id"]) in ids}
    checks = {}
    for cid, (files, spec, raw) in mod.prepare(None, lock, ids):
        row = rows.pop(cid)
        ref = json.loads(raw)
        assert (
            not spec["tools"] and sha(files["instruction.md"]) == spec["prompt_sha256"]
        )
        allowed = {"instruction.md", "system_prompt.md"}
        key = name
        if name == "finevision":
            key = row["split"]
            (pic,) = spec["images"]
            allowed.add(pic["filename"])
            image = files[pic["filename"]]
            assert sha(image) == pic["sha256"] == row["image_sha256"]
            assert ref["question"] == files["instruction.md"].decode() == row["prompt"]
            payload = mod.judge_payload(ref, "synthetic", "test")
            url = payload["messages"][-1]["content"][-1]["image_url"]["url"]
            prefix, data = url.split(",", 1)
            assert (
                prefix == "data:" + pic["mime_type"] + ";base64"
                and base64.b64decode(data, validate=True) == image
            )
        elif name == "science_open":
            assert mod.judge_payload(ref, "synthetic", "test")["messages"]
        elif name == "deepcoder":
            assert (
                ref == row["reference"]
                and len(ref["inputs"]) == len(ref["outputs"]) > 0
            )
            key = "function" if ref.get("fn_name") else "stdio"
            assert (
                ref["fn_name"].encode() in files["instruction.md"]
                if key == "function"
                else b"standard input" in files["instruction.md"]
            )
        else:
            if name == "structured":
                key = ref["schema_type"]
            assert score_answer(None, lock, ref, "Synthetic answer.")["score"] in (0, 1)
        assert set(files) <= allowed and key not in checks
        checks[key] = dict(
            files={k: sha(v) for k, v in files.items()}, reference=sha(raw)
        )
    assert not rows and len(checks) == len(ids)
    audit = read(HERE.parent / "data/clean.json")[name]
    freeze(
        HERE / ("clean-" + name + ".json"),
        dict(
            pool_sha256=audit["sha256"],
            material_only=name in ("finevision", "science_open", "deepcoder"),
            checks=checks,
        ),
    )
    print(name, len(checks))


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    assert clean_answer("  text  ") == "  text  "
    assert not any(
        map(
            clean_answer,
            [
                "<think>unclosed",
                "stray</think>text",
                "<think><analysis>x</analysis></think>y",
            ],
        )
    )
    if sys.argv[1:2] == ["--pool"]:
        for name in sys.argv[2:]:
            check_pool(name)
        return
    if sys.argv[1:] == ["--vision"]:
        return vision()
    m, l, _ = adapter("aa_lcr")
    groups = set()
    count = 0
    sizes = []
    h = hashlib.sha256()
    ids = set()
    for cid, g, n, p, ref in m.rows(l):
        groups.add(g)
        count += n
        sizes.append(len(p))
        ids.add(ref["question_id"])
        h.update(hashlib.sha256(p).digest())
        assert len(m.judge_payload(ref, "reply", "test")["messages"]) == 2
    assert len(ids) == len(sizes) == 100 and len(groups) == 30
    report = {
        "aa_lcr": dict(
            questions=len(ids),
            groups=len(groups),
            ordered_documents=count,
            min_bytes=min(sizes),
            max_bytes=max(sizes),
            prompt_chain=h.hexdigest(),
            model_judge="separate online gate",
        )
    }
    m, l, _ = adapter("ifbench")
    _validators.setup("ifbench")
    keys = set()
    rules = set()
    for cid, (_, spec, raw) in m.prepare(None, l):
        ref = json.loads(raw)
        keys.add(ref["key"])
        rules.update(ref["instruction_id_list"])
        assert spec["tools"] == []
        _validators.validate(
            "ifbench", ref, "A short synthetic sentence.\nSecond line."
        )
    assert len(keys) == 300 and len(rules) == 58
    report["ifbench"] = dict(
        questions=len(keys),
        rules=len(rules),
        synthetic_replay=len(keys),
        loose_strict_divergence=True,
    )
    with cf.ThreadPoolExecutor(4) as pool:
        for kind, name in pool.map(test, pairs()):
            report.setdefault(kind, {}).setdefault(
                "opposite_reasoning_pairs", []
            ).append(name)
    import pyarrow.parquet as pq

    sys.path.insert(0, str(ENV / "official/open-instruct"))
    from open_instruct.ifeval_constraints import parse_constraint_bundle

    ids = set()
    total = 0
    table = pq.ParquetFile(
        RAW / "allenai/IF_multi_constraints_upto5/data/train-00000-of-00001.parquet"
    )
    for batch in table.iter_batches(columns=["ground_truth"]):
        for val in batch.column(0).to_pylist():
            ids.update(parse_constraint_bundle(val)["instruction_id"])
            total += 1
    assert ids == set(report["ifevalg"]["opposite_reasoning_pairs"])
    report["ifevalg"].update(source_rows=total, observed_constraints=len(ids))
    (HERE / "calibration.json").write_bytes(encoded(report))
    print({k: len(v.get("opposite_reasoning_pairs", [])) for k, v in report.items()})


if __name__ == "__main__":
    main()
