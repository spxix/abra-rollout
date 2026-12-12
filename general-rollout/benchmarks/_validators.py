"""Isolated Python 3.12 worker for pinned, publisher-supplied validators."""

import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import resource
import signal
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ENV = HERE.parents[1] / ".private/general-rollout/omni"
OFFICIAL = ENV / "official"


def setup(kind):
    def offline(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            raise PermissionError("offline validator")

    sys.addaudithook(offline)
    os.environ.update(
        NLTK_DATA=str(ENV / "nltk"), OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"
    )
    from importlib.metadata import version

    for requirement in (HERE / "validators.txt").read_text().splitlines():
        package, pinned = requirement.split("==")
        if version(package) != pinned:
            raise RuntimeError("validator dependency mismatch")
    lock = json.loads((HERE / "validators.json").read_text())
    for name in lock["uses"].get(kind, []):
        for rel, sha in lock["files"][name].items():
            if hashlib.sha256((OFFICIAL / name / rel).read_bytes()).hexdigest() != sha:
                raise ValueError("changed validator")
        sys.path.insert(0, str(OFFICIAL / name))


def definitions(path, names, scope):
    """Load only named definitions from the checked upstream file, without server startup."""
    tree = ast.parse((OFFICIAL / path).read_text())
    tree.body = [n for n in tree.body if getattr(n, "name", None) in names]
    if {n.name for n in tree.body} != set(names):
        raise ValueError("missing official definitions")
    exec(compile(tree, path, "exec"), scope)
    return scope


def mmmu(ref, answer):
    import numpy as np

    # A failed extraction scores zero. Suppress only the publisher's random guess.
    api = definitions(
        "MMMU/mmmu-pro/evaluate.py",
        {"parse_multi_choice_response", "get_multi_choice_info"},
        dict(np=np, random=SimpleNamespace(choice=lambda _: None)),
    )
    options, letters = api["get_multi_choice_info"](ref["options"])
    if not 2 <= len(letters) <= 12 or ref["answer"] not in letters:
        raise ValueError("invalid options")
    pred = api["parse_multi_choice_response"](answer, letters, options)
    return dict(score=int(pred == ref["answer"]), label=pred or "extraction_failed")


def structured(ref, answer):
    import csv, tomllib, xmltodict, yaml
    from typing import Any, Dict, List, Tuple, Optional
    from enum import StrEnum
    from openapi_schema_validator import validate as validate_against_schema_openapi
    from jsonschema.validators import validator_for

    # Keep the official format coercions and strict schema policy. Omit FastAPI wiring.
    path = "Gym/resources_servers/structured_outputs/app.py"
    tree = ast.parse((OFFICIAL / path).read_text())
    (enum,) = [n for n in tree.body if getattr(n, "name", None) == "SchemaType"]
    (cls,) = [
        n
        for n in tree.body
        if getattr(n, "name", None) == "StructuredOutputsResourcesServer"
    ]
    cls.bases = []
    cls.body = [
        n
        for n in cls.body
        if getattr(n, "name", None)
        in {
            "parse_content",
            "strictify_schema",
            "coerce_xml_types",
            "coerce_csv_types",
            "_coerce_csv_scalar",
            "evaluate_structured_output_response",
        }
    ]
    tree.body = [enum, cls]
    scope = globals() | locals()
    exec(compile(tree, path, "exec"), scope)
    server = scope[cls.name]()
    server.config = SimpleNamespace(xml_coerce_types=True)
    fmt = scope["SchemaType"](ref["schema_type"].lower())
    schema = json.loads(ref["schema_str"])
    server.strictify_schema(schema)
    validator_for(schema).check_schema(schema)
    result, error, _ = server.evaluate_structured_output_response(
        fmt, ref["schema_str"], answer
    )
    if error not in (None, "validation_error", "parse_error", "empty_response"):
        raise ValueError("invalid schema")
    return dict(score=int(result), label=error or "pass")


def instructions(kind, ref, answer):
    from langdetect import DetectorFactory

    DetectorFactory.seed = 0
    ids = ref["instruction_id_list"]
    if not ids or len(ids) != len(ref["kwargs"]):
        raise ValueError("invalid constraints")
    if kind == "ifbench":
        import evaluation_lib as official

        row = official.InputExample(**ref)
        responses = {row.prompt: answer}
        strict = official.test_instruction_following_strict(row, responses)
        loose = official.test_instruction_following_loose(row, responses)
        return dict(
            score=int(loose.follow_all_instructions),
            strict=int(strict.follow_all_instructions),
        )
    if kind == "ifevalg":
        from open_instruct.IFEvalG.instructions_registry import (
            INSTRUCTION_DICT as registry,
        )
    else:
        from verifiable_instructions.instructions_registry import INSTRUCTION_DICT
        from resources_servers.instruction_following.count_unique import (
            CountUniqueChecker,
        )
        from resources_servers.instruction_following.counting_composition import (
            CountingCompositionChecker,
        )

        registry = INSTRUCTION_DICT | {
            "count:count_unique": CountUniqueChecker,
            "count:counting_composition": CountingCompositionChecker,
        }
    if ref.get("grading_mode", "binary") != "binary":
        raise ValueError("nonbinary grading")
    results = []
    for key, kwargs in zip(ids, ref["kwargs"], strict=True):
        check = registry[key](key)
        check.build_description(
            **{k: v for k, v in (kwargs or {}).items() if v is not None}
        )
        results.append(check.check_following(answer))
    return dict(score=int(all(results)))


def math(ref, answer):
    from math_verify import parse, verify, LatexExtractionConfig

    config = [LatexExtractionConfig()]
    gold = ref["answer"].strip().strip("$")
    expected = parse(
        r"\boxed{" + gold + "}", extraction_config=config, fallback_mode="no_fallback"
    )
    if not expected:
        raise ValueError("unparseable math reference")
    actual = parse(answer, extraction_config=config, fallback_mode="no_fallback")
    return dict(score=int(bool(actual) and verify(expected, actual)))


def validate(kind, ref, answer):
    if kind == "deepmath":
        return math(ref, answer)
    if kind == "structured":
        return structured(ref, answer)
    if kind == "mmmu_pro":
        return mmmu(ref, answer)
    if kind not in {"ifbench", "ifevalg", "nemotron_if"}:
        raise ValueError("unknown validator")
    return instructions(kind, ref, answer)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (50, 55))
    signal.alarm(75)
    kind, ref, answer = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        setup(kind)
        result = validate(kind, ref, answer)
    print(json.dumps(result))
