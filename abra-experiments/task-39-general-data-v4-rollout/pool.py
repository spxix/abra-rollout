"""Publish audited material into the framework's hash-addressed pool and seal task draws."""

import re, json, hashlib, os, zipfile, sys, fcntl
from collections import Counter
from pathlib import Path
from sources import ROOT, HERE, OUT, RAW, POOL, sha, secure, save, read
from isolate import Gate, digest, family
from core.files import encoded, write, freeze
from core.pool import ENTRY, DATA, records
from benchmarks.v4_musique import normalize, grade
from benchmarks.v4_musique.reader import answer

BASE = ROOT / "general-rollout"
BUDGET = {
    n: (i, v, sum(g.values()))
    for i, g in enumerate(
        [
            dict(enti=600, musique=400),
            dict(multi=350, finance=250),
            dict(agent=400, toolace=100),
            dict(omr=650, r1=350),
            dict(vendor=500, rqa=150, knowledge=150),
            dict(longmit=300, longcite=200),
            dict(chart=180, circuit=120, diagram=60, spiqa=160, molmo=80),
        ]
    )
    for n, v in g.items()
}


BUDGET["musique_extra"] = BUDGET["musique"]


def line(obj):
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def key(text):
    return digest("39:" + family(text))


def check(ok):
    if not ok:
        raise ValueError("pool invariant")


