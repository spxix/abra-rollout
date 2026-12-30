"""OpenResearcher with the publisher's three offline browser actions and exact-answer judge."""

import ast, json
from functools import lru_cache
from pathlib import Path
from backends.abra import require
from core.files import encoded, sha
from .._closed import LOCAL, selected_pool

PIN = "785fd6ba5fcbc068daa4a2f07bbe0964f2983c86"
UPSTREAM = LOCAL / "upstream/openresearcher"
FILES = {
    "data_utils.py": "040db87eb99767d00ee6f39833fd88350557883f8909c16aa5182a551ae9df7d",
    "eval.py": "66b44ba77f0eb345f7c74249cb1595dd99738807c9f35388b9b580d104914585",
    "scripts/deploy_search_service.py": "ca8f7f39d5abbaf87c73d627988510d4f30681465217dea20e2cbb9a5dae303a",
    "backend.py": "23353df3c946613cdb6e11d70011017ffe87eccb300f50036c523602ffb52bee",
}
dependencies = ("_closed.py", "_llm_judge.py", "openresearcher/bridge.py")
backend = "dind"
allow_internet = False


@lru_cache(None)
def official():
    # Only load the canonical constants, snippet renderer and score parser, not upstream services.
    fields = {}
    helper = []
    for path, digest in FILES.items():
        raw = (UPSTREAM / path).read_bytes()
        require(sha(raw) == digest)
        if path == "backend.py":
            continue
        for node in ast.parse(raw).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name in {"DEVELOPER_CONTENT", "TOOL_CONTENT", "GRADER_TEMPLATE"}:
                    require(node.value.func.attr == "strip")
                    fields[name] = ast.literal_eval(node.value.func.value).strip()
                elif name in {"_SMART_DBL_QUOTES", "_FM_PATTERN"}:
                    helper.append(node)
            if isinstance(node, ast.FunctionDef):
                if node.name == "parse_judge_response":
                    env = {}
                    exec(
                        compile(ast.Module(body=[node], type_ignores=[]), path, "exec"),
                        env,
                    )
                    fields["parse"] = env[node.name]
                elif node.name in {
                    "_parse_content",
                    "highlight_snippet_en",
                    "_drop_unpaired_quotes",
                }:
                    helper.append(node)
    require(len(helper) == 5)
    fields["renderer"] = ("\n\n".join(ast.unparse(n) for n in helper) + "\n").encode()
    return fields


@lru_cache(None)
def setup():
    fields = official()
    tools = [d["function"] for d in json.loads(fields["TOOL_CONTENT"])]
    require(
        [t["name"] for t in tools] == ["browser.search", "browser.open", "browser.find"]
    )
    for t in tools:
        t["name"] = t["name"].replace(".", "_")
    files = {
        "tools.json": encoded(tools),
        "system_prompt.md": fields["DEVELOPER_CONTENT"].encode(),
        "bridge.py": Path(__file__).with_name("bridge.py").read_bytes(),
        "renderer.py": fields["renderer"],
    }
    invoke = "python3 /tmp/abra-guest/bridge.py"
    mounts = {
        p: dict(name=p, mode="400", sha256=sha(files[p]))
        for p in ("bridge.py", "renderer.py")
    }
    guest = dict(
        mounts=mounts,
        exports={},
        custom_tools=dict(
            file="tools.json",
            sha256=sha(files["tools.json"]),
            init=invoke + " init",
            invoke=invoke,
        ),
    )
    return files, guest


def material(row):
    import copy

    common, guest = setup()
    files = {**common, "instruction.md": row["prompt"].encode()}
    spec = dict(
        artifact_mode="final_message",
        tools=[],
        timeout_sec=10800,
        system_prompt_sha256=sha(files["system_prompt.md"]),
        guest=copy.deepcopy(guest),
    )
    return files, spec, encoded(dict(question=row["prompt"], **row["reference"]))


def prepare(src, lock, wanted=None):
    require(lock["browser"] == PIN)
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        yield row["id"], material(row)


def judge_payload(ref, answer, model):
    prompt = official()["GRADER_TEMPLATE"].format(
        question=ref["question"], response=answer, correct_answer=ref["answer"]
    )
    return dict(model=model, messages=[dict(role="user", content=prompt)])


def verdict(content):
    parsed = official()["parse"](content)
    require(not parsed["parse_error"] and type(parsed["correct"]) is bool)
    return dict(
        score=int(parsed["correct"]),
        label="correct" if parsed["correct"] else "incorrect",
    )
