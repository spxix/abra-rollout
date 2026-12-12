"""Select planned coverage before dispatch. No generation results are used for selection."""

from live import *
import csv
from core.prepare import SOURCES


def selection():
    import pyarrow.parquet as pq

    prior = ledger.manifest(T / "task12-formal", G, historical=True)
    ids = {
        b: [s.case for s in prior if s.dataset == b][:1]
        for b in ("arxivmath", "apex", "office", "deepswe")
    }
    with (SOURCES / "AA-Omniscience_dataset_public.csv").open(
        encoding="utf-8-sig"
    ) as f:
        ids["aa"] = [
            f"aa-{i:04}"
            for i, r in enumerate(csv.DictReader(f), 1)
            if r["domain"] == "Finance"
        ][:1]
    h = pq.read_table(
        SOURCES / "test-00000-of-00001.parquet", columns=["category", "image"]
    ).to_pylist()
    ids["hle_diamond"] = [
        next(
            f"hle-diamond-{i:04}"
            for i, r in enumerate(h, 1)
            if r["category"] == "Math" and bool(r["image"]) == img
        )
        for img in (True, False)
    ]
    auto = read(private / "data/samples/automation.json")
    need(len(set(auto)) == 120)
    ids["automation"] = [auto[0]]
    ids["ifbench"] = ["if-001"]
    ids["aa_lcr"] = ["lcr-001"]
    return {
        b: ids[b]
        for b in read(G / "configs/schedule.json")["order"] + ["ifbench", "aa_lcr"]
    }


def verify(commit, variant):
    sys.path.insert(0, str(T.parent / "task-11-general-eval-refactor"))
    import calibrate as old

    need(variant in ("oracle", "nop"))
    c = old.c = ready(commit)
    root = D / "g1" / commit[:12] / ("omni-" + variant)
    with ledger.locked(root):
        clear = gate(c)
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", old.schedule)
        files, patch = old.inputs(variant, "dind")
        if variant == "oracle":
            spec = json.loads(files["task_spec.json"])
            v = spec["verification"]
            v["command"] = (
                v["command"].replace(
                    " >/logs/verifier/network.txt || exit 97;",
                    " >/dev/null || exit 97;",
                )
                + " && echo blocked >/logs/verifier/network.txt"
            )
            files["task_spec.json"] = encoded(spec)
        s = ledger.Sample("deepswe", old.cid, 1)
        dest = archive.packet(root, s, "verify") / "inputs"
        for k, v in files.items():
            write(dest / k, v)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {
            variant: dict(sample=vars(s), files=hashes, backend="dind", clear=clear)
        }
        data = abra.payload(
            c, old.schedule, clear, s.dataset, "dind", {variant: (dest, hashes)}, True
        )
        rec, item, _ = old.run(root, "verify", meta, data)
        proof = archive.capture(root, rec, item)
        archive.validate(root, rec, item, proof)
        a, raw = grade.original(root, s, proof, "verify")
        result = old.mod.verified(
            raw, {"model.patch": patch}, a["receipt"]["verifier_issues"]
        )
        need(
            raw["network.txt"].strip() == b"blocked"
            and result["score"] == int(variant == "oracle")
            and not result.get("reward_conflict")
        )
        freeze(
            root / "result.json",
            dict(result=result, identity=proof["identity"], patch=sha(patch)),
        )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] == "select":
            freeze(private / "baseline.json", selection())
        else:
            verify(*sys.argv[1:])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
