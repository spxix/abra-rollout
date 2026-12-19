"""Trace the new Pi cohort with the same checkpoint and repeat definitions."""

import os, sys, json
from history import HERE, HOST, T21, remote, read, freeze
from experiment import MAIN, campaign, ledger
import gates

sys.path.append(str(T21))
from remote import process


def input_rows():
    manifest = ledger.manifest(MAIN, campaign.BASE, archived=True)
    for s in manifest:
        if not (MAIN / s.path / "score.json").exists():
            continue
        a, x = gates.packet(MAIN, s)
        yield dict(
            unit=s.dataset,
            identity=a["identity"],
            archive=a["artifacts"]["archive_sha256"],
            turns=len(x["assistants"]),
            model=x["assistants"][0]["model"],
            answer_hash=x["answer_sha256"],
            calls=len(x["calls"]),
            sources=x["source"]["sources"],
            compact=x["source"]["compactions"],
        )


def inspect(data):
    prior = process("compact", json.dumps([HOST, data]).encode(), tokenize=False)
    analytic = (HERE / "audit.py").read_text().split("def collect():")[0]
    analytic += (HERE / "transfer.py").read_text().split("def run(paired=False):")[0]
    analytic += (HERE / "windows.py").read_text().split("def main():")[0]
    analytic += """
root,rows=json.load(sys.stdin)
out=[(inspect(root,r),windows(root,r),annotate(root,r,{})) for r in rows]
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    for r, v in zip(data, prior, strict=True):
        assert v["archive"] == r["archive"]
        r["cuts"] = [
            {k: c[k] for k in ["at", "first", "first5_exact"]} for c in v["cuts"]
        ]
    for v, (cuts, windows, transfers) in zip(
        prior, remote(analytic, data), strict=True
    ):
        for c, w, features in zip(cuts, v["cuts"], transfers, strict=True):
            actual = features.pop("observed")
            assert c["seq"] == features["seq"] and c["hash"] == features["hash"]
            assert all(c[k] == actual[k] for k in c.keys() & actual.keys())
            c.update(actual)
            c.update(features)
            c.update(reader=None, semantic=None)
            assert (c["chars"], c["at"], c["first"], c["cue"]) == (
                w["body"],
                w["at"],
                w["first"],
                w["body_cue"],
            )
            c.update(
                {
                    k: w[k]
                    for k in (
                        "next",
                        "in_context",
                        "complete_context",
                        "already",
                        "post_commit",
                        "post_mention",
                        "first5_exact",
                        "next_reads",
                        "phase_turns",
                        "repeats",
                        "headers",
                        "http200",
                        "split",
                        "assistant",
                        "arguments",
                        "tools",
                    )
                    if k in w
                }
            )
        yield dict(
            archive=v["archive"],
            cuts=cuts,
            windows=windows,
            marks=v["marks"],
            early=v["early"],
            reads=v["reads"],
        )


def validate_route(row):
    """Reproject installed cuts. Identify extra HTTP attempts by chronology, not by turn count."""
    import subprocess
    from history import EXTRACT, PI, sha

    events = r"""
root,row=json.load(sys.stdin)
events=load(root,row)[0]
out=[]
turn=0
for e in events:
    t=e.get("customType")
    if t=="abra.summary":
        out.append(dict(turn=turn,hash=e["data"]["messages"],limit=e["data"]["limit"],status=None,installed=False))
    if t=="abra.http.headers" and out and out[-1]["status"] is None:
        out[-1]["status"]=e["data"].get("status")
    if e.get("message",{}).get("role")=="assistant":
        turn+=1
    if e["type"]=="compaction":
        need(out and not out[-1]["installed"] and out[-1]["turn"]==turn)
        out[-1]["installed"]=True
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    runs = remote(events, row)
    installed = [r for r in runs if r["installed"]]
    assert len(installed) == row["compact"]
    for seq, t in enumerate(installed, 1):
        raw = remote(EXTRACT, [row, seq])
        p = subprocess.run(
            ["node", str(HERE / "reconstruct.mjs"), str(PI)],
            input=json.dumps(raw, ensure_ascii=False).encode(),
            capture_output=True,
        )
        assert p.returncode == 0
        j = json.loads(p.stdout)
        assert t["limit"] == (8192 if j["split"] else 13107)
        digest = sha(
            json.dumps(
                j["request"]["messages"], ensure_ascii=False, separators=(",", ":")
            ).encode()
        )
        assert digest == t["hash"] and t["status"] == 200
        t["body_hash"] = sha(j["observed"].strip().encode())
        t["input"] = j["input"]
    return runs


