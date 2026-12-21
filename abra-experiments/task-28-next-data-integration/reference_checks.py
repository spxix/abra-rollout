"""Independent publisher agreement in a networkless verifier."""

import ast
import sys
from admit import archive, require
from core.files import sha, freeze, encoded
from probe import verify
import gzip
from full_pool import CHECK, screened
from admit import digest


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
import gzip
rows=json.loads(gzip.decompress(pathlib.Path("/tests/rows.gz").read_bytes()))
valid=[]
for row in rows:
    try:
        invalid,actual=eval_program(program_tokenization(row["program"]),[])
        valid.append(not invalid and actual==row["answer"])
    except Exception:
        valid.append(False)
out=pathlib.Path('/logs/verifier/result.json')
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(valid))
"""
    )
    verify_all("finqa", code, runner)


def hotpot(label="hotpot"):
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
import gzip
refs=json.loads(gzip.decompress(pathlib.Path("/tests/rows.gz").read_bytes()))
valid=[]
for ref in refs:
    valid.append(False)
    m=Counter()
    gold=ref["answer"]
    support=ref["support"]
    if not (update_answer(m,gold,gold)==(True,1.,1.) and update_sp(m,support,support)==(1,1.,1.)):continue
    if update_answer(m,"incorrect synthetic answer",gold)[0] or update_sp(m,support[:1],support)!=(0,1.,1./len(support)):continue
    valid[-1]=True
out=pathlib.Path('/logs/verifier/result.json')
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(valid))
"""
    )
    verify_all(label, code, runner)


def verify_all(name, code, runner):
    rows = [x["reference"] for x in screened(name)]
    data = {
        "runner.py": runner.encode(),
        "rows.gz": gzip.compress(encoded(rows), mtime=0),
    }
    flags = verify(name + "-full", data, timeout=1200)
    require(len(flags) == len(rows) and all(type(f) is bool for f in flags))
    print(name, len(flags), sum(flags), flush=True)
    freeze(
        CHECK / (name + ".publisher.json"),
        dict(
            valid=flags,
            passed=sum(flags),
            code=sha(code.encode()),
            screen=digest(CHECK / (name + ".screen.json")),
        ),
    )


if __name__ == "__main__":
    {
        "finqa": finqa,
        "hotpot": hotpot,
        "hotpot_literal": lambda: hotpot("hotpot_literal"),
    }[sys.argv[1]]()
