"""One immutable experiment identity for dispatch, reporting and retirement."""

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import re
from pathlib import Path
from .errors import RolloutError
from .files import freeze, read, sha


@dataclass(frozen=True)
class Sample:
    dataset: str
    case: str
    index: int

    def __post_init__(self):
        if not all(
            re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*", x)
            for x in (self.dataset, self.case)
        ):
            raise ValueError("invalid sample path")
        if type(self.index) is not int or self.index < 1:
            raise ValueError("invalid sample index")

    @property
    def path(self):
        return Path(self.dataset, self.case, f"sample_{self.index}")


@contextmanager
def locked(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def isolation_limits(config):
    window = config.get("isolation_window", 20)
    threshold = config.get("isolation_threshold", 5)
    if not (type(window) is type(threshold) is int and 1 <= threshold <= window):
        raise ValueError("invalid isolation window or threshold")
    return window, threshold


def protocol(root):
    config = read(root / "config.json")
    from .inventory import isolation_mode

    isolation_mode(config)
    isolation_limits(config)
    schedule = read(root / "schedule.json")
    for key in (
        "isolation_mode",
        "mode",
        "slots",
        "grading_workers",
        "verification_slots",
        "archive_workers",
        "sandbox_slots",
    ):
        config.pop(key, None)
    schedule.pop("generation_slots", None)
    return dict(config=config, schedule=schedule)


def snapshot(base, files):
    return {
        p.relative_to(base).as_posix(): sha(p.read_bytes()) for p in sorted(set(files))
    }


def check(root, base, files, cases):
    identity = protocol(root)
    schedule = identity["schedule"]
    n = schedule.get("samples_per_case", 1)
    if type(n) is not int or n < 1:
        raise RolloutError("invalid_config", "manifest", field="samples_per_case")
    order = schedule["order"]
    if not order or len(set(order)) != len(order) or set(order) != set(cases):
        raise ValueError("dataset coverage")
    selection = schedule.get("ids", {})
    if not isinstance(selection, dict) or selection.keys() - cases.keys():
        raise ValueError("select ids by dataset")
    overrides = schedule.get("samples_per_case_by_dataset", {})
    if not isinstance(overrides, dict) or overrides.keys() - cases.keys():
        raise ValueError("invalid sampling overrides")
    groups = []
    for dataset in order:
        count = overrides.get(dataset, n)
        if type(count) is not int or count < 1:
            raise RolloutError("invalid_config", "manifest", field="samples_per_case")
        ids = selection.get(dataset, list(cases[dataset]))
        if (
            not isinstance(ids, list)
            or not ids
            or len(set(ids)) != len(ids)
            or set(ids) - cases[dataset].keys()
        ):
            raise ValueError("invalid case selection")
        for cid in ids:
            Sample(dataset, cid, 1)
            groups.append(
                dict(dataset=dataset, case=cid, count=count, inputs=cases[dataset][cid])
            )
    freeze(
        root / "manifest.json",
        dict(**identity, versions=snapshot(base, files), schema=2, cases=groups),
    )

    freeze(root / "manifest.sha256", sha((root / "manifest.json").read_bytes()))


def manifest(root, base, *, historical=False, archived=False):
    if read(root / "manifest.sha256") != sha((root / "manifest.json").read_bytes()):
        raise RolloutError("protocol_drift", "manifest", field="manifest")
    m = read(root / "manifest.json")
    frozen = dict(
        m,
        config={
            k: v for k, v in m["config"].items() if k not in ("mode", "isolation_mode")
        },
    )
    if any(frozen[k] != v for k, v in protocol(root).items()):
        raise RolloutError("protocol_drift", "manifest", field="schedule")
    # Capacity changes and wire-audit fixes can coexist with unfinished dispatch.
    # Keep the original manifest, inputs, receipts and dispatcher immutable.
    recovery_update = root / "recovery-update.json"
    if recovery_update.exists() and not (historical or archived):
        from . import recovery
        binding=read(recovery_update)
        expected=recovery.version(root,base)
        if any(binding[k]!=v for k,v in expected.items()) or any(
            sha((root/"runs"/rid/"receipt.json").read_bytes())!=h for rid,h in binding["receipts"].items()
        ):
            raise ValueError("recovery runtime drift")
        historical=True
    change = root / "operational-update.json"
    if change.exists() and not (historical or archived):
        from . import campaign, allocation
        update = read(change)
        changed = {p: sha((base / p).read_bytes()) for p, h in m["versions"].items()
                   if sha((base / p).read_bytes()) != h}
        if (update["source_commit"] != campaign.source_version()
                or update["manifest"] != read(root / "manifest.sha256")
                or update["versions"] != changed
                or not set(changed) <= {"core/ledger.py", "core/allocation.py", "backends/audit.py", "core/judge_slots.py"}
                or update["capacity"] != allocation.bound_for(root.parent)
                or any(sha((root / "runs" / rid / "receipt.json").read_bytes()) != digest
                       for rid, digest in update["receipts"].items())):
            raise ValueError("operational change drift")
        historical = True
    audit_resume = root / "audit-replay.json"
    if audit_resume.exists() and not (historical or archived):
        from . import campaign
        binding = read(audit_resume)
        if binding["source_commit"] != campaign.source_version() or binding["manifest"] != read(root/"manifest.sha256"):
            raise ValueError("audit replay drift")
        changed = {p for p,h in m["versions"].items() if sha((base/p).read_bytes()) != h}
        if not changed <= {"core/ledger.py","core/archive.py","core/decisions.py","backends/collect.py","backends/audit.py"}:
            raise ValueError("unexpected replay change")
        historical = True
    else:
        audit_resume = None
    repairs = list((root / "repairs").glob("*.json"))
    if repairs:
        from . import campaign, reconcile

        if not (historical or archived):
            version = campaign.source_version()
            if any(read(p)["source_commit"] != version for p in repairs):
                raise ValueError("recovery runtime changed")
        historical = True
    if (
        not historical
        and snapshot(base, [base / p for p in m["versions"]]) != m["versions"]
    ):
        # A post-run audit can be fixed independently of the frozen dispatcher.
        if not (archived and m["config"].get("campaign")):
            raise ValueError("runtime changed")
        historical = True
    if historical:
        import subprocess

        mapping = root.parent / "sources.json"
        source = read(mapping)["batches"].get(root.name) if mapping.exists() else None
        commit = m["config"].get("source_commit", "")
        if source:
            if source["manifest"] != read(root / "manifest.sha256"):
                raise ValueError("historical manifest drift")
            commit = source["commit"]
        if not re.fullmatch("[a-f0-9]{40}", commit):
            raise ValueError("invalid historical commit")
        for path, expected in m["versions"].items():
            raw = subprocess.check_output(
                ["git", "show", f"{commit}:{base.name}/{path}"],
                cwd=base,
                stderr=subprocess.DEVNULL,
            )
            if sha(raw) != expected:
                raise ValueError("historical source drift")
    rows = {}
    if m.get("schema", 1) == 1 and "cases" not in m:
        for row in m["rows"]:
            sample = Sample(**row["sample"])
            if sample in rows:
                raise ValueError("duplicate sample")
            rows[sample] = row["inputs"]
    elif m.get("schema") == 2 and "rows" not in m:
        for group in m["cases"]:
            count = group["count"]
            if type(count) is not int or count < 1:
                raise RolloutError(
                    "invalid_config", "manifest", field="samples_per_case"
                )
            for i in range(1, count + 1):
                sample = Sample(group["dataset"], group["case"], i)
                if sample in rows:
                    raise ValueError("duplicate sample")
                rows[sample] = group["inputs"]
    if not rows:
        raise ValueError("invalid manifest")
    if audit_resume:
        from .grade import original
        for sample in rows:
            record = root / sample.path / "answer.json"
            answer = read(record)
            if sha(record.read_bytes()) != binding["answers"][str(sample.path)] or answer["sample"] != vars(sample):
                raise ValueError("audit requires frozen answers")
            original(root, sample, answer["artifacts"], "answer")
    for p in repairs:
        reconcile.apply_repair(root, rows, p)
    return rows


def record_answer(root, sample, identity, artifacts, termination):
    if not all(identity.get(k) for k in ("run", "session", "task")) or not (
        identity.get("execution") or identity.get("layout") == "session"
    ):
        raise ValueError("incomplete trajectory identity")
    freeze(
        root / sample.path / "answer.json",
        dict(
            sample=vars(sample),
            identity=identity,
            artifacts=artifacts,
            termination=termination,
        ),
    )


def record_score(root, sample, result):
    folder = root / sample.path
    freeze(
        folder / "score.json",
        dict(
            sample=vars(sample),
            answer_sha256=sha((folder / "answer.json").read_bytes()),
            result=result,
        ),
    )


def summary(root, base, metrics, *, rows=None):
    from .groups import case_stats, aggregate
    from .progress import Journal
    from benchmarks import adapter

    groups = {}
    cases = {}
    rows = rows if rows is not None else manifest(root, base)
    journal = Journal(root, read(root / "config.json"), readonly=True)
    missing = []
    from .decisions import effective

    final = effective(root, rows)
    recorded = Counter()
    isolated = journal.quarantine
    if not isolated.issubset(rows):
        raise ValueError("invalid quarantine membership")
    for sample, meta in rows.items():
        group = groups.setdefault(
            sample.dataset,
            dict(
                planned=0,
                scored=0,
                quarantined=0,
                backend=meta.get("backend"),
                labels=Counter(),
                totals=Counter(),
            ),
        )
        group["planned"] += 1
        group["quarantined"] += int(sample in isolated)
        values = cases.setdefault(sample.dataset, {}).setdefault(sample.case, [])
        values.append(None)
        folder = root / sample.path
        result = None
        if (folder / "score.json").exists():
            recorded[sample.dataset] += 1
            if sample not in journal.scores:
                missing.append((folder / "score.json", sample))
            score = read(folder / "score.json")
            answer = folder / "answer.json"
            if (
                score["sample"] != vars(sample)
                or read(answer)["sample"] != vars(sample)
                or score["answer_sha256"] != sha(answer.read_bytes())
            ):
                raise ValueError("score provenance mismatch")
            result = score["result"]
        if final is not None:
            result = final[sample]["result"]
        if result is None:
            continue
        for key, allowed in metrics[sample.dataset].items():
            if allowed is None:
                # A continuous metric needs the adapter's scoring evidence for validation.
                if not adapter(sample.dataset)[0].valid_metric(key, result):
                    raise ValueError("invalid continuous metric")
            elif type(result[key]) is not int or result[key] not in allowed:
                raise ValueError("invalid metric")
            group["totals"][key] += result[key]
        values[-1] = result
        group["labels"][result["label"]] += 1
        group["scored"] += 1
    journal.recover_scores(missing)
    for name, g in groups.items():
        if (
            journal.count[name] != recorded[name]
            or journal.isolated[name] != g["quarantined"]
        ):
            raise ValueError("settlement mismatch")
        if any(len(v) > 1 for v in cases[name].values()):
            passed = lambda r: r["score"] == 1
            if metrics[name].get("score") and min(metrics[name]["score"]) < 0:
                passed = adapter(name)[0].passed
            g["sampling"] = aggregate(
                {
                    cid: case_stats(v, metrics[name], passed)
                    for cid, v in cases[name].items()
                },
                metrics[name],
            )
        g["pending"] = g["planned"] - g["scored"]
        if final is not None:
            g["audited_pending"] = g["pending"]
            g["original_regular"] = recorded[name]
        g["percent"] = (
            {k: 100 * v / g["planned"] for k, v in g["totals"].items()}
            if not g["pending"]
            else None
        )
    return dict(
        groups=groups,
        isolation={b: journal.stats(b) for b in groups},
        quarantined=len(isolated),
        scored_all=all(not g["pending"] for g in groups.values()),
    )


def require_scored(root, base, metrics):
    if not summary(root, base, metrics)["scored_all"]:
        raise ValueError("unsettled planned samples")
