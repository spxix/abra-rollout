"""Run one unstarted SWE shard under its original lock with per-case image admission."""

from pathlib import Path
import os, sys, traceback, time
from batch import (
    campaign,
    assets,
    ledger,
    read,
    require,
    freeze,
    sha,
    encoded,
    root_for,
)
from image_queue import CACHE
from core import scheduler, controller, units
from backends import abra, mirror


class Admission:
    def __init__(self, n, tag):
        self.root = root = root_for(n)
        self.batch = b = root / (root.name + "-" + tag)
        p = scheduler.load(root)
        self.protocol = p
        shard = p["shards"][b.name]
        ((self.unit, u),) = shard["units"].items()
        self.name = u["dataset"]
        require(self.name in ("swe_gym", "feature", "smith") and shard["pilot"])
        self.samples = [ledger.Sample(self.name, cid, 1) for cid in u["ids"]]
        self.folder = campaign.private(root) / "images/bindings"
        jobs = scheduler.dependencies(p, campaign.job_list(root))[b.name]
        self.jobs = dict(zip(self.samples, jobs, strict=True))
        self.index = CACHE / root.name / ("preload" if n == 1 else "sync") / "requests"
        self.checks = b / "checks/image-admission"
        self.ready = {}
        self.original = campaign.binding
        self.candidates = units.candidates
        self.request = controller.request

    def path(self, j):
        return self.folder / self.name / j["case_sha256"]

    def expected(self, s, j):
        require(not j.get("recipe") and j["case_sha256"] == sha(s.case.encode()))
        ident = assets.identity(j)
        path = self.path(j) / "source.json"
        if not path.exists():
            path = self.index / ident["source_sha256"] / "source.json"
        meta = read(path)
        require(all(meta[k] == v for k, v in ident.items() if k != "case_sha256"))
        dev = meta["dev"]
        h = dev["manifest"]["sha256"]
        require(
            dev["platform"] == "linux/amd64"
            and len(h) == 64
            and all(c in "0123456789abcdef" for c in h)
        )
        manifest = mirror.CACHE / "manifests" / h
        require(mirror.digest(manifest) == "sha256:" + h)
        require(
            read(manifest)["config"]["digest"] == "sha256:" + dev["config"]["sha256"]
        )
        return dict(
            **ident,
            base_sha256=h,
            image=dict(
                repo="spx-sandbox/" + j["repo"],
                digest="sha256:" + h,
                tag="sha-" + h[:24],
            ),
        )

    def pin(self):
        self.pins = {s: self.expected(s, j) for s, j in self.jobs.items()}
        self.by_key = {v["case_sha256"]: v for v in self.pins.values()}
        require(len(self.by_key) == len(self.samples))
        return self

    def planned(self, root, name, ids):
        # Only the intended immutable digest goes in the prepared inputs. No
        # binding receipt is generated here. The publisher owns bound.json.
        require(
            root == self.root
            and name == self.name
            and ids == [s.case for s in self.samples]
        )
        return dict(assets.binding(name), cases=self.by_key)

    def refresh(self, write=True):
        new = [
            s
            for s, j in self.jobs.items()
            if s not in self.ready and (self.path(j) / "bound.json").is_file()
        ]
        if not new:
            return
        try:
            live = self.original(self.root, self.name, [s.case for s in new])["cases"]
        except RuntimeError:
            return
        for s in new:
            j = self.jobs[s]
            bound = self.path(j) / "bound.json"
            row = live[j["case_sha256"]].copy()
            h = row.pop("binding_sha256")
            require(row == self.pins[s] and h == sha(bound.read_bytes()))
            if write:
                proof = self.checks / (j["case_sha256"] + ".json")
                rec = dict(
                    sample=sha(encoded(vars(s))),
                    binding=h,
                    at=read(bound)["at"],
                    digest=row["image"]["digest"],
                )
                if not proof.exists():
                    freeze(proof, dict(rec, verified=abra.now()))
                require(all(read(proof)[k] == v for k, v in rec.items()))
            self.ready[s] = h

    def filter(self, groups, status):
        result = []
        for name, waiting, *args in groups:
            require(name == self.name)
            chosen = [s for s in waiting if s in self.ready]
            if chosen:
                result.append((name, chosen, *args))
        u = status[self.unit]
        if not u["blocked"] and u["state"] == "approved":
            u["waiting_images"] = u["waiting"] - sum(len(g[1]) for g in result)
            u["waiting"] -= u["waiting_images"]
        return result, status

    def eligible(self, *args, **kwargs):
        self.refresh()
        return self.filter(*self.candidates(*args, **kwargs))

    def checked_request(self, b, rows, group, kind, c, schedule, clear):
        require(b == self.batch)
        for s in group:
            proof = assets.binding_for(self.jobs[s], self.folder)
            require(
                proof.pop("binding_sha256") == self.ready[s] and proof == self.pins[s]
            )
            require(rows[s]["backend"] == "dind" and rows[s]["image"] == proof["image"])
        return self.request(b, rows, group, kind, c, schedule, clear)

    def check(self):
        self.refresh(False)
        groups = [(self.name, self.samples, True, False, 0)]
        status = {
            self.unit: dict(state="approved", waiting=len(self.jobs), blocked=False)
        }
        result, stat = self.filter(groups, status)
        chosen = [s for _, g, *_ in result for s in g]
        require(chosen == [s for s in self.samples if s in self.ready])
        require(stat[self.unit]["waiting"] == len(chosen))
        require(
            len(chosen)
            == sum((self.path(j) / "bound.json").exists() for j in self.jobs.values())
        )
        for s in self.samples:
            require((s in chosen) == scheduler.bound(self.folder, [self.jobs[s]]))
        print(
            abra.now(),
            self.name,
            "planned",
            len(self.samples),
            "ready",
            len(chosen),
            "waiting",
            len(self.samples) - len(chosen),
        )

    def run(self):
        b = self.batch
        with ledger.locked(b):
            require(not (b / "report.json").exists())
            cfg = campaign.config_for(self.root, self.protocol["shards"][b.name])
            require(cfg["source_commit"] == campaign.source_version())
            abra.preflight(cfg)
            scheduler.verify(
                self.root, self.protocol, read(self.root / "checks/pilots.json")
            )
            plan = self.checks / "plan.json"
            if not plan.exists():
                require(
                    not (b / "manifest.json").exists()
                    and not list(b.glob("runs/*/receipt.json"))
                )
            freeze(
                plan,
                dict(
                    dispatch=sha(Path(__file__).read_bytes()),
                    source=cfg["source_commit"],
                    campaign=cfg["campaign"],
                    images=sha(encoded(self.by_key)),
                    count=len(self.pins),
                ),
            )
            # This process serves only this shard. The parent scheduler sees
            # the same lock, snapshot, manifest and grant as a regular controller.
            campaign.binding = self.planned
            units.candidates = self.eligible
            controller.request = self.checked_request
            if not (b / "manifest.sha256").exists():
                campaign.prepare_batch(b)
            rows = ledger.manifest(b, campaign.BASE)
            require(
                list(rows) == self.samples
                and all(rows[s]["image"] == self.pins[s]["image"] for s in rows)
            )
            self.refresh()
            print(
                abra.now(),
                b.name,
                "ready",
                len(self.ready),
                "total",
                len(self.samples),
                flush=True,
            )
            controller.run(b)
            require(len(self.ready) == len(self.samples))
            live = self.original(self.root, self.name, [s.case for s in self.samples])[
                "cases"
            ]
            require(
                all(
                    live[k] == dict(self.pins[s], binding_sha256=self.ready[s])
                    for s, j in self.jobs.items()
                    for k in [j["case_sha256"]]
                )
            )
            print(abra.now(), b.name, "all bindings verified", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        gate = Admission(int(sys.argv[1]), sys.argv[2]).pin()
        if sys.argv[3] == "check":
            gate.check()
        elif sys.argv[3] == "run":
            gate.run()
        else:
            raise ValueError()
    except Exception as e:
        print(
            abra.now(),
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
            flush=True,
        )
        sys.exit(1)
