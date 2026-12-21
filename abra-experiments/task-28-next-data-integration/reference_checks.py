"""Independent publisher agreement in a networkless verifier."""

import ast
import json
import sys
from admit import DATA, HERE, archive, require
from core.files import read, sha, freeze, encoded
from probe import verify


def source(key, name):
    with archive(key) as t:
        f = next(f for f in t if f.name.endswith("/" + name))
        return t.extractfile(f).read().decode()


def finqa():
    code = source("finqa", "code/evaluate/evaluate.py")
    subset = "\n".join(
        ast.unparse(n)
        for n in ast.parse(code).body
        if (
            isinstance(n, ast.FunctionDef)
            and n.name
            in ("str_to_num", "process_row", "program_tokenization", "eval_program")
        )
        or (isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "all_ops")
    )
    runner = (
        """import re,json,math,collections,pathlib,copy
"""
        + subset
        + """
rows=json.loads(pathlib.Path("/tests/rows.json").read_bytes())
valid=0
for row in rows:
    invalid,actual=eval_program(program_tokenization(row["program"]),[])
    valid+=int(not invalid and actual==row["answer"])
out=pathlib.Path('/logs/verifier/result.json')
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(dict(count=len(rows),verified=valid)))
"""
    )
    staged = DATA / "prepared/finqa/rows.bin"
    rows = [json.loads(line)["reference"] for line in staged.open("rb")]
    results = verify(
        "finqa-programs", {"runner.py": runner.encode(), "rows.json": encoded(rows)}
    )
    print(results)
    require(results["verified"] == results["count"] == len(rows))
    freeze(
        HERE / "checks/finqa.publisher.json",
        dict(sha256=sha(staged.read_bytes()), code=sha(code.encode()), **results),
    )


def hotpot():
    code = source("hotpot", "hotpot_evaluate_v1.py")
    subset = "\n".join(
        ast.unparse(n)
        for n in ast.parse(code).body
        if isinstance(n, ast.FunctionDef) and n.name != "eval"
    )
    runner = (
        """import re,json,pathlib,string
from collections import Counter
"""
        + subset
        + """
refs=json.loads(pathlib.Path("/tests/rows.json").read_bytes())
valid=0
for ref in refs:
    m=Counter()
    gold=ref["answer"]
    support=ref["support"]
    if not (update_answer(m,gold,gold)==(True,1.,1.) and update_sp(m,support,support)==(1,1.,1.)):continue
    if update_answer(m,"incorrect synthetic answer",gold)[0] or update_sp(m,support[:1],support)!=(0,1.,.5):continue
    valid+=1
out=pathlib.Path('/logs/verifier/result.json')
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(dict(count=len(refs),verified=valid)))
"""
    )
    staged = DATA / "prepared/hotpot/rows.bin"
    refs = [json.loads(line)["reference"] for line in staged.open("rb")]
    results = verify(
        "hotpot-official", {"runner.py": runner.encode(), "rows.json": encoded(refs)}
    )
    print(results)
    require(results["verified"] == results["count"] == len(refs))
    freeze(
        HERE / "checks/hotpot.publisher.json",
        dict(sha256=sha(staged.read_bytes()), code=sha(code.encode()), **results),
    )


if __name__ == "__main__":
    {"finqa": finqa, "hotpot": hotpot}[sys.argv[1]]()
