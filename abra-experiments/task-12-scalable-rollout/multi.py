"""Independent enumeration of all k-subsets and an offline replay of CLI upload planning."""

import collections, gzip, itertools, json, math, os, shutil, subprocess, sys, traceback
from pathlib import Path
from execute import D, G, ledger, archive, read, encoded, freeze, sha
from core.controller import receipts
from verify_export import check
from finish import cli

root = D / "task12-multi"
js = """import {json} from 'node:stream/consumers';
const {uploadCases}=await import(process.argv[1]);
let calls=0,bytes=0;
for(const cases of await json(process.stdin)){
 await uploadCases(async (_,b)=>{calls++;bytes+=b.length;return {}},cases,'.','offline');
}
console.log(JSON.stringify({calls,bytes}))"""


def run():
    rows = ledger.manifest(root, G)
    report = read(root / "report.json")
    by_case = collections.defaultdict(list)
    mixed = set()
    for s in rows:
        by_case[s.dataset, s.case].append(
            (s, read(root / s.path / "score.json")["result"])
        )
    check(len(rows) == 136 and len(by_case) == 22, "design")
    for (b, c), items in by_case.items():
        group = report["groups"][b]["sampling"]["cases"][c]
        bits = [r["label"] == "A" if b == "aa" else r["score"] == 1 for _, r in items]
        check(len(bits) == (8 if b == "apex" else 4), "size")
        for k in (1, 2, 4, 8):
            if k <= len(bits):
                vals = list(map(any, itertools.combinations(bits, k)))
                check(
                    math.isclose(
                        sum(vals) / len(vals), group["pass_at_k"][str(k)], abs_tol=1e-14
                    ),
                    "pass",
                )
        for key, stats in group["metrics"].items():
            v = [r[key] for _, r in items]
            mean = sum(v) / len(v)
            var = sum((x - mean) ** 2 for x in v) / len(v)
            check(
                math.isclose(mean, stats["mean"])
                and math.isclose(var, stats["variance"]),
                "moments",
            )
            if key == "score" and var > 0:
                mixed.update(s for s, _ in items)
    receipt = cli(root, "export", "--min-variance", "1e-12")
    base = archive.material(root, next(iter(rows))).parents[1]
    with gzip.open(base / "exports" / receipt["file"]) as f:
        actual = [ledger.Sample(**json.loads(line)["sample"]) for line in f]
    check(mixed and set(actual) == mixed and len(actual) == len(mixed), "mixed")
    runs = []
    refs = unique = 0
    for rec in receipts(root).values():
        if rec["kind"] != "answer":
            continue
        seen = set()
        cases = []
        for cid, m in rec["inputs"].items():
            s = ledger.Sample(**m["sample"])
            folder = archive.material(root, s) / "inputs"
            check(rows[s]["files"] == m["files"], "shared")
            files = []
            for name, digest in m["files"].items():
                path = folder / name
                check(sha(path.read_bytes()) == digest, "input")
                files.append(dict(src=str(path), dest=name))
                seen.add(digest)
                refs += 1
            cases.append(dict(id=cid, query="", files=files))
        unique += len(seen)
        runs.append(cases)
    module = Path(shutil.which("abra")).resolve().with_name("uploads.js")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js, str(module)],
        input=encoded(runs),
        capture_output=True,
        check=True,
    )
    probe = json.loads(proc.stdout)
    check(probe["calls"] == unique < refs, "dedup")
    freeze(
        root / "checks" / "groups.json",
        dict(
            mixed=receipt,
            groups=len(by_case),
            references=refs,
            unique_per_run_total=unique,
            offline_cli=probe,
            cli_sha256=sha(module.read_bytes()),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        run()
    except Exception as e:
        print(
            type(e).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]],
        )
        sys.exit(1)
