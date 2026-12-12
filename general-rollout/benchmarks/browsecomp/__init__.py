"""BrowseComp-Plus official prompts and verdict parser, restricted to the frozen sample."""

import ast, json, re
from pathlib import Path
from functools import lru_cache
from .._closed import TASK, clean_answer, digest
from core.files import encoded, read, sha

backend = "dind"
dependencies = ("_closed.py", "_llm_judge.py", "browsecomp/bridge.py")
tools = ["search", "get_document"]


@lru_cache
def official():
    lock = read(Path(__file__).with_name("source.json"))
    env = {"re": re}
    for path, pins in lock["code"].items():
        p = TASK / "upstream/BrowseComp-Plus" / path
        if digest(p) != pins["sha256"]:
            raise ValueError("official source drift")
        tree = ast.parse(p.read_text())
        tree.body = [
            n
            for n in tree.body
            if (
                isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", None) in pins["names"]
            )
            or (isinstance(n, ast.FunctionDef) and n.name in pins["names"])
        ]
        exec(compile(tree, str(p), "exec"), env)
    return env


def prepare(src, lock, wanted=None):
    sample = TASK / "data/samples/browsecomp.json"
    data = TASK / "data/browsecomp.jsonl"
    if digest(sample) != lock["sample_sha256"] or digest(data) != lock["data_sha256"]:
        raise ValueError("BrowseComp inputs")
    selected = set(read(sample))
    if len(selected) != 150:
        raise ValueError("BrowseComp sample")
    definitions = []
    for name, key, description in [
        (
            "search",
            "query",
            "Perform a search on a knowledge source. Returns top-5 hits with docid, score, and snippet. The snippet contains the document's contents (may be truncated based on token limits).",
        ),
        ("get_document", "docid", "Retrieve a full document by its docid."),
    ]:
        definitions.append(
            dict(
                name=name,
                description=description,
                parameters=dict(
                    type="object",
                    properties={key: dict(type="string")},
                    required=[key],
                    additionalProperties=False,
                ),
            )
        )
    invoke = "python3 /app/bridge.py"
    with data.open() as f:
        for line in f:
            r = json.loads(line)
            cid = str(r["query_id"])
            if cid not in selected or (wanted is not None and cid not in wanted):
                continue
            prompt = official()["QUERY_TEMPLATE"].format(Question=r["query"])
            # Custom tools require a nonempty attachment. The upstream query has no system instructions.
            system = bytes([10])
            files = {
                "instruction.md": prompt.encode(),
                "system_prompt.md": system,
                "tools.json": encoded(definitions),
            }
            guest = dict(
                mounts={},
                custom_tools=dict(
                    file="tools.json",
                    sha256=sha(files["tools.json"]),
                    init=invoke + " init",
                    invoke=invoke,
                ),
                exports={},
            )
            yield (
                cid,
                (
                    files,
                    dict(
                        artifact_mode="final_message",
                        tools=[],
                        timeout_sec=7200,
                        max_steps=100,
                        system_prompt_sha256=sha(system),
                        guest=guest,
                    ),
                    encoded(dict(question=r["query"], answer=r["answer"])),
                ),
            )


def judge_payload(ref, answer, model):
    prompt = official()["create_judge_prompt"](
        ref["question"], clean_answer(answer), ref["answer"]
    )
    return dict(
        model=model,
        temperature=0,
        reasoning_effort="medium",
        messages=[dict(role="user", content=prompt)],
    )


def verdict(content):
    result = official()["parse_judge_response"](content)
    if result["parse_error"]:
        raise ValueError("judge parse")
    return dict(
        score=int(result["correct"]),
        label="correct" if result["correct"] else "incorrect",
        confidence=result["confidence"],
    )