def seal(name, rows, counters, source, additions=None):
    extend = name == "musique_extra"
    ds = "v4_musique" if extend else "v4_" + name
    check(name in BUDGET and rows)
    with (POOL / ".lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        group, _, cap = BUDGET[name]
        prior = [read(p) for p in POOL.glob("*.json") if p.stem != name]
        check(len(rows) + sum(len(x["rows"]) for x in prior) <= 5000)
        check(
            len(rows)
            + sum(len(x["rows"]) for x in prior if BUDGET[x["name"]][0] == group)
            <= cap
        )
        seen = {h for p in prior for r in p["rows"] for h in r["families"]}
        secure(DATA / "processed/records")
        index = bytearray()
        store = DATA / "processed/records" / (ds + ".bin")
        selected = []
        h = hashlib.sha256()
        chars = 0
        previous = []
        if extend:
            old = read(BASE / "configs/pools.json")["pools"][ds]
            check(
                old["sha256"] == read(HERE / "musique.json")["pool_sha256"]
                and sha(store) == old["sha256"]
            )
            previous = [r["id"] for r in read(POOL / "musique.json")["rows"]]
        with (OUT / (ds + ".bin.part")).open("wb") as stream:
            if extend:
                for raw in records(ds, old):
                    index.extend(
                        ENTRY.pack(
                            chars,
                            len(raw),
                            hashlib.sha256(raw).digest(),
                            bytes.fromhex(digest(json.loads(raw)["id"])),
                        )
                    )
                    h.update(raw)
                    stream.write(raw)
                    chars += len(raw)
                check(chars == old["bytes"] and h.hexdigest() == old["sha256"])

            for item in rows:
                row = dict(item)
                fam = row.pop("families")
                check(not seen.intersection(fam))
                seen.update(fam)
                raw = line(row)
                cid = row["id"]
                k = hashlib.sha256(raw).digest()
                selected.append(
                    dict(
                        dataset=ds,
                        id=cid,
                        item=ds,
                        material_sha256=k.hex(),
                        families=fam,
                    )
                )
                index.extend(ENTRY.pack(chars, len(raw), k, bytes.fromhex(digest(cid))))
                h.update(raw)
                stream.write(raw)
                chars += len(raw)
            stream.flush()
            os.fsync(stream.fileno())
        tmp = Path(stream.name)
        if extend:
            # Replace atomically, retaining exactly the same offsets and bytes of the first view.
            tmp.replace(store)
            check([json.loads(raw)["id"] for raw in records(ds, old)] == previous)
        elif store.exists():
            check(sha(store) == h.hexdigest())
            tmp.unlink()
        else:
            tmp.rename(store)
        secure(store)
        idx = DATA / "pools" / ds / (h.hexdigest() + ".idx")
        write(idx, index)
        secure(idx)
        secure(idx.parent)
        audit = dict(
            source=source,
            history=sha(HERE / "history.json"),
            counters=dict(counters),
            selection=len(rows),
            pool_sha256=h.hexdigest(),
            index_sha256=sha(idx),
            seed=39,
        )
        save(HERE / (name + ".json"), audit)
        proof = sha(HERE / (name + ".json"))
        lock = dict(
            pool=ds,
            revision=source["revision"],
            audit_sha256=proof,
            **(additions or {}),
        )
        path = BASE / "benchmarks" / ds / "source.json"
        if extend:
            check(read(path)["audit_sha256"] == old["audit_sha256"])
            write(path, encoded(lock), replace=True)
        else:
            freeze(path, lock)
        entry = dict(
            sha256=h.hexdigest(),
            index_sha256=sha(idx),
            count=len(previous) + len(selected),
            bytes=chars,
            source_sha256=sha(path),
            audit_sha256=proof,
        )
        check(
            [json.loads(x)["id"] for x in records(ds, entry)]
            == previous + [r["id"] for r in selected]
        )
        cat = BASE / "configs/pools.json"
        catalog = read(cat)
        if extend:
            check(
                catalog["pools"].pop(ds) == old
                and catalog["sources"].pop(ds) == old["audit_sha256"]
            )

        check(
            catalog["pools"].setdefault(ds, entry) == entry
            and catalog["sources"].setdefault(ds, proof) == proof
        )
        write(cat, encoded(catalog), replace=True)
        save(POOL / (name + ".json"), dict(rows=selected, name=name, audit=proof))
        print(name, dict(counters), len(selected), proof, flush=True)


def musique(extra=False):
    if extra:
        check(read(HERE / "enti-entities.json")["stats"]["grounded"] == 0)
        check(not (POOL / "musique_extra.json").exists())
    root = RAW / "musique"
    sys.path.insert(0, str(root))
    pins = {
        "answer": "10368f619b4d5ef5d83748c05a96c0afd332a14ab5c010740c98d58dfaefe974",
        "support": "ac16c0daf458a6a4d6db97682c2340fe5b5936a947bf32c04dc3bf16406077c6",
        "metric": "c858d1bfda2f0b005065e87a402cd2f82154eb7eed5916845ae130759cc3a299",
    }
    check(all(sha(root / "metrics" / (k + ".py")) == v for k, v in pins.items()))
    from metrics.answer import compute_exact
    from metrics.support import SupportMetric

    path = root / "musique_v1.0.zip"
    source = dict(
        revision="922ac98f19a201998dbdae6d7f2887a5258dbdeb",
        file=path.name,
        sha256=sha(path),
        metrics=pins,
        license="CC-BY-4.0",
        split="musique_ans_v1.0_train",
    )
    c = Counter()
    candidates = []
    with zipfile.ZipFile(path) as f:
        check(f.testzip() is None)
        for line_raw in f.open("data/musique_ans_v1.0_train.jsonl"):
            x = json.loads(line_raw)
            c["train"] += 1
            n = len(x["question_decomposition"])
            c[f"hops_{n}"] += 1
            if n not in (3, 4) or not x["answerable"]:
                continue
            candidates.append((key(x["question"]), line_raw))
    check(c["train"] == 19938)
    save(OUT / "musique-order.json", [k for k, _ in sorted(candidates)])
    gate = Gate()
    chosen = []
    for k, raw in sorted(candidates):
        x = json.loads(raw)
        n = len(x["question_decomposition"])
        pages = [
            dict(id=p["idx"], title=p["title"], text=p["paragraph_text"])
            for p in x["paragraphs"]
        ]
        evidence = [p["idx"] for p in x["paragraphs"] if p["is_supporting"]]
        supporting = [p for p in pages if p["id"] in evidence]
        if (
            len({p["title"] for p in supporting}) != n
            or len(pages) != len({p["id"] for p in pages})
            or set(evidence)
            != {t["paragraph_support_idx"] for t in x["question_decomposition"]}
            or not all(p["text"] and p["title"] for p in pages)
        ):
            c["support"] += 1
            continue
        answers = [a for a in [x["answer"], *x["answer_aliases"]] if normalize(a)]
        if not answers or not any(
            normalize(a) in normalize(p["text"]) for p in supporting for a in answers
        ):
            c["grounding"] += 1
            continue
        steps = x["question_decomposition"]
        # A placeholder such as "#1" only identifies an entity within its own chain.
        originals = [
            re.sub(r"#([1-4])", lambda m: steps[int(m[1]) - 1]["answer"], t["question"])
            for t in steps
        ]
        ids = [
            x["id"],
            *["single-" + str(t["id"]) for t in x["question_decomposition"]],
        ]
        result = gate.check(
            x["question"],
            [*(p["title"] + " " + p["text"] for p in pages), *answers],
            originals,
            ids,
        )
        if isinstance(result, str):
            c[result] += 1
            continue
        # Shuffle opaque positions without moving paragraph IDs or truncating distractors.
        pages.sort(key=lambda p: digest("39:" + p["title"] + str(p["id"])))
        hashes = {
            str(p["id"]): digest(json.dumps(p, ensure_ascii=False)) for p in pages
        }
        ref = dict(answers=answers, support=evidence, hashes=hashes)
        events = [
            dict(
                name="read_page",
                error=False,
                args={"id": i},
                result=digest(
                    json.dumps(
                        answer(pages, "read_page", {"id": i}), ensure_ascii=False
                    )
                ),
            )
            for i in evidence
        ]
        for ans, support, calls in [
            (answers[-1], evidence, events),
            ("invalid", evidence, events),
            (answers[0], evidence[:-1], events),
            (answers[0], evidence, events[:-1]),
        ]:
            metric = SupportMetric()
            metric(support, evidence)
            test = dict(
                answer=json.dumps(dict(answer=ans, support=support)), tool_audit=calls
            )
            got = grade(ref, test, {}, src=None, lock=None)
            check(
                got["answer_em"] == max(compute_exact(a, ans) for a in answers)
                and got["support_em"] == metric.get_metric()[0]
                and got["score"]
                == got["answer_em"] * got["support_em"] * int(len(calls) == n)
            )
        gate.seen.update(result)
        chosen.append(
            dict(
                id="v4-" + k,
                prompt=x["question"],
                reference=ref,
                pages=pages,
                families=result,
                source_id=x["id"],
                hops=n,
            )
        )
        c["selected_" + str(n)] += 1
        if len(chosen) == (600 if extra else 400):
            break
    c["unexamined"] = len(candidates) - sum(
        v for j, v in c.items() if j != "train" and not j.startswith("hops")
    )
    seal(
        "musique_extra" if extra else "musique",
        chosen,
        c,
        source,
        dict(image=read(BASE / "benchmarks/finqa/source.json")["image"]),
    )


if __name__ == "__main__":
    musique(extra=sys.argv[1:] == ["extra"])
