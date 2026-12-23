"""Report the denominator before selection from the final, immutable decision ledger."""

import gzip
import io
import json
import shlex
import sys
import traceback
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import flash_measure as flash


def run(payload):
    import reader

    out = []
    for x in json.loads(gzip.decompress(payload)):
        try:
            events, _ = reader.source_rows(x["source"])
            ms, tools, _ = reader.project(events)
            reader.check(reader.fingerprint([ms, tools]) == x["projection_sha256"])
            proof, _, _ = flash.encode(ms, tools, 0)
            out.append([proof["id"], proof["supervision_tokens"], proof["full_tokens"]])
        except Exception as exc:
            out.append(
                {
                    "error": type(exc).__name__,
                    "lines": [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)[-5:]
                    ],
                }
            )
    return out


def rejected(v):
    import settlement

    e = v.effective
    changes = v.read(v.CHECKS / "effective/replacements.json")
    extra = {
        x["effective"]["sample_sha256"]: x["effective"] for x in changes["changes"]
    }
    override = {x["sample_sha256"]: (b, s, x) for _, b, s, x in e.supplemental()[0]}
    override.update({h: value[:3] for h, value in e.retries()[0].items()})
    override.update({h: value[:3] for h, value in e.restored_gym()[0].items()})
    v.require(extra.keys() == override.keys())
    raw = v.read(v.CHECKS / "effective/collection.json")
    for n in e.ORDER:
        root = v.root_for(n)
        path = v.PRIVATE / "effective" / root.name / "index.json"
        v.require(v.sha(path.read_bytes()) == changes["indexes"][root.name])
        decisions = {}
        for b in (
            r / name
            for r in settlement.roots(n)
            for name in e.campaign.experiment(r)["shards"]
        ):
            cases = e.ledger.manifest(b, e.campaign.BASE, archived=True)
            rows = e.decisions.effective(b, cases)
            if rows is None:
                rows = dict(
                    zip(cases, v.read(b / "checks/interim-decisions.json"), strict=True)
                )
            for s, x in rows.items():
                v.require(x["sample_sha256"] == v.sha(v.encoded(vars(s))))
                decisions[x["sample_sha256"]] = (b, s, x)
        selected = e.training(
            e.FRAMEWORK / "experiments" / root.name,
            v.read(root / "checks/interim.json")["training"],
        )
        kept = {x["sample_sha256"] for x in selected}
        counts = Counter()
        batch = []
        for sample in v.read(path)["rows"]:
            h = e.key(sample)
            if h in extra:
                b, s, x = override[h]
                v.require(v.sha(v.encoded(x)) == extra[h]["decision"])
                stage = extra[h]["stage"]
            else:
                b, s, x = decisions[h]
                stage = (
                    "retained"
                    if h in kept
                    else "pending"
                    if x["score"] is None
                    else "loss"
                    if x["score"] != 1
                    else "base_excluded"
                    if not x["selected"]
                    else "screen_excluded"
                )
            e.measure_stage(counts, stage, x)
            e.measure_stage(counts, "total", x)
            if stage == "retained" or not x.get("k3"):
                continue
            source = v.read(b / s.path / "answer.json")["artifacts"]["source"]
            v.require(v.sha(v.encoded(source)) == x["source_sha256"])
            batch.append(
                dict(
                    batch=n,
                    stage=stage,
                    case=x["case_sha256"],
                    sample=h,
                    projection_sha256=x["projection_sha256"],
                    source=source,
                )
            )
        v.require(counts == Counter(raw["batches"][n - 1]["stages"]))
        yield batch


def collect(v):
    boot, code, pins = flash.pack(v)
    buf = io.BytesIO(code)
    with zipfile.ZipFile(buf, "a") as z:
        z.write(__file__, "flash_stages.py")
    code = buf.getvalue()
    pins["flash_stages.py"] = v.sha(Path(__file__).read_bytes())
    dest = v.PRIVATE / "flash-stages"
    dest.mkdir(mode=0o700, exist_ok=True)
    v.d.protected(dest, 0o700)
    cmd = (
        "umask 077; export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 RAYON_NUM_THREADS=1; "
        "nice -n 12 python3 -B -c " + shlex.quote(boot) + " flash_stages"
    )

    def work(rows):
        key = v.sha(v.encoded(pins) + v.encoded(rows))
        path = dest / (key + ".json")
        if not path.exists():
            body = (
                str(len(code)).encode()
                + b"\n"
                + code
                + gzip.compress(v.encoded(rows), compresslevel=2)
            )
            reply = json.loads(gzip.decompress(v.analysis_host.ssh(cmd, body)))
            v.require("result" in reply)
            v.freeze(path, reply["result"])
        v.d.protected(path, 0o600)
        result = []
        for ref, x in zip(rows, v.read(path), strict=True):
            if isinstance(x, dict):
                print("missing", ref["batch"], ref["stage"], x, flush=True)
                continue
            v.require(x[0] == ref["projection_sha256"])
            result.append(
                dict(
                    batch=ref["batch"],
                    stage=ref["stage"],
                    case=ref["case"],
                    sample=ref["sample"],
                    supervision_tokens=x[1],
                    full_tokens=x[2],
                )
            )
        return result

    results = []
    with ThreadPoolExecutor(4) as pool:
        jobs = []
        for rows in rejected(v):
            print("bound", len(rows), flush=True)
            jobs.extend(
                pool.submit(work, rows[i : i + 150]) for i in range(0, len(rows), 150)
            )
        for job in jobs:
            results.extend(job.result())
    print("measured before selection", len(results), flush=True)
    v.freeze(dest / "measured.json", dict(pins=pins, rows=results))


if __name__ == "__main__":
    import versions as v

    try:
        v.configure()
        v.analysis_host.configure(v.read(v.root_for(1) / "runtime.json"))
        collect(v)
    except Exception as exc:
        v.failure(exc)
        sys.exit(1)
