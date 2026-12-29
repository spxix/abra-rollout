"""MuSiQue-Ans. Require both exact matches and verified retrieval of each supporting paragraph."""

import json
from pathlib import Path
from core.files import encoded, sha
from .._answer_json import load_answer
from .._closed import selected_pool
from .._pages import backend, allow_internet, tools, material, function
from ..hotpot import normalize

dependencies = (
    "_answer_json.py",
    "_closed.py",
    "_pages/__init__.py",
    "hotpot/__init__.py",
    "v4_musique/reader.py",
)
metrics = {k: (0, 1) for k in ("score", "answer_em", "support_em", "read_all")}


def prepare(src, lock, wanted=None):
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        files, spec, ref = material(
            row,
            'Return only JSON with "answer" (short answer) and "support" (integer IDs of all and only the necessary paragraphs). Read the supporting paragraphs before answering.',
        )
        search = function(
            "search",
            "Find paragraph IDs and titles by keyword overlap. Use offset 0, 5, 10, ... for more results.",
            "query",
        )
        search["parameters"]["properties"]["offset"] = {"type": "integer", "minimum": 0}
        page = function(
            "read_page", "Read the paragraph with the given integer ID.", "id"
        )
        page["parameters"]["properties"]["id"] = {"type": "integer"}
        files["tools.json"] = encoded([search, page])
        files["reader.py"] = Path(__file__).with_name("reader.py").read_bytes()
        spec["guest"]["mounts"]["reader.py"]["sha256"] = sha(files["reader.py"])
        spec["guest"]["custom_tools"]["sha256"] = sha(files["tools.json"])
        yield row["id"], (files, spec, ref)


def grade(ref, a, files, *, src, lock):
    seen = set()
    for event in a["tool_audit"]:
        if event["name"] == "read_page" and not event["error"]:
            idx = event["args"].get("id")
            if type(idx) == int and ref["hashes"].get(str(idx)) == event["result"]:
                seen.add(idx)
    required = set(ref["support"])
    read = int(required <= seen)
    try:
        pred = load_answer(a["answer"])
        if (
            not isinstance(pred["answer"], str)
            or not isinstance(pred["support"], list)
            or not all(type(i) == int for i in pred["support"])
        ):
            raise ValueError
        exact = int(normalize(pred["answer"]) in {normalize(x) for x in ref["answers"]})
        support = int(set(pred["support"]) == required)
    except (KeyError, TypeError, ValueError, RecursionError):
        return dict(score=0, answer_em=0, support_em=0, read_all=read, label="format")
    return dict(
        score=exact * support * read,
        answer_em=exact,
        support_em=support,
        read_all=read,
        label="answer"
        if not exact
        else "support"
        if not support
        else "unread"
        if not read
        else "pass",
    )
