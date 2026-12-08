"""Exercise two sets of answer and grading slots on independent private templates."""

import collections, concurrent.futures as futures, fcntl, json, os, subprocess, threading, time, uuid
from pathlib import Path
from cloud import api
from cloud.resources import save, require
from dispatch import TERMINAL, grading_workers

os.umask(0o077)
base = Path(__file__).resolve().parent
out = base / "capacity"
out.mkdir(exist_ok=True)
lock = (out / "lock").open("a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
read = lambda p: json.loads(p.read_bytes())
opts = api.fc_options()
receipt = out / "receipt.json"
fresh = not receipt.exists()
if fresh:
    runs = json.loads(
        subprocess.check_output(["abra", "list", "--all"], stderr=subprocess.DEVNULL)
    )
    require(all(r["status"] in TERMINAL for r in runs) and not api.live_sandboxes())
    inventory = api.inventory()
    groups = {}
    for name in ("eas", "infron"):
        root = base / ("task8-parallel-" + name)
        config = read(root / "config.json")
        ledger = read(root / "office/templates.json")
        (item,) = ledger["items"].values()
        tid = item["template_id"]
        t = api.fc("GET", "/templates/" + tid)
        require(
            ledger["state"] == "ready"
            and not t["public"]
            and t["cpuCount"] == 2
            and t["memoryMB"] == 8192
            and inventory[tid]["build_id"] == item["build_id"]
        )
        groups[name] = dict(
            template=tid,
            alias=item["template_alias"],
            build=item["build_id"],
            answers=config["slots"],
            grading=grading_workers(config),
        )
    require(len({v["template"] for v in groups.values()}) == 2)
    save(
        receipt,
        dict(
            at=api.now(),
            batch=uuid.uuid4().hex,
            groups=groups,
            before_templates=inventory,
            before_live=[],
            ttl=180,
        ),
    )
rec = read(receipt)
groups = rec["groups"]
batch = rec["batch"]


def inventory():
    q = api.Sandbox.list(
        query=api.SandboxQuery(
            state=[api.SandboxState.RUNNING, api.SandboxState.PAUSED]
        ),
        limit=100,
        **opts,
    )
    boxes = {}
    while q.has_next:
        for b in q.next_items():
            meta = b.metadata or {}
            if meta.get("batch") != batch:
                continue
            group, kind, i = meta["slot"].split("-")
            g = groups[group]
            require(
                0 <= int(i) < g[kind]
                and b.template_id.removesuffix(":latest") in (g["template"], g["alias"])
            )
            boxes[b.sandbox_id] = dict(
                slot=meta["slot"], state=getattr(b.state, "value", b.state)
            )
    require(len({v["slot"] for v in boxes.values()}) == len(boxes))
    return boxes


def create(slot):
    name = slot.split("-")[0]
    path = out / "instances" / (slot + ".json")
    require(not path.exists())
    row = dict(at=api.now(), slot=slot)
    save(path, row)
    t = time.monotonic()
    try:
        b = api.Sandbox.create(
            groups[name]["template"],
            timeout=rec["ttl"],
            allow_internet_access=False,
            metadata=dict(batch=batch, slot=slot),
            **opts,
        )
        row["id"] = b.sandbox_id
    except Exception as exc:
        row["error"] = type(exc).__name__
    row.update(end=api.now(), ms=round(1000 * (time.monotonic() - t)))
    save(path, row)
    return "id" in row


def observe(label, total):
    for _ in range(12):
        boxes = inventory()
        if len(boxes) >= total:
            break
        time.sleep(1)
    counts = collections.Counter(
        v["slot"].rsplit("-", 1)[0] for v in boxes.values() if v["state"] == "running"
    )
    save(out / (label + ".json"), dict(at=api.now(), counts=dict(counts), boxes=boxes))
    print(label, counts, flush=True)
    require(sum(counts.values()) == total)


def kill(sid):
    try:
        return api.fc("DELETE", "/sandboxes/" + sid)
    except Exception as exc:
        return type(exc).__name__


def gone(sid):
    try:
        return api.gone(sid)
    except Exception as exc:
        return type(exc).__name__


with futures.ThreadPoolExecutor(24) as pool:
    try:
        if fresh:
            slots = [f"{k}-answers-{i}" for i in range(128) for k in groups]
            require(all(list(pool.map(create, slots))))
            observe("answers", 256)
            with (
                futures.ThreadPoolExecutor(groups["eas"]["grading"]) as a,
                futures.ThreadPoolExecutor(groups["infron"]["grading"]) as b,
            ):
                barrier = threading.Barrier(32, timeout=20)

                def grade(slot):
                    barrier.wait()
                    return create(slot)

                jobs = [
                    executor.submit(grade, f"{k}-grading-{i}")
                    for k, executor in [("eas", a), ("infron", b)]
                    for i in range(groups[k]["grading"])
                ]
                require(all(j.result() for j in jobs))
            observe("combined", 288)
    finally:
        known = {
            v["id"]: v["slot"]
            for p in (out / "instances").glob("*.json")
            if "id" in (v := read(p))
        }
        for _ in range(10):
            boxes = inventory()
            if known.keys() <= boxes.keys():
                break
            time.sleep(1)
        require(all(s not in known or known[s] == v["slot"] for s, v in boxes.items()))
        ids = set(boxes) | set(known)
        save(out / "preflight.json", dict(at=api.now(), boxes=boxes))
        deleted = dict(zip(boxes, pool.map(kill, boxes)))
        codes = dict(zip(ids, pool.map(gone, ids)))
        left = inventory()
        save(
            out / "termination.json",
            dict(at=api.now(), deleted=deleted, readback=codes, remaining=left),
        )
        print(collections.Counter(codes.values()), len(left), flush=True)
        require(not left and set(codes.values()) <= {404})
