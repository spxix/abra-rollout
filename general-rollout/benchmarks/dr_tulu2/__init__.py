"""DR Tulu 2 training prompts, URL tools and reference-bound grading."""

import json, math, sys
from pathlib import Path
from core.files import encoded, read, sha
from .. import _closed
from .._closed import clean_answer, TASK, digest

backend = "dind"
metrics = {"score": None}
dependencies = ("_closed.py", "_llm_judge.py", "dr_tulu2/bridge.py")
ROOT = TASK / "upstream/dr-tulu2/drtulu2-client"
CONFIG = ROOT / "drtulu2/configs/experiments"


def official():
    lock = read(Path(__file__).with_name("source.json"))
    for path, expected in lock["files"].items():
        if digest(ROOT / path) != expected:
            raise ValueError("DR Tulu source mismatch")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from drtulu2 import templates
    from drtulu2.training import rubric_schema

    return templates, rubric_schema


def material(row):
    templates, _ = official()
    split = row["split"]
    name = {"web": "general-web", "finance": "finance", "science": "science"}[split]
    prompts = CONFIG / name / "prompts"
    system, user = templates.render_chat_template(
        read(prompts / "prompt.json"), question=row["prompt"]
    )
    if [system["role"], user["role"]] != ["system", "user"]:
        raise ValueError("unexpected tasks")
    tools = []
    for tool, key in [("search", "query"), ("webterminal", "command")]:
        base = (
            CONFIG / "general-web/prompts"
            if split == "science" and tool == "search"
            else prompts
        )
        tools.append(
            dict(
                name=tool,
                description=(base / (tool + "-description.txt")).read_text().strip(),
                parameters=dict(
                    type="object", properties={key: dict(type="string")}, required=[key]
                ),
            )
        )
    files = {
        "instruction.md": user["content"].encode(),
        "system_prompt.md": system["content"].encode(),
        "tools.json": encoded(tools),
    }
    invoke = "python3 /app/bridge.py " + split
    guest = dict(
        mounts={},
        exports={},
        custom_tools=dict(
            file="tools.json",
            sha256=sha(files["tools.json"]),
            init=invoke + " init",
            invoke=invoke,
        ),
    )
    spec = dict(
        artifact_mode="final_message",
        tools=[],
        timeout_sec=3600,
        max_steps=151,
        system_prompt_sha256=sha(files["system_prompt.md"]),
        guest=guest,
    )
    return files, spec, encoded(dict(question=row["prompt"], **row["reference"]))


def prepare(src, lock, wanted=None):
    path = _closed.clean_pool("dr_tulu2", lock["pool_sha256"])
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            if wanted is None or row["id"] in wanted:
                yield row["id"], material(row)


def judge_payload(ref, answer, model):
    if "rubrics" not in ref:
        return _closed.judge_payload(ref, answer, model)
    templates, api = official()
    answer = clean_answer(answer)
    if not answer.strip() or not ref["question"].strip():
        raise ValueError("missing evidence")
    rubrics = api.normalize_rubrics(ref["rubrics"])
    indexed = "\n\n".join(
        f"rubric_id: {r['rubric_id']}\nallowed_labels: pass, fail\ncriterion: "
        + (api.PENALTY_CONDITION_PREFIX if r["weight"] < 0 else "")
        + r["text"]
        for r in rubrics
    )
    system, user = templates.render_chat_template(
        read(CONFIG / "science/prompts/judge-prompts.json"),
        inputs=ref["question"],
        output=answer,
        indexed_rubrics=indexed,
    )
    # The common judge transport accepts JSON text. Keep all grading instructions,
    # replacing only the output envelope with the official function argument schema.
    system = system["content"].split(
        " Finish with exactly one submit_grouped_judgments", 1
    )[0]
    user, footer = user["content"].rsplit("# REQUIRED FINAL TOOL CALL", 1)
    if api.TOOL_NAME not in footer:
        raise ValueError("unexpected rubric template")
    schema = api.judgment_tool(list(range(len(rubrics))))["function"]["parameters"]
    payload = _closed.payload(
        model,
        system + " Return one JSON object matching this schema: " + json.dumps(schema),
        user,
    )
    payload["max_completion_tokens"] = 8192
    return payload


def verdict_with_reference(ref, content):
    if "rubrics" not in ref:
        return _closed.verdict(content)
    _, api = official()
    rubrics = api.normalize_rubrics(ref["rubrics"])
    message = dict(
        tool_calls=[
            dict(type="function", function=dict(name=api.TOOL_NAME, arguments=content))
        ]
    )
    judgments, missing = api.parse_judgments(message, list(range(len(rubrics))))
    if missing or len(json.loads(content)["judgments"]) != len(rubrics):
        raise ValueError("incomplete rubric judgments")
    result = api.score_rubrics(rubrics, judgments)
    return dict(
        score=result["base_score"],
        label="pass"
        if result["fully_satisfied"]
        else "partial"
        if result["base_score"] > 0
        else "fail",
        weights=[r["weight"] for r in rubrics],
        matched=[judgments[i]["label"] == "pass" for i in range(len(rubrics))],
    )


def valid_metric(key, result):
    if key != "score":
        return False
    value = result[key]
    if "weights" not in result:
        return type(value) is int and value in (0, 1)
    weights, matched = result["weights"], result["matched"]
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or len(weights) != len(matched)
    ):
        return False
    if any(
        type(w) not in (int, float) or not math.isfinite(w) or not w for w in weights
    ) or any(type(x) is not bool for x in matched):
        return False
    denom = sum(w for w in weights if w > 0)
    hits = [w for w, m in zip(weights, matched) if m]
    return (
        denom > 0
        and value
        == (sum(w for w in hits if w > 0) + sum(w for w in hits if w < 0)) / denom
    )
