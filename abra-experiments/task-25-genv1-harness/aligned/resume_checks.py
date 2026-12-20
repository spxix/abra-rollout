"""Merge disjoint continuation evidence. Preserve all earlier receipts and disputed outcomes."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import signal
import sys
import time

import study
import continuation as cont
import settle
import verify
from backends import analysis_host
from core import reconcile
from study import (
    OUT,
    abra,
    allocation,
    campaign,
    encoded,
    freeze,
    ledger,
    read,
    require,
    sha,
)


def quiet(b):
    s = read(b / "status.json")
    require(
        not any(
            s[k]
            for k in (
                "unknown",
                "reserved_runs",
                "holds",
                "verify_backlog",
                "archive_backlog",
                "quota_paused",
                "judge_reserved",
            )
        )
    )
    require(allocation.usage(s) == allocation.ZERO)
    require(s["scored"] + s["quarantined"] + sum(s["waiting"].values()) == s["planned"])
    return s


def drain(label):
    b, c = study.cohort(label)
    require((c / "manual").exists())
    s = quiet(b)
    if not (c / "drain.json").exists():
        freeze(
            c / "drain.json",
            dict(at=abra.now(), scored=s["scored"], quarantined=s["quarantined"]),
        )
    allocation.grant(b.parent, {b.name: allocation.ZERO})
    for _ in range(120):
        if (
            allocation.charge(read(b.parent / "allocation.json")[b.name])
            == allocation.ZERO
        ):
            quiet(b)
            (b / "pause-controller").touch()
            break
        time.sleep(1)
    else:
        raise TimeoutError
    for _ in range(120):
        try:
            with ledger.locked(b):
                quiet(b)
                return
        except BlockingIOError:
            time.sleep(1)
    raise TimeoutError


def receipts(b, items, repairs):
    rows = ledger.manifest(b, campaign.BASE, archived=True)
    targets = [
        (ident["run"], (r["case"], kind))
        for r in items + repairs
        for kind, ident in (
            ("answer", r["identity"]),
            (
                "verify",
                r.get("patch", {}).get("verify")
                if "patch_bytes" not in r
                else r.get("prior_verification"),
            ),
        )
        if ident
    ]
    selected = dict(targets)
    require(len(targets) == len(selected))
    owned = {}
    for f in sorted(b.glob("runs/*/receipt.json")):
        rec = read(f)
        (cid,) = rec["ids"]
        entry = rec["inputs"][cid]
        sample = ledger.Sample(**entry["sample"])
        rid = f.parent.name
        require(rec["run_id"] == rid and entry["backend"] == "dind" and sample in rows)
        require(
            (f.parent / "settled.json").is_file()
            and selected[rid] == (cont.key(sample), rec["kind"])
        )
        owned[rid] = dict(
            case=cont.key(sample),
            sample=sample.index,
            kind=rec["kind"],
            prepared=rec["prepared"],
            receipt=sha(f.read_bytes()),
        )
    require(set(owned) == set(selected))
    with ThreadPoolExecutor(4) as pool:
        for v, status in zip(
            owned.values(), pool.map(verify.terminal, owned), strict=True
        ):
            v.update(status=status, cleanup="completed")
    return owned


def repair_list(b, c, label):
    affected = {}
    for f in sorted((c / "pressure").glob("*.json")):
        e = read(f)
        run = e["identity"]["run"]
        require(f.stem == run and e["cleanup"] == "completed")
        if e["decision"] == "verify_original_patch":
            require(e["patch_bytes"] > 0)
            continue
        require(e["reason"] == "dsh_exit_after_tool_request" and not e["patch_bytes"])
        require(
            e["stop"] == "error"
            and e["patch"] == sha(b"")
            and e["trace"]["error"] == "AssertionError"
        )
        require(e["requests"] == e["responses"] and not e["trace"]["failures"])
        if e["decision"] == "inspect_missing_tool":
            review = read(c / "decision" / f.name)
            require(
                review["evidence"] == sha(f.read_bytes())
                and review["run"] == run
                and review["eligible"]
            )
            e = dict(e, decision="repair_adapter", review=sha(encoded(review)))
        require(e["decision"] == "repair_adapter" and e["case"] not in affected)
        affected[e["case"]] = e
    for f in sorted((c / "outage").glob("*.json")):
        e = read(f)
        require(f.stem == e["identity"]["run"] and e["cleanup"] == "completed")
        require(
            e["decision"] == "repair_service"
            and not e["patch_bytes"]
            and e["patch"] == sha(b"")
        )
        require(
            e["reason"] in ("service_503", "stream_interrupted")
            and e["stop"] == "error"
        )
        require(e["case"] not in affected and len(e["probes"]) == 2)
        affected[e["case"]] = e
    for path in b.glob("quarantine/*/*/*/incident.json"):
        s = ledger.Sample(**read(path)["sample"])
        require(affected[cont.key(s)]["incident"] == sha(path.read_bytes()))
    return list(affected.values())


def first(label):
    b, c = study.cohort(label)
    drain(label)
    settle.harvest(label)
    with ledger.locked(b):
        s = quiet(b)
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        scored = [
            read(c / "audited" / (cont.key(x) + ".json"))
            for x in rows
            if (b / x.path / "score.json").is_file()
        ]
        require(len(scored) == s["scored"] and len(rows) == 113)
        repairs = repair_list(b, c, label)
        ids = {e["identity"]["run"] for e in repairs}
        for item in scored:
            if item["identity"]["run"] in ids:
                require(
                    item.get("interruption", {}).get("reason")
                    == "dsh_exit_after_tool_request"
                    and not item["score"]
                    and item["term"] == "error"
                    and item["patch"]["patch_bytes"] == 0
                    and item["label"] == "empty_patch"
                )
                (old,) = [e for e in repairs if e["identity"] == item["identity"]]
                require(old["archive"] == item["archive"] and old["patch_bytes"] == 0)
                old.update(
                    prior_verification=item["patch"].get("verify"),
                    prior_score=item["score"],
                    prior_result=sha(encoded(item)),
                )
        kept = [i for i in scored if i["identity"]["run"] not in ids]
        require(len(kept) + len(repairs) == s["scored"] + s["quarantined"])
        owned = receipts(b, kept, repairs)
        require(
            not campaign.job_list(b.parent)
            and not list(b.glob("resources/*/templates.json"))
        )
        freeze(c / "kept.json", kept)
        freeze(c / "repairs.json", repairs)
        freeze(c / "runs.json", owned)
        doc = dict(
            readback=True,
            cloud_delete_calls=0,
            ids=sha(encoded(sorted(owned))),
            terminal=len(owned),
            submitted=len(kept) + len(repairs),
            unsubmitted=sum(s["waiting"].values()),
            kept=len(kept),
            interrupted=len(repairs),
            results=sha(encoded(kept)),
            repairs=sha(encoded(repairs)),
            receipts=sha(encoded(owned)),
        )
        freeze(c / "readback.json", doc)
        require(len(cont.remaining(label)) == 113 - len(kept))
        print(label, "first", doc["submitted"], len(kept), len(repairs), flush=True)
        pid = read(c / "launch.json")["monitor"]
        path = Path(f"/proc/{pid}/cmdline")
        if path.exists():
            require(
                path.read_bytes().decode().rstrip("\0").split("\0")[1:]
                == [str(OUT / "study.py"), "watch", label]
            )
            os.kill(pid, signal.SIGTERM)


def pilot(label):
    import history
    from inspect_wire import LIVE

    b, c, cfg = cont.bind(label)
    analysis_host.configure(cfg)
    stat = quiet(b)
    require(stat["scored"] == 1 and not stat["quarantined"])
    s, row = next(iter(ledger.manifest(b, campaign.BASE).items()))
    (item,) = verify.group(b, cfg, [(s, row)])
    require(
        item["checked"] and item["reasoning"] and item["replayed"] and item["calls"]
    )
    require(not item.get("interruption"))
    ident = item["identity"]
    (proof,) = history.remote(LIVE, [ident])
    require(
        proof["first_input"] == item["first_input"]
        and proof["replay"]
        and proof["task"] == ident["task"]
    )
    if label != "pi-bio":
        require(
            item["journal"]["observations"]
            and proof["context"] == item["native_initial"]
        )
        require(
            set(proof["tools"]) == (verify.LOCAL if label == "agy-bio" else {"bash"})
        )
    else:
        ref = verify.gates.packet(study.PEER, s)[1]
        require(
            proof["context"]
            == next(v["context"] for t, v in ref["wire"] if t == "abra.request")
        )
    require(
        proof["model"] == verify.audit.fingerprint(cfg["model"])
        and proof["limit"] == 65536
    )
    require(item["commit"] == cont.version(label) and item["protocol"])
    prior = read(study.cohort(label.split("-")[0] + "-bio")[1] / "pilot.json")[0]
    require(prior["patch"].get("verify") and prior["checked"])
    owned = receipts(b, [item], [])
    freeze(
        c / "first.json",
        dict(
            run=ident["run"],
            evidence=proof,
            runs=owned,
            previous_scoring=prior["patch"]["verify"]["run"],
        ),
    )
    freeze(c / "pilot.json", [item])
    print(label, item["score"], item["term"], len(owned), flush=True)


def resume(label, final=False):
    settle.bind = cont.bind
    settle.harvest(label)
    b, c = cont.cohort(label)
    if not final:
        return
    with ledger.locked(b):
        s = quiet(b)
        require(s["scored"] == s["planned"] and not s["quarantined"])
        require(
            allocation.totals(read(b.parent / "allocation.json")) == allocation.ZERO
        )
        selected = cont.remaining(label)
        new = [read(c / "audited" / (cont.key(x) + ".json")) for x in selected]
        require(new[:1] == read(c / "pilot.json"))
        owned = receipts(b, new, [])
        prev, old = study.cohort(label)
        prior = read(old / "kept.json")
        require(not set(owned).intersection(read(old / "runs.json")))
        keyed = {i["case"]: i for i in prior + new}
        slots = ledger.manifest(prev, campaign.BASE, archived=True)
        allrows = [keyed[cont.key(x)] for x in slots]
        require(len(prior) + len(new) == len(keyed) == len(allrows) == 113)
        require(len({v["key"] for v in allrows}) == 113)
        require(
            all(
                v["checked"] and v["sample"] == 1 and v["score"] in (0, 1)
                for v in allrows
            )
        )
        require(
            not campaign.job_list(b.parent)
            and not list(b.glob("resources/*/templates.json"))
        )
        freeze(c / "runs.json", owned)
        freeze(OUT / "results" / (label + ".json"), allrows)
        if not (b / "retirement.json").exists():
            reconcile.retire(b, {"deepswe": {"score": (0, 1)}})
        rec = read(b / "retirement.json")
        require(rec["readback"] and rec["cloud_delete_calls"] == 0)
        freeze(
            c / "readback.json",
            dict(
                **rec,
                answers=113,
                prior=len(prior),
                resumed=len(new),
                terminal=len(owned),
                ids=sha(encoded(sorted(owned))),
                results=sha(encoded(allrows)),
                receipts=sha(encoded(owned)),
            ),
        )
    with ledger.locked(b.parent):
        verify.terminal(read(b.parent / "build.json")["run"])
        campaign.settle(b.parent)
        require(read(b.parent / "resources.json")["cloud_delete_calls"] == 0)


if __name__ == "__main__":
    os.umask(0o077)
    op, label = sys.argv[1:]
    require(label in cont.ROUTES)
    dict(
        drain=drain,
        first=first,
        pilot=pilot,
        audit=resume,
        retire=lambda k: resume(k, True),
    )[op](label)
