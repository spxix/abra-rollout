"""Recompute scores with the right wire validator and seal the per-column, redacted evidence."""

import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from backends import abra, analysis_host, audit
from backends.abra import require
from core import allocation, archive, campaign, decisions, ledger, reconcile
from core.files import encoded, freeze, read, sha

import gates
import native
from experiment import BASE
from history import HERE, T21, cases

sys.path.insert(0, str(T21))
import evidence as ev

OUT = HERE / "results"


def count(label):
    return 112 if label.startswith("dsh-") else 113


def check(label):
    if label.startswith("dsh-"):
        import terminal

        terminal.bind()
    b, c = gates.cohort(label)
    require(read(c / "expanded.json")["proof"] == sha((c / "pilot.json").read_bytes()))
    state = read(b / "status.json")
    require(
        state["scored"] == state["planned"] == count(label)
        and not any(
            state[k] for k in ("reserved_runs", "unknown", "holds", "quarantined")
        )
    )
    require(
        allocation.charge(read(b.parent / "allocation.json")[b.name]) == allocation.ZERO
    )
    if label != "swap":
        native.install(*label.split("-"))
    return b


def inspected(batch, cfg, s, proof=None):
    a, x = gates.packet(batch, s)
    art = a["artifacts"]
    ident = a["identity"]
    r = x["receipt"]
    q = [v for k, v in x["wire"] if k == "abra.request"]
    turns = [v for k, v in x["wire"] if k == "abra.response"]
    score = read(batch / s.path / "score.json")
    result = score["result"]
    require(
        sha((batch / s.path / "answer.json").read_bytes()) == score["answer_sha256"]
    )
    if proof is not None:
        require(
            proof["archive_verified"]
            and proof["replay_verified"]
            and proof["state"] == "scored"
            and proof["score"] == proof["recorded_score"] == result["score"]
        )
        require(
            proof["identity"] == ident
            and proof["archive_sha256"] == art["archive_sha256"]
        )
    require(
        r["kill_ok"]
        and r["archive_verified"]
        and r["network"] == "none"
        and all(m["model"] == cfg["model"] for m in x["assistants"])
    )
    require(
        all(
            v["params"]["model"] == audit.fingerprint(cfg["model"])
            and v["params"]["reasoning_effort"] == audit.fingerprint("max")
            for v in q
        )
    )
    require(q[0]["output_limit"] == 65536)
    old, t = gates.packet(BASE / "t20-main", s)
    require(
        all(
            r[k] == t["receipt"][k]
            for k in (
                "base_sha",
                "image_id",
                "image",
                "network",
                "solve_user",
                "prompt_sha256",
                "timeout_sec",
            )
        )
    )
    require(all(old["identity"][k] != ident[k] for k in ("session", "task", "run")))
    work = archive.packet(batch, s, "answer") / ident["run"]
    patch = ev.patch_metrics(batch, s, work, ident, art, r)
    item = dict(
        case=sha(s.case.encode()),
        key=ev.sample_key(s),
        sample=s.index,
        identity=ident,
        archive=art["archive_sha256"],
        commit=cfg["commit"],
        source=sha(encoded(x["source"]["sources"])),
        score=result["score"],
        term=a["termination"],
        label=result.get("label"),
        patch=patch,
        first_input=turns[0]["prompt_tokens"],
        max_input=max(v["prompt_tokens"] for v in turns),
        output=sum(v["completion_tokens"] for v in turns),
        input_tokens=sum(v["prompt_tokens"] for v in turns),
        turns=len(x["assistants"]),
        calls=r.get("native", {}).get("actions", len(x["calls"])),
        wall_ms=r["answer_finished_ms"] - r["started_ms"],
        usage=Counter(str(h.get("status")) for h in x["http_attempts"]),
        checked=proof is not None,
    )
    if r.get("native"):
        item["native"] = r["native"]
        require(r["native"]["calls"] == len(turns))
        item.update(
            native_initial=q[0]["context"],
            replayed=sum(len(v["replay"]) for v in q),
            prompt_drops=sum(
                left["prompt_tokens"] - right["prompt_tokens"] >= 20000
                for left, right in zip(turns, turns[1:])
            ),
        )
    else:
        oldfirst = next(v for k, v in t["wire"] if k == "abra.request")
        require(q[0] == oldfirst and t["receipt"]["compaction"] == r["compaction"])
        item["compact"] = x["source"]["compactions"]
        item["calls"] = len(x["calls"])
    return item, (a, x)


