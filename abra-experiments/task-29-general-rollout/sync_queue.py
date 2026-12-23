"""Parallel pre-publication for approved SWE sources. Formal bindings remain campaign-owned."""

import os, sys, time, traceback, contextlib, fcntl
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from image_queue import queue, CACHE
from batch import (
    HERE,
    assets,
    campaign,
    root_for,
    sha,
    read,
    encoded,
    freeze,
    require,
    ledger,
)
from backends import mirror as m, abra, analysis_host
from core import build
import image_transfer


def setup(n, mode):
    r = root_for(n)
    cfg = read(r / "runtime.json")
    analysis_host.configure(cfg)
    require(build.verified(r, cfg["commit"]) == cfg["image"])
    abra.preflight(cfg)
    jobs, cut = queue(n)
    current = campaign.private(r) / "images"
    require(
        sha((current / "before.json").read_bytes())
        == read(r / "preflight.json")["before"]
    )
    before = read(current / "before.json")
    require(
        not before["sandboxes"]
        and before["jobs_sha256"] == sha(encoded(campaign.job_list(r)))
    )
    require(all(j in campaign.job_list(r) for j in jobs[:cut]))
    out = CACHE / r.name / mode
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if mode == "ahead":
        todo = jobs[cut:]
        m.D = out
        if not (out / "before.json").exists():
            snap = m.snapshot(sorted({j["repo"] for j in todo}))
            require(not snap["sandboxes"])
            freeze(out / "before.json", dict(**snap, jobs_sha256=sha(encoded(todo))))
        snap = read(out / "before.json")
        require(snap["jobs_sha256"] == sha(encoded(todo)))
        require(
            all(v["rid"] == before["repos"][k]["rid"] for k, v in snap["repos"].items())
        )
    else:
        m.D = current
        todo = jobs[:cut]
    m.DEST = m.D / "bindings"
    other = current if mode == "ahead" else CACHE / r.name / "ahead"
    image_transfer.install(other)
    return out, todo


@contextlib.contextmanager
def transfer_slots(out, size):
    # The two lanes share 100 Mbps. A Docker redirect is valid for 3,000 s.
    # Current requests can reserve both lanes while one is still in use.
    # Lookahead only takes spare lanes, and never queues ahead of a current job.
    need = 2 if size > 10_000_000_000 else 1
    order = (1, 0) if out.name == "ahead" else (0, 1)
    with contextlib.ExitStack() as stack:
        claimed = set()
        files = [stack.enter_context((CACHE / f"lane-{k}").open("a")) for k in order]
        while len(claimed) < need and not (out / "yield").exists():
            with m.locked(CACHE / "dispatch"):
                # Only current work may wait while holding dispatch. Two large
                # images therefore cannot each keep half of the same grant.
                while len(claimed) < need and not (out / "yield").exists():
                    for f in files:
                        if f in claimed:
                            continue
                        try:
                            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            continue
                        claimed.add(f)
                        if len(claimed) == need:
                            break
                    if len(claimed) == need or out.name == "ahead":
                        break
                    time.sleep(2)
                if len(claimed) < need and out.name == "ahead":
                    for f in claimed:
                        fcntl.flock(f, fcntl.LOCK_UN)
                    claimed.clear()
            if len(claimed) < need:
                time.sleep(8 if out.name == "ahead" else 2)
        image_transfer.LOCAL.lanes = claimed
        try:
            yield len(claimed) == need and not (out / "yield").exists()
        finally:
            del image_transfer.LOCAL.lanes


def source_info(out, j):
    identity = assets.identity(j)
    source = out / "requests" / identity["source_sha256"]
    ref = j["image"]
    if not ref.startswith("docker.io/"):
        ref = "docker.io/" + ref
    require(sha(ref.encode()) == identity["source_sha256"] and not j.get("recipe"))
    path = source / "source.json"
    if not path.exists():
        metadata = None
        # The forecast only needs the approved candidate. The formal selection
        # still resolves the publisher reference again before locking its pins.
        if out.name == "ahead":
            for prior in sorted(CACHE.glob("t29-b*/ahead/requests/" + source.name + "/source.json"), reverse=True):
                old = read(prior)
                if old["source_sha256"] != identity["source_sha256"]:
                    continue
                digest = old["dev"]["manifest"]["sha256"]
                blob = m.CACHE / "manifests" / digest
                if blob.is_file() and m.digest(blob) == "sha256:" + digest:
                    metadata = old["dev"]
                    break
        if metadata is None:
            metadata = m.docker_probe(ref)
        require(metadata["platform"] == "linux/amd64")
        freeze(path, dict(identity, dev=metadata))
    item = read(path)
    require(all(item[k] == v for k, v in identity.items()))
    return source, item, ref


