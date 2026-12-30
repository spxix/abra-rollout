"""Freeze the original DR Tulu rows and their rendered Carbon inputs."""
from collections import Counter
from sources import HERE, POOL, save, read, sha
from isolate import collected, file_key, evaluation
from core import assets, pool, campaign
from core.files import sha as digest
from benchmarks import dr_tulu2
from backends.abra import require
import json


def draw(name, rows):
    cat = read(assets.CATALOG)
    sources = dict(active=cat["audit_sha256"], blacklist=cat["blacklist_sha256"])
    for row in rows:
        ds = row["dataset"]
        sources[ds] = cat["sources"][ds]
    doc = dict(rows=rows, sources=sources)
    assets.check_index(doc)
    dest = POOL / (name + ".index")
    save(dest, doc)
    print(name, Counter(x["item"] for x in rows), sha(dest), flush=True)


def dr():
    name = "dr_tulu2"
    counts = Counter()
    rows = []
    legacy = campaign.reserved_ids([name])[name]
    for raw in pool.records(name, assets.binding(name)["pool_index"]):
        data = json.loads(raw)
        split, cid = data["split"], data["id"]
        files, _, ref = dr_tulu2.material(data)
        key = file_key({k: digest(v) for k, v in files.items()})
        if collected(key):
            counts[split + "_collected"] += 1
            continue
        require(not evaluation(data["prompt"], ids=[cid]))
        if cid in legacy:
            counts[split + "_restored"] += 1
        rows.append(dict(dataset=name, item=name+"_"+split, id=cid,
                         input_key=key, material_sha256=digest(raw)))
    require(counts == dict(web_collected=508, finance_collected=36,
                           web_restored=26, finance_restored=32))
    require(len(rows) == len({r["input_key"] for r in rows}) == 577)
    rows.sort(key=lambda r: r["item"] != "dr_tulu2_web")
    draw("t39-01-dr", rows)
    save(HERE / "dr.json", dict(counts=counts, index=sha(POOL/"t39-01-dr.index"),
                               history=sha(POOL.parents[1]/"processed"/HERE.name/"carbon-history.json")))


if __name__ == "__main__":
    dr()