def routes():
    from concurrent.futures import ThreadPoolExecutor

    def one(row):
        path = HERE / "routes" / (row["archive"] + ".json")
        if not path.exists():
            freeze(
                path,
                dict(
                    archive=row["archive"],
                    identity=row["identity"],
                    requests=validate_route(row),
                ),
            )
        return len(read(path)["requests"])

    with ThreadPoolExecutor(2) as pool:
        counts = list(pool.map(one, input_rows()))
    print("observed", len(counts), sum(counts))


def main():
    os.umask(0o077)
    if "--routes" in sys.argv:
        return routes()
    data = list(input_rows())
    if "--seal" not in sys.argv:
        u = next(inspect(data[:1]))
        print(len(u["cuts"]), len(u["early"]), len(u["windows"]))
        return
    bound = read(HERE / "results/swap.json")
    assert len(data) == len(bound) == 113
    out = []
    for i in range(0, len(data), 10):
        out.extend(inspect(data[i : i + 10]))
    for v, r in zip(out, bound, strict=True):
        assert r["archive"] == v["archive"] and r["compact"] == len(v["cuts"])
        audit = read(HERE / "routes" / (r["archive"] + ".json"))
        assert audit["identity"] == r["identity"]
        route = audit["requests"]
        assert [t["hash"] for t in route] == [
            t["messages"] for t in r["journal"]["uses"]
        ]
        assert [t["body_hash"] for t in route if t["installed"]] == [
            q["hash"] for q in v["cuts"]
        ]
        v["routes"] = route
        v.update(
            {
                k: r[k]
                for k in (
                    "key",
                    "case",
                    "sample",
                    "identity",
                    "score",
                    "patch",
                    "label",
                    "term",
                )
            }
        )
    from synthesis import historics

    freeze(HERE / "results/swapped-checkpoints.json", out)
    freeze(HERE / "results/swapped-audit.json", historics(out))


if __name__ == "__main__":
    main()


def discrepancy():
    """Check the timing of a specific numeric disagreement without disclosing any source text."""
    import re
    from history import cases, recover
    from review import queue
    from synthesis import stream

    row = next(
        x for x in stream() if x["case"].startswith("e47c4883") and x["arm"] == "high"
    )
    c = row["cuts"][4]
    assert c["semantic"]["exact"] and c["semantic"]["error_kind"] == "tests"
    source = next(r for t, r, _ in queue("history") if t == c["ref"])
    d = recover(source)
    src = "\n".join(
        m["content"]
        if isinstance(m["content"], str)
        else "".join(b["text"] for b in m["content"])
        for m in d["request"]["messages"]
    )
    tool = r"""
root,r=json.load(sys.stdin)
events,ms,ans=load(root,r)
out=[]
for t,name,args,reply,err in paired(ms):
    if name!="bash": continue
    counts=[int(v.replace(",","")) for v in re.findall(r'\b1,?30\d\b',reply)]
    if 1308 in counts:
        out.append([t,counts,err])
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    counts = remote(tool, next(r for r in cases("high") if r["key"] == row["key"]))

    def mentions(x, n):
        return len(re.findall(r"\b1,?" + str(n)[1:] + r"\b", x))

    assert mentions(src, 1305) and mentions(src, 1307) == 0
    assert mentions(d["observed"], 1307) == 2
    assert [t for t, a, _ in counts if 1305 in a] == [416]
    assert [t for t, a, _ in counts if 1307 in a] == [461]
    assert 416 < c["first"] <= 435 == c["at"] < 461
    freeze(
        HERE / "results/numeric-check.json",
        dict(
            **{
                k: row[k]
                for k in (
                    "case",
                    "sample",
                    "key",
                    "identity",
                    "archive",
                    "score",
                    "label",
                    "arm",
                )
            },
            ref=c["ref"],
            body_hash=c["hash"],
            first_retained=c["first"],
            at=c["at"],
            before={"total": 1308, "reported": 1305, "mentions_1307": 0},
            summary={"reported": 1307, "mentions_1307": 2},
            observations=counts,
            commit=row["marks"]["commit"],
        ),
    )
