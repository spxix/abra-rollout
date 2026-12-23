"""One independent SWE draw. Use the original collection, admission and grading paths."""
from wave import *
import json
from concurrent.futures import ThreadPoolExecutor
from core import decisions, pool
from backends import mirror as m
import advance, rolling, image_queue, subscription, sync_queue

R = HERE / "t29-b11-swe"
OUT = image_queue.CACHE / R.name
INDEX = PRIVATE / R.name / "index.json"
GROUPS = ("swe_gym", "smith")


def historical():
    pending = set()
    for n in range(1, 11):
        for r in rolling.roots(n):
            require(allocation.totals(read(r/"allocation.json")) == allocation.ZERO)
            for f in r.glob("t29-*/manifest.sha256"):
                b = f.parent
                if b.name.split("-")[-1] not in ("smith", "gym"):
                    continue
                rows = ledger.manifest(b, campaign.BASE, archived=True)
                d = decisions.effective(b, rows) or dict(zip(rows, read(b/"checks/interim-decisions.json"), strict=True))
                pending.update(s.case for s, v in d.items() if v["score"] is None)
    require(len(pending) == 15)
    return pending


def cached():
    return {read(f)["source_sha256"]: read(f)["dev"] for f in
            (image_queue.CACHE/"t29-b01").glob("*/requests/*/source.json")}


def rejected_pins():
    return {x["digest"].removeprefix("sha256:") for x in read(HERE/"checks/disk-queue.json")["items"]
            if x.get("digest")} | {f.stem for f in (HERE/"checks/disk-holds").glob("*.json")}


def draw(n, part):
    require((n, part) == (11, "lead"))
    with ledger.locked(INDEX.parent):
        prev = campaign.reserved_ids(GROUPS, exclude=campaign.private(R))
        require([len(prev[k]) for k in GROUPS] == [82, 115])
        pending = historical()
        cat = read(assets.CATALOG)
        checks = T28 / "checks/full"
        sources = dict(active=cat["audit_sha256"], blacklist=cat["blacklist_sha256"])
        bad = {"getmoto/moto"}
        candidates = []
        found = set()
        for k in GROUPS:
            proof = encoded(read(checks/"coverage.json")[k])
            if sha(proof) != cat["sources"][k]:
                path = checks/(k+".json")
                proof = (path if path.exists() else checks.parent/path.name).read_bytes()
            sources[k] = cat["sources"][k]
            require(sha(proof) == sources[k] == read(checks/"catalog.json")["eligible"][k])
            ref = assets.binding(k)
            require(ref["pool_index"]["sha256"] == json.loads(proof)["sha256"])
            skip = assets.adapter(k, ref)[1].get("compact", {})
            count = 0
            for line in pool.records(k, ref["pool_index"]):
                count += 1
                data = json.loads(line)
                cid = data["id"]
                repo = data["reference"]["repo"].lower()
                if cid in pending:
                    require(cid in prev[k])
                    bad.add(repo)
                    found.add(cid)
                if cid in prev[k] or sha(cid.encode()) in skip:
                    continue
                ident = assets.identity(dict(group=k, image=data["image"], repo=REPOS[k],
                    case_sha256=sha(cid.encode()), manifest_sha256="0"*64))
                candidates.append((k, cid, sha(line), repo, ident["source_sha256"]))
            require(count == json.loads(proof)["accepted"])
        require(found == pending)
        cache = cached()
        banned = rejected_pins()
        rows, repos, warm = [], set(), Counter()
        for k, cid, mat, repo, src in candidates:
            if repo in bad or (k == "swe_gym" and src not in cache):
                continue
            if src in cache:
                if cache[src]["manifest"]["sha256"] in banned:
                    continue
                warm[k] += 1
            rows.append(dict(dataset=k, item=k, id=cid, material_sha256=mat))
            repos.add(repo)
            if len(rows) == 140:
                break
        require(len(rows) == len({x["id"] for x in rows}) == len({x["material_sha256"] for x in rows}) == 140)
        require(not repos & bad and not {x["id"] for x in rows} & set.union(*prev.values()))
        index = dict(sources=sources, rows=rows)
        assets.check_index(index)
        freeze(INDEX, index)
        require(INDEX.stat().st_mode & 0o777 == 0o600 and INDEX.parent.stat().st_mode & 0o777 == 0o700)
        counts = Counter(x["dataset"] for x in rows)
        freeze(R/"checks/draw.json", dict(counts=counts, total=140, index_sha256=sha(encoded(index)),
                purpose="collection", formal_reservations={k:len(prev[k]) for k in GROUPS},
                relative_path=str(INDEX.relative_to(WORK)), catalog=sha(assets.CATALOG.read_bytes()),
                repositories=len(repos), excluded_repos=sorted(sha(v.encode()) for v in bad),
                pending_unchanged=len(found), cached=warm, original=sha((HERE/"checks/collection.json").read_bytes())))
        print(abra.now(), "draw", counts, "cached", warm, "repos", len(repos), "excluded", len(bad), flush=True)
        return R, INDEX


