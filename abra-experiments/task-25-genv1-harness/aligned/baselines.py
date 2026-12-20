"""Revalidate the reused Pi arm against Task-23 and project comparable latency windows."""

from statistics import median
from verify import (
    COMMON,
    PEER,
    OUT,
    campaign,
    ledger,
    gates,
    finish,
    analysis_host,
    archive,
    sha,
    encoded,
    read,
    freeze,
    require,
    audit,
)
from inspect_wire import timing
from verify import matched as compare


def run():
    analysis_host.configure(read(PEER / "config.json"))
    rows = ledger.manifest(PEER, campaign.BASE, archived=True)
    rows = {s: r for s, r in rows.items() if s.dataset == "deepswe"}
    require(len(rows) == 113)
    sources = {k: finish.ev.folder(k) for k in ("kd", "genv1")}
    sources["t23"] = dict.fromkeys(rows, PEER)
    ref = {}
    for n in ("kd", "genv1"):
        label = "pi-kd" if n == "kd" else "pi-gen"
        prior = compare.historical(n)
        stored = read(OUT.parent / "results" / f"{label}.json")
        require(
            stored == prior or (isinstance(stored, dict) and stored["rows"] == prior)
        )
        ref[n] = {r["key"]: r for r in prior}
    out = {n: [] for n in sources}
    version = read(PEER / "config.json")["commit"]
    for i in range(0, 113, 6):
        packets = []
        for s in list(rows)[i : i + 6]:
            key = finish.ev.sample_key(s)
            identical = []
            for n, src in sources.items():
                b = src[s]
                c = read(b / "config.json")
                require(c["commit"] == version)
                a, x = gates.packet(b, s)
                identity = a["identity"]
                r = x["receipt"]
                require(r["archive_verified"] and r["kill_ok"] and r["export_ok"])
                q = next(v for k, v in x["wire"] if k == "abra.request")
                require(q["params"].pop("model") == audit.fingerprint(c["model"]))
                protocol = sha(encoded({k: r[k] for k in COMMON}))
                identical.append((q, protocol, r["compaction"]))
                score = read(b / s.path / "score.json")
                require(
                    score["answer_sha256"]
                    == sha((b / s.path / "answer.json").read_bytes())
                )
                result = score["result"]
                if n in ref:
                    v = ref[n][key]
                    require(
                        v["case"] == sha(s.case.encode())
                        and v["sample"] == 1
                        and v["identity"] == identity
                        and v["score"] == result["score"]
                        and v["archive"] == a["artifacts"]["archive_sha256"]
                    )
                else:
                    patch = finish.ev.patch_metrics(
                        b,
                        s,
                        archive.packet(b, s, "answer") / identity["run"],
                        identity,
                        a["artifacts"],
                        r,
                    )
                    v = dict(
                        key=key,
                        case=sha(s.case.encode()),
                        sample=1,
                        identity=identity,
                        archive=a["artifacts"]["archive_sha256"],
                        score=result["score"],
                        term=a["termination"],
                        label=result["label"],
                        patch=patch,
                        compact=x["source"]["compactions"],
                        output=sum(
                            (m["usage"]["output"] or 0) for m in x["assistants"]
                        ),
                        calls=len(x["calls"]),
                        turns=len(x["assistants"]),
                    )
                v.update(
                    protocol=protocol,
                    commit=version,
                    solve_ms=r["answer_finished_ms"] - r["started_ms"],
                    budget=r["budget_exhausted"],
                    headers_ms=[
                        t["headers_ms"] - t["started_ms"]
                        for t in x["http_attempts"]
                        if t.get("headers_ms")
                    ],
                )
                out[n].append(v)
                packets.append((a, x))
            require(identical[0] == identical[1] == identical[2])
        vs = [
            v for pair in zip(*(a[i:] for a in out.values()), strict=True) for v in pair
        ]
        for v, rate in zip(vs, timing(packets), strict=True):
            v.update(timing=rate)
    for label, rows in out.items():
        require(len(rows) == len({r["key"] for r in rows}) == 113)
        freeze(OUT / "results" / f"baseline-{label}.json", rows)
        speed = [r["timing"]["long_rate"][0] for r in rows if r["timing"]["long_rate"]]
        print(
            label,
            len(rows),
            sum(r["score"] for r in rows),
            sum(r["budget"] for r in rows),
            median(speed),
            flush=True,
        )


if __name__ == "__main__":
    run()