def extract(label, b):
    cfg = read(b / "config.json")
    analysis_host.configure(cfg)
    manifest = ledger.manifest(b, campaign.BASE, archived=True)
    decisions_all = decisions.effective(b, manifest)
    require(len(manifest) == len(decisions_all) == count(label))
    keys = list(manifest)

    def chunk(offset):
        rows = [
            inspected(b, cfg, s, decisions_all[s]) for s in keys[offset : offset + 6]
        ]
        journal = gates.trace([packet for _, packet in rows])
        records = []
        for (item, (a, x)), tr in zip(rows, journal, strict=True):
            if label == "swap":
                item["one_per_cut"] = gates.routing(tr)
                require(len(tr["uses"]) >= len(tr["cuts"]) == item["compact"])
            else:
                require(not tr["uses"] and tr["actions"] == item["calls"])
            item["journal"] = tr
            records.append(item)
        return records

    with ThreadPoolExecutor(2) as pool:
        export = [
            r for group in pool.map(chunk, range(0, count(label), 6)) for r in group
        ]
    require([r["key"] for r in export] == [ev.sample_key(s) for s in keys])
    if label.startswith("dsh-"):
        first = read(OUT / ("first-" + label + ".json"))
        require(first["checked"] and first["native"]["harness"] == "dsh")
        export = [first, *export]
    require(
        len(export) == 113
        and set(r["key"] for r in export) == {r["key"] for r in cases("genv1")}
    )
    freeze(OUT / (label + ".json"), export)
    print(
        label,
        len(export),
        sum(r["score"] for r in export),
        Counter(r["label"] for r in export),
        flush=True,
    )


def first(label):
    """The original full DSH ledger ran exactly its first case. Never mark 112 scored by proxy."""
    from training import measure
    from core.grade import original

    require(label in ("dsh-gen", "dsh-kd"))
    b, c = gates.cohort(label)
    require((c / "manual").exists())
    with ledger.locked(b):
        status = read(b / "status.json")
        require(status["scored"] == 1 and sum(status["waiting"].values()) == 112)
        require(
            not any(
                status[k] for k in ("reserved_runs", "holds", "unknown", "quarantined")
            )
        )
        require(
            allocation.charge(read(b.parent / "allocation.json")[b.name])
            == allocation.ZERO
        )
        cfg = read(b / "config.json")
        analysis_host.configure(cfg)
        native.install(*label.split("-"))
        manifest = ledger.manifest(b, campaign.BASE, archived=True)
        s = next(iter(manifest))
        src = read(b / s.path / "answer.json")["artifacts"]["source"]
        m = dict(measure({s: src}, b / "checks/counts"))[s]
        verdict = decisions.resolve(
            b, s, manifest[s], m, "deepswe", cfg, read(b / "schedule.json")
        )
        item, pair = inspected(b, cfg, s, verdict)
        (trace,) = gates.trace([pair])
        require(
            not trace["uses"]
            and trace["actions"] == item["calls"]
            and trace["observations"] > 0
        )
        item["journal"] = trace
        ids = []
        for p in b.glob("runs/*/receipt.json"):
            r = read(p)
            (cid,) = r["ids"]
            require(
                r["inputs"][cid]["sample"] == vars(s)
                and (p.parent / "settled.json").exists()
            )
            require((p.parent / (cid + ".validated.json")).exists())
            state = abra.cli("status", p.parent.name, "--json")
            require(
                state["status"] in ("COMPLETED", "FAILED")
                and state["cleanup"]["state"] == "completed"
            )
            data = read(p.parent / (cid + ".validated.json"))
            archive_record, _ = original(b, s, data, r["kind"])
            require(archive_record["receipt"]["kill_ok"])
            ids.append(p.parent.name)
        require(
            set(ids)
            == {v["run"] for v in (item["identity"], item["patch"].get("verify")) if v}
        )
        freeze(OUT / ("first-" + label + ".json"), item)
        if not (c / "readback.json").exists():
            freeze(
                c / "readback.json",
                dict(
                    at=abra.now(),
                    submitted=1,
                    unsubmitted=112,
                    settled=sorted(ids),
                    readback=True,
                    cloud_delete_calls=0,
                    source=sha(encoded(item)),
                ),
            )
        print(label, "first case", item["label"], len(ids))


def finish(label):
    b = check(label)
    with ledger.locked(b):
        print(abra.now(), label, "certify", flush=True)
        if not (b / "evaluation.json").exists():
            campaign.certify(b)
        extract(label, b)
        if not (b / "retirement.json").exists():
            print(abra.now(), label, "retire", flush=True)
            reconcile.retire(b, {"deepswe": {"score": (0, 1)}})
        require(read(b / "retirement.json")["cloud_delete_calls"] == 0)
        print(abra.now(), label, "retired", flush=True)


def settle(h):
    root = HERE / ("t25-" + h)
    with ledger.locked(root):
        campaign.settle(root)
        r = read(root / "resources.json")
        require(not campaign.job_list(root) and r["cloud_delete_calls"] == 0)
        print("shared FC count", r["live"])
        print(h, r["platform"])


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "first":
        first(sys.argv[2])
    elif sys.argv[1] == "settle":
        settle(sys.argv[2])
    else:
        finish(sys.argv[1])