def prepare():
    advance.PHASES = rolling.parts(10)
    advance.phase = rolling.phase
    advance.draw = draw
    with ledger.locked(INDEX.parent/"advance"):
        require(advance.prepared(11, "lead") == R)
        info = read(R/"checks/draw.json")
        require(all(len(v) == info["counts"][k] + info["formal_reservations"][k]
                    for k, v in campaign.reserved_ids(GROUPS).items()))
        jobs = campaign.job_list(R)
        require(len(jobs) == 140 and not any(j.get("recipe") for j in jobs))
        unique = {}
        for j in jobs:
            unique.setdefault(assets.identity(j)["source_sha256"], j)
        freeze(OUT/"jobs.json", list(unique.values()))
        freeze(R/"checks/image-queue.json", dict(sha256=sha(encoded(list(unique.values()))),
            pool=sha(assets.CATALOG.read_bytes()), unique_current=len(unique), basis=R.name, current=info["counts"]))
        cache = cached()
        folder = campaign.private(R)/"images"
        m.D = folder
        m.DEST = folder/"bindings"
        analysis_host.configure(read(R/"runtime.json"))
        banned = rejected_pins()
        before = read(folder/"before.json")["repos"]
        def metadata(j):
            ident = assets.identity(j)
            key = ident["source_sha256"]
            if key in cache:
                freeze(OUT/"sync/requests"/key/"source.json", dict(ident, dev=cache[key]))
            source, v, _ = sync_queue.source_info(OUT/"sync", j)
            pin = v["dev"]["manifest"]["sha256"]
            require(pin not in banned and m.digest(m.CACHE/"manifests"/pin) == "sha256:"+pin)
            tag = before[j["repo"]]["tags"].get("sha-"+pin[:24])
            require(tag == "sha256:"+pin or (tag is None and j["group"]=="smith"))
            return pin if tag is None else None
        with ThreadPoolExecutor(6) as executor:
            missing = list(filter(None, executor.map(metadata, unique.values())))
        require(len(missing) == len(set(missing)) <= 4)
        for j in jobs:
            ident = assets.identity(j)
            v = read(OUT/"sync/requests"/ident["source_sha256"]/"source.json")
            freeze(folder/"bindings"/j["group"]/j["case_sha256"]/"source.json", dict(ident, dev=v["dev"]))
        freeze(R/"checks/subscriptions.json", missing)
        print(abra.now(), "sources", len(unique), "new", [p[:12] for p in missing], flush=True)


def subscribe(slot):
    def root(n):
        return R if n == 11 else root_for(n)
    image_queue.root_for = subscription.root_for = root
    pin = read(R/"checks/subscriptions.json")[slot-1]
    subscription.run_one(11, slot, pin)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        configure()
        action = sys.argv[1]
        if action == "prepare":
            prepare()
        elif action == "subscribe":
            subscribe(int(sys.argv[2]))
        else:
            raise ValueError()
    except Exception as e:
        failure(e)
        sys.exit(1)
