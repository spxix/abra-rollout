"""DR Tulu 2 training prompts, URL tools and reference-bound grading."""

import json, math, sys
from pathlib import Path
from core.files import encoded, read, sha
from .. import _closed
from .._closed import clean_answer, LOCAL, TASK, digest

allow_internet = False
backend = "dind"
metrics = {"score": None}
dependencies = ("_closed.py", "_llm_judge.py", "dr_tulu2/bridge.py")
ROOT = LOCAL / "upstream/dr-tulu2/drtulu2-client"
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
        timeout_sec=10800,
        max_steps=151,
        system_prompt_sha256=sha(files["system_prompt.md"]),
        guest=guest,
    )
    return (
        files,
        spec,
        encoded(dict(question=row["prompt"], split=split, **row["reference"])),
    )


def enabled(split):
    return split in read(Path(__file__).with_name("source.json"))["active_splits"]


def active_rows(lock, wanted=None):
    stream = _closed.selected_pool("dr_tulu2", lock, wanted)
    allowed = read(Path(__file__).with_name("source.json"))["active_splits"]
    for line in stream:
        row = json.loads(line)
        if row["split"] in allowed:
            yield row


def prepare(src, lock, wanted=None):
    rows = [row for row in active_rows(lock, wanted) if wanted is None or row["id"] in wanted]
    if wanted is not None and {row["id"] for row in rows} != set(wanted):
        raise ValueError("requested DR subset or sample is inactive")
    for row in rows:
        yield row["id"], material(row)


def judge_payload(ref, answer, model, *, pending=None):
    if "rubrics" not in ref:
        return short_payload(ref, answer, model)
    templates, api = official()
    answer = clean_answer(answer)
    if not answer.strip() or not ref["question"].strip():
        raise ValueError("missing evidence")
    rubrics = api.normalize_rubrics(ref["rubrics"])
    if pending is None:
        pending = list(range(len(rubrics)))
    indexed = "\n\n".join(
        f"rubric_id: {r['rubric_id']}\nallowed_labels: pass, fail\ncriterion: "
        + (api.PENALTY_CONDITION_PREFIX if r["weight"] < 0 else "")
        + r["text"]
        for r in rubrics
        if r["rubric_id"] in pending
    )
    system, user = templates.render_chat_template(
        read(CONFIG / "science/prompts/judge-prompts.json"),
        inputs=ref["question"],
        output=answer,
        indexed_rubrics=indexed,
    )
    return dict(
        model=model,
        messages=[system, user],
        tools=[api.judgment_tool(pending)],
        tool_choice=dict(type="function", function=dict(name=api.TOOL_NAME)),
    )


def short_api(ref):
    import ast, re
    from typing import Any

    official()
    base = ROOT / "drtulu2"
    tree = ast.parse((base / "training/judging.py").read_bytes())
    cls = next(
        n
        for n in tree.body
        if isinstance(n, ast.ClassDef) and n.name == "BrowseCompJudgeRubric"
    )
    methods = [
        n
        for n in cls.body
        if getattr(n, "name", None) in ("_parse_extraction", "_parse_verdict")
    ]
    for n in methods:
        n.decorator_list = []
    protocol = ast.parse((base / "training/protocol.py").read_bytes())
    tree.body = methods + [
        n
        for n in protocol.body
        if getattr(n, "name", None) == "format_reference_answer"
    ]
    api = dict(re=re, json=json, Any=Any)
    exec(compile(tree, "judging.py", "exec"), api)
    path = (
        CONFIG / "finance/prompts/judge-prompts.json"
        if ref.get("split") == "finance"
        else base / "prompts/browsecomp-judge.json"
    )
    return read(path), api


def short_payload(ref, answer, model, *, extracted=False):
    prompts, api = short_api(ref)
    if extracted:
        text = prompts["BROWSECOMP_EXTRACTED_ANSWER_CORRECTNESS_JUDGE_PROMPT"].format(
            question=ref["question"],
            correct_answer=api["format_reference_answer"](ref["answer"]),
            response=answer,
        )
    else:
        text = prompts["BROWSECOMP_ANSWER_EXTRACTION_PROMPT"].format(
            question=ref["question"], response=answer
        )
    return dict(
        model=model,
        messages=[dict(role="user", content=text)],
    )


def next_judgment(ref, content, model, stage):
    _, api = short_api(ref)
    if stage == 0:
        answer = api["_parse_extraction"](content)
        if not answer:
            return dict(score=0, label="extraction_failed"), None
        return None, short_payload(ref, answer, model, extracted=True)
    value = int(api["_parse_verdict"](content))
    return dict(score=value, label="correct" if value else "incorrect"), None


def tool_verdict(ref, message, judgments):
    _, api = official()
    rubrics = api.normalize_rubrics(ref["rubrics"])
    pending = [i for i in range(len(rubrics)) if i not in judgments]
    valid, missing = api.parse_judgments(message, pending)
    judgments.update(valid)
    if missing:
        return None, missing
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
    ), []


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
