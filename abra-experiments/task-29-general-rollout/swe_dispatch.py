"""Run the two supplemental lanes on the original shared grants and immutable digest ledger."""
from supplement import R, OUT, configure, sha, encoded, campaign, ledger, scheduler, LIMIT, allocation, m, assets
from supplement import require, read, PRIVATE, HERE, advance, rolling, abra, failure, freeze, ThreadPoolExecutor
import time, os, sys, json, flow, relay


def bind():
    m.D = campaign.private(R)/"images"
    m.DEST = m.D/"bindings"
    jobs = campaign.job_list(R)
    require(sha((m.D/"before.json").read_bytes()) == read(R/"preflight.json")["before"])
    require(read(m.D/"before.json")["jobs_sha256"] == sha(encoded(jobs)))
    waiting = {}
    def one(j):
        identity = assets.identity(j)
        case = m.DEST/j["group"]/j["case_sha256"]
        v = read(case/"source.json")
        require(all(v[k] == w for k,w in identity.items()))
        pin = v["dev"]["manifest"]["sha256"]
        tag = "sha-"+pin[:24]
        if m.inventory_tag(j["repo"],tag) != "sha256:"+pin:
            require(pin in read(R/"checks/subscriptions.json"))
            src = OUT/"sync/requests"/identity["source_sha256"]/"ready.json"
            if not src.exists():
                return False
            proof = m.D/"mirror"/j["repo"]/tag/"published.json"
            require(read(src)["proof"] == sha(proof.read_bytes()) and read(proof)["digest"] == "sha256:"+pin)
        require(m.sync(j))
        assets.binding_for(j, m.DEST)
        return True
    with ledger.locked(PRIVATE/R.name/"bind"), ThreadPoolExecutor(6) as workers:
        while jobs:
            jobs = [j for j,ok in zip(jobs, workers.map(one,jobs), strict=True) if not ok]
            if jobs:
                time.sleep(4)


def grants():
    with ledger.locked(PRIVATE/"flow"):
        old = [f.parent for f in HERE.glob("t29-b*/runtime.json") if f.parent != R]
        require(len(old)==35 and all(allocation.totals(read(r/"allocation.json")) == allocation.ZERO for r in old))
        cfg = campaign.experiment(R)["config"]
        require(cfg["limits"] == LIMIT)
        probe = flow.Probe(R, flow.LEVELS)
        log = R/"checks/global.jsonl"
        cap, sample = LIMIT["slots"], 0
        if log.exists():
            cap = json.loads(log.read_text().splitlines()[-1])["target"]
            probe.ceiling = cap
        while True:
            with allocation.transaction(R) as (state, limits):
                require(limits == LIMIT)
                mapped = {R/k:rec for k,rec in state.items()}
                meta = {b:(cfg["grants"][b.name],scheduler.snapshot(b)) for b in mapped}
                flow.assign(mapped, meta, dict(limits, slots=cap), cap)
                booked = allocation.totals(state)
            done = booked == allocation.ZERO and all(scheduler.finished(v) for _,v in meta.values())
            if done or time.monotonic() >= sample:
                sample = time.monotonic()+15
                counts = probe.counters()
                for _,s in meta.values():
                    if s:
                        counts.update(scored=s["scored"], archive=s["archive_backlog"], verify_wait=s["verify_backlog"],
                                      unobserved=s["unobserved"], judge_paused=int(s["judge_paused"]))
                        counts.update({"platform_"+k:v for k,v in s["states_by_lane"].get("answer",{}).items()})
                target, reason, window = probe.evaluate(cap, time.monotonic(), counts)
                row = dict(at=abra.now(), slots=cap, target=target, booked=booked, reason=reason,
                           window=window, counts=counts, done=done)
                with log.open("a") as f:
                    print(json.dumps(row), file=f, flush=True)
                    os.fsync(f.fileno())
                cap = target
            if done:
                return
            time.sleep(3)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        configure()
        command=sys.argv[1]
        if command == "bind":
            bind()
        elif command == "grants":
            grants()
        else:
            require(command in ("gym", "smith"))
            relay.predecessors = lambda r:rolling.roots(10)
            relay.worker(R/(R.name+"-"+command))
        print(abra.now(),command,"complete",flush=True)
    except Exception as e:
        failure(e)
        sys.exit(1)