def publish_one(out, j):
    source, item, ref = source_info(out, j)
    h = item["dev"]["manifest"]["sha256"]
    tag = "sha-" + h[:24]
    with m.locked(CACHE / "manifests" / j["repo"] / h):
        folder = m.D / "mirror" / j["repo"] / tag
        if (source / "ready.json").exists():
            require(read(source / "ready.json")["digest"] == "sha256:" + h)
            return "done"
        if out.name == "ahead":
            # Never publish a digest under two ownership ledgers.
            for old in sorted(HERE.glob("t29-b*/runtime.json")):
                current = campaign.private(old.parent) / "images"
                loc = current / "mirror" / j["repo"] / tag
                if (loc / "receipt.json").exists() and not (
                    folder / "receipt.json"
                ).exists():
                    if (loc / "published.json").exists():
                        require(read(loc / "published.json")["digest"] == "sha256:" + h)
                    return "campaign"
        if m.inventory_tag(j["repo"], tag) or (folder / "published.json").exists():
            m.mirror(item, ref, j["repo"])
        else:
            published = m.published_layers(folder.parent)
            public_bytes = sum(
                layer["size"]
                for layer in read(m.CACHE / "manifests" / h)["layers"]
                if layer["digest"] not in published
            )
            with transfer_slots(out, public_bytes) as grant:
                if not grant:
                    return "yield"
                m.mirror(item, ref, j["repo"])
        result = m.bind(item, j["repo"])
        require(result["digest"] == "sha256:" + h and result["tag"] == tag)
        proof = folder / (
            "reused.json" if m.inventory_tag(j["repo"], tag) else "published.json"
        )
        freeze(
            source / "ready.json",
            dict(result, at=m.now(), proof=sha(proof.read_bytes())),
        )
        return "ready"


def run(n, mode, workers, metadata=False):
    require(mode in ("preload", "ahead", "sync") and 1 <= workers <= 8)
    with ledger.locked(CACHE / ("worker-" + mode)):
        out, todo = setup(n, mode)
        if mode == "preload":
            require(n == 1)
            pending = out / "pending.json"
            if not pending.exists():
                freeze(
                    pending,
                    [
                        assets.identity(j)["source_sha256"]
                        for j in todo
                        if not (
                            m.DEST / j["group"] / j["case_sha256"] / "source.json"
                        ).exists()
                    ],
                )
            todo = [
                j for j in todo if assets.identity(j)["source_sha256"] in read(pending)
            ]
            todo.sort(key=lambda j: ["smith", "swe_gym", "feature"].index(j["group"]))
        print(m.now(), mode, len(todo), flush=True)

        def publish(j):
            for attempt in range(3):
                if not metadata and (out / "yield").exists():
                    return "yield"
                try:
                    if metadata:
                        source_info(out, j)
                        return "metadata"
                    status = publish_one(out, j)
                    print(m.now(), j["group"], status, flush=True)
                    return status
                except Exception as exc:
                    err = dict(
                        at=m.now(),
                        kind=type(exc).__name__,
                        group=j["group"],
                        source=assets.identity(j)["source_sha256"],
                        lines=[
                            [Path(f.filename).name, f.lineno]
                            for f in traceback.extract_tb(exc.__traceback__)[-5:]
                        ],
                    )
                    freeze(out / "failures" / (sha(encoded(err)) + ".json"), err)
                    print(
                        err["at"], err["group"], err["kind"], err["lines"], flush=True
                    )
                    if attempt < 2:
                        time.sleep(8 * 2**attempt)
            return "failed"

        if n > 1 and not metadata:
            from native_queue import run as subscribe
            # Resolve pins before transmission so a missing layer never holds up
            # preparation of an otherwise ready case in the same shard.
            metadata = True
            with ThreadPoolExecutor(5) as pool:
                prep = Counter(pool.map(publish, todo))
            metadata = False
            print(m.now(), mode, prep, flush=True)
            if mode == "ahead":
                sync = out.parent / "sync/metadata.json"
                deadline = time.monotonic() + 150
                while not sync.exists() and time.monotonic() < deadline:
                    time.sleep(2)
                subscribe(n)
                return
            freeze(out / "metadata.json", dict(jobs=sha(encoded(todo))))
            def preexisting(j):
                f = out / "requests" / assets.identity(j)["source_sha256"] / "source.json"
                if not f.exists():
                    return False
                h = read(f)["dev"]["manifest"]["sha256"]
                return bool(m.inventory_tag(j["repo"], "sha-" + h[:24]))

            known = [j for j in todo if preexisting(j)]
            missing = [j for j in todo if j not in known]
            # Native workers claim the first four missing digests. Let the
            # transfer workers bind existing tags, then pick up the overflow.
            todo = known + missing[4:] + missing[:4]
            if n == 10 and missing:
                import threading
                threading.Thread(target=subscribe, args=(n,)).start()
        with ThreadPoolExecutor(workers) as pool:
            result = Counter(pool.map(publish, todo))
        print(m.now(), mode, result, flush=True)
        if mode == "sync":
            require(not result["failed"])
            campaign.synchronized(root_for(n), None)
        require(not result["failed"])


if __name__ == "__main__":
    os.umask(0o077)
    try:
        run(
            int(sys.argv[1]),
            sys.argv[2],
            int(sys.argv[3]),
            sys.argv[4:] == ["metadata"],
        )
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
            flush=True,
        )
        sys.exit(1)
