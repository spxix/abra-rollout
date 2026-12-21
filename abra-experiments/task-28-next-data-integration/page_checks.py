"""Read every page back, verify isolation, scoring and the official control outputs."""

import json
import sys

from admit import DATA, HERE, require, digest
from benchmarks import finqa, hotpot
from benchmarks._pages import material
from benchmarks._pages.reader import answer
from core.files import read, freeze, sha, encoded
from reference_checks import source


def controls(key, full=False):
    if full:
        from full_pool import screened, CHECK, path as location

        path = location(key)
        stream = screened(key)
        meta = read(CHECK / (key + ".screen.json"))
        meta["accepted"] = meta["passed"]
        proof = (
            dict(code=sha(source("finqa", "code/evaluate/evaluate.py").encode()))
            if key == "finqa"
            else {}
        )
        dest = CHECK / (key + ".pages.json")
    else:
        path = DATA / "prepared" / key / "rows.bin"
        meta = read(HERE / "checks" / (key + ".json"))
        require(meta["sha256"] == digest(path))
        if key == "finqa":
            proof = read(HERE / "checks/finqa.publisher.json")
            require(
                proof["sha256"] == meta["sha256"]
                and proof["verified"] == meta["accepted"]
            )
        stream = map(json.loads, path.open("rb"))
        dest = HERE / "checks" / (key + ".controls.json")
    key = key.removesuffix("_literal")
    count = 0
    previous = {}
    report = {}
    for row in stream:
        docs = row["pages"]
        ref = row["reference"]
        files, spec, gold = material(row, "")
        require(
            json.loads(gold) == ref
            and set(spec["guest"]["mounts"]) == {"pages.json", "reader.py"}
            and not spec["tools"]
        )
        require(json.loads(files["pages.json"]) == docs and len(files) == 5)
        require(
            {x["title"] for x in answer(docs, "search", {"query": row["prompt"]})}
            == docs.keys()
        )
        for title, lines in docs.items():
            require(
                [v for _, v in answer(docs, "read_page", {"title": title})] == lines
            )
        for title in previous.keys() - docs.keys():
            require("error" in answer(docs, "read_page", {"title": title}))
        previous = docs
        if key == "finqa":
            n = ref["answer"]
            examples = [
                (str(n), 1),
                (str(n + 1), 0),
                ("", 0),
                ("nan", 0),
                ("1 or 2", 0),
            ]
        else:
            pred = dict(answer=ref["answer"], supporting_facts=ref["support"])
            examples = [
                (json.dumps(pred), 1),
                (json.dumps(dict(pred, answer="incorrect synthetic answer")), 0),
                (json.dumps(dict(pred, supporting_facts=ref["support"][:1])), 0),
                ("", 0),
            ]
        mod = finqa if key == "finqa" else hotpot
        for text, score in examples:
            r = mod.grade(ref, dict(answer=text), {}, src=None, lock=None)
            require(r["score"] == score)
            if key == "hotpot" and r["label"] == "evidence":
                require(0 < r["joint_f1"] < 1 and r["em"] == 1 and r["sp_em"] == 0)
        count += 1
    require(count == meta["accepted"])
    if key == "finqa":
        require(
            finqa.grade({"answer": 0.25}, {"answer": "25%"}, {}, src=None, lock=None)[
                "score"
            ]
            == 1
        )
        report.update(publisher=proof["code"], percent=1)
    else:
        report["publisher"] = sha(source("hotpot", "hotpot_evaluate_v1.py").encode())
        report["missing_support_rejected"] = count
    freeze(
        dest,
        dict(
            sha256=meta["sha256"],
            gold=count,
            nop_rejected=count,
            wrong_rejected=count,
            readback=count,
            case_isolation=True,
            **report,
        ),
    )
    print(key, count)


if __name__ == "__main__":
    controls(sys.argv[1], sys.argv[2:] == ["full"])
