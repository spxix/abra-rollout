"""Task-13 build, smoke preparation and frozen framework execution."""

from check import (
    D,
    T,
    G,
    ROOT,
    read,
    freeze,
    sha,
    encoded,
    abra,
    grade,
    ledger,
    inventory,
)
from pathlib import Path
import sys, os, subprocess, traceback, zipfile, io, shutil, json, re
from core.prepare import dependencies
from core import archive, units as gates
from core.files import write
from benchmarks import adapter

SOLVE_TIMEOUT_SEC = 10800
need = abra.require
W = ROOT.parent / ".codex/worktrees/task-13-omni/AbraNext"
P = Path.home() / ".cache/abra-leaderboard-official/venv/bin/python"
private = ROOT / ".private/task-13-omni"


def git(*args):
    return subprocess.check_output(
        ["git", *args], cwd=W, text=True, stderr=subprocess.DEVNULL
    ).strip()


def config(commit):
    c = dict(
        read(G / "configs/config.json"),
        commit=commit,
        image=None,
        solve_timeout_sec=SOLVE_TIMEOUT_SEC,
        slots=8,
        service_slots=12,
        judge_workers=4,
        verification_slots=4,
        sandbox_slots=12,
        isolation_mode="sample",
        min_batch=1,
        max_batch=4,
        merge_seconds=0,
    )
    return c


def gate_inventory(c):
    """Share a concurrent full-account read after authenticating this caller."""
    import datetime

    if c.get("score_protocol") == "task13-round5":
        now = datetime.datetime.now(datetime.UTC)
        paths = sorted(D.glob("round5-*/inventory.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in paths:
            raw = path.read_bytes()
            state = json.loads(raw)
            if state.get("failures") or not state.get("last_success") or not isinstance(state.get("active"), list):
                continue
            age = (now - datetime.datetime.fromisoformat(state["last_success"])).total_seconds()
            if not 0 <= age <= 30:
                continue
            peer = read(path.parent / "config.json")
            if any(peer.get(k) != c.get(k) for k in ("owner", "tenant", "platform_url", "revision", "commit", "score_protocol")):
                continue
            ids = state["active"]
            need(len(ids) == len(set(ids)) and all(re.fullmatch(r"[a-f0-9-]{36}", rid) for rid in ids))
            return ids, dict(source=str(path.relative_to(D)), observed_at=state["last_success"], sha256=sha(raw))
    return inventory.scan(), dict(source="account_scan", observed_at=abra.now())


def gate(c):
    import time, urllib.error
    from core.errors import RolloutError

    for attempt in range(3):
        try:
            clear = abra.preflight(c)
            active, account = gate_inventory(c)
            break
        except (TimeoutError, urllib.error.URLError, subprocess.TimeoutExpired, ValueError) as exc:
            # A changing paginated inventory can repeat a Run. Retry the whole
            # scan and still require a complete, unique result before submission.
            transient_http = isinstance(exc, RolloutError) and exc.http_status in (408, 429, 500, 502, 503, 504)
            if isinstance(exc, ValueError) and not transient_http and str(exc) != "incomplete inventory":
                raise
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    need(not grade.quota(c).paused())
    freeze(
        D / "checks" / ("preflight-" + abra.now().replace(":", "-") + ".json"),
        dict(
            commit=c["commit"],
            image=c["image"],
            revision=c["revision"],
            active=len(active),
            inventory=account,
            clear={k: len(v) for k, v in clear.items()},
            service=c["service"],
            quota=c["quota"],
            slots=c["slots"],
        ),
    )
    return clear


def select_service(c, service):
    if service is None:
        return
    quotas = {
        "ds41_metagross_tmp_router": "suwen-metagross",
        "deepseek-v41-flash-v6-four": "deepseek-v41-flash-v6-four",
        "deepseek-v41-flash-v6-six": "deepseek-v41-flash-v6-six",
        "deepseek-v41-flash-1017-public": "deepseek-v41-flash-1017-public",
    }
    need(service in quotas)
    c.update(service=service, quota=quotas[service])


def build(commit, absent=None, *, service=None):
    sys.path.insert(0, str(T.parent / "task-11-general-eval-refactor"))
    import calibrate as old

    need(
        re.fullmatch("[a-f0-9]{40}", commit)
        and git("rev-parse", "origin/wndai/task-13-omni")
        == commit
        == git("rev-parse", "HEAD")
    )
    old.commit = commit
    old.out = D / "g1" / commit[:12]
    old.c = config(commit)
    select_service(old.c, service)
    with ledger.locked(old.out):
        gate(old.c)
        # CLI 0.1.15 requires the repository in the request. Keep the rejected
        # pre-migration payload and its reservation intact.
        target = old.out / "default-abranext"
        freeze(target / "config.json", old.c)
        run = old.run

        def submit(root, kind, metadata, data):
            data = encoded(dict(json.loads(data), repo="abranext"))
            if absent:
                rec = abra.reconcile_absent(target, old.c, absent)
                need(rec["inputs"] == metadata and rec["kind"] == kind)
                need(abra.send(target, rec, data, grade.quota(old.c)))
            return run(target, kind, metadata, data)

        old.run = submit
        old.default()


def ready(commit):
    b = read(D / "g1" / commit[:12] / "build.json")
    need(
        b["commit"] == commit
        and b["answer_verified"]
        and b["platform"] == "linux/amd64"
    )
    return dict(config(commit), image=b["image"])


def snapshot(root, overrides=None):
    schedule = read(root / "schedule.json")
    files = sorted(set(dependencies(schedule["order"])))
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for p in files:
            z.writestr(
                zipfile.ZipInfo(p.relative_to(G).as_posix()),
                overrides[p] if overrides and p in overrides else p.read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
            )
    raw = data.getvalue()
    digest = sha(raw)
    name = "runtime/" + digest + ".zip"
    write(root.parent / name, raw)
    base = ROOT / (".task13-runtime-" + digest)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for k in z.namelist():
            write(base / k, z.read(k))
    subprocess.run(
        [P, "-B", base / "rollout", "check", root],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    freeze(
        root / "runtime.json",
        dict(snapshot=name, sha256=digest, manifest=read(root / "manifest.sha256")),
    )


def guest_limits(dataset):
    if dataset == "swe_smith":
        return dict(cpu=4, memory_mib=12288)
    return dict(cpu=2, memory_mib=8192)


def check_scope(selection):
    if "dr_tulu2" in selection:
        mod, lock, _ = adapter("dr_tulu2")
        active = {row["id"] for row in mod.active_rows(lock)}
        need(bool(selection["dr_tulu2"]) and set(selection["dr_tulu2"]) <= active)


def coverage_dispatch(selection, name):
    """Bind the user's run-coverage continuation to its frozen remaining cases."""
    path = D / "checks/round4/swe-coverage-resume.json"
    if not path.exists():
        return False
    approval = read(path)
    return (
        name == approval["batch"]
        and set(selection) == {"swe_rebench"}
        and len(selection["swe_rebench"]) == approval["count"]
        and sha(encoded([sha(cid.encode()) for cid in selection["swe_rebench"]]))
        == approval["ordered_cases_sha256"]
        and approval["manifest_sha256"] == read(D / "data/round4.json")["manifest_sha256"]
        and approval["hold_sha256"] == sha((D / "checks/round4/swe-hold.json").read_bytes())
    )


def check_dispatch(selection, name=None):
    if "swe_rebench" in selection and (D / "checks/round4/swe-hold.json").exists():
        if name and re.fullmatch(r"round5-[a-z0-9-]+", name):
            selection_record = read(D / name / "selection.json")
            need(selection_record["manifest_sha256"] == read(D / "data/round5.json")["manifest_sha256"])
            proof = read(D / name / "checks/inputs-swe_rebench.json")
            need(proof["swe_rebench"]["offline_count"] == len(selection["swe_rebench"]))
        elif not coverage_dispatch(selection, name):
            raise ValueError("SWE-rebench isolation incident")
    check_scope(selection)


def approve(name, unit, case, evidence_path, *, advance=False):
    gates.approve(D / name, unit, case, evidence_path, advance=advance)


def prepare(
    commit, name, selection, overrides=None, *, service=None, units=None, capacity=None
):
    check_dispatch(selection, name)
    root = D / name
    c = ready(commit)
    select_service(c, service)
    for dataset in selection.keys() & {"swe_smith", "ultraterminal"}:
        c.setdefault("resources_by_dataset", {})[dataset] = dict(
            cpuMillis=4000, memoryMiB=16384
        )
        c.setdefault("limits_by_dataset", {})[dataset] = guest_limits(dataset)
    schedule = read(G / "configs/schedule.json")
    schedule.update(order=list(selection), ids=selection)
    if units is not None:
        need(
            service == "ds41_metagross_tmp_router"
            and schedule["judge"]["quota"] == c["quota"]
        )
        schedule.update(units=units, unit_order=list(units))
        if name.startswith("round5-"):
            profile = read(D / "checks/round5/profile.json")
            need(c["commit"] == profile["commit"] and c["image"] == profile["image"])
            c.update(revision=profile["revision"], score_protocol="task13-round5")
            validated = read(root / "selection.json")["validated_units"]
            schedule["validated_units"] = {k: v for k, v in validated.items() if k in units}
        gates.partition(schedule)
        c["verification_peer_dirs"] = ["g1/" + commit[:12]]
        c = gates.resize(
            dict(c, **gates.CAPACITY, monitor_inventory=True), capacity or {}
        )
    else:
        need(capacity is None)
    gate(c)
    freeze(root / "config.json", c)
    freeze(root / "schedule.json", schedule)
    snapshot(root, overrides)


def pilot(commit, name, *datasets):
    public = {}
    for prior in ("omni-evaluation", "omni-deepswe", "omni-browsecomp-attachment"):
        public.update(read(D / prior / "schedule.json")["ids"])
    selection = {}
    overrides = {}
    for dataset in datasets:
        if dataset in public:
            selection[dataset] = public[dataset]
            continue
        evidence = read(
            sorted((D / "checks").glob("representatives-" + dataset + "-*.json"))[-1]
        )
        h = evidence["pilot_sha256"]
        chosen = read(
            private
            / "data/alignment-screen"
            / dataset
            / "representatives"
            / ("selection-" + h + ".json")
        )
        selection[dataset] = chosen["ids"]
        path = G / "benchmarks" / dataset / "source.json"
        lock = read(path)
        if dataset in ("swe_rebench", "tmax"):
            selection[dataset] = [
                cid for cid in selection[dataset] if sha(cid.encode()) in lock["cases"]
            ]
            need(selection[dataset])
        else:
            overrides[path] = encoded(dict(lock, pilot_sha256=h))
    prepare(commit, name, selection, overrides)


def swe_pilot(commit, language):
    mod, lock, _ = adapter("swe_rebench")
    ids = []
    for row in mod.selected(lock, None):
        if row["split"] != language:
            continue
        key = sha(row["id"].encode())[:12]
        root = D / "g1" / commit[:12]
        pair = [
            root / f"swe-{language}-{key}-{kind}" / "result.json"
            for kind in ("oracle", "nop")
        ]
        if all(p.exists() for p in pair):
            proofs = [read(p) for p in pair]
            need([v["result"]["score"] for v in proofs] == [1, 0])
            need(
                all(
                    v["image"].endswith("@" + mod.image(lock, row["id"])["digest"])
                    for v in proofs
                )
            )
            ids.append(row["id"])
    need(len(ids) == 1)
    prepare(commit, "alignment-swe-" + language, dict(swe_rebench=ids))


def operate(name, action, *options):
    root = D / name
    v = read(root / "runtime.json")
    raw = (root.parent / v["snapshot"]).read_bytes()
    need(sha(raw) == v["sha256"] and v["manifest"] == read(root / "manifest.sha256"))
    base = ROOT / (".task13-runtime-" + v["sha256"])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for k in z.namelist():
            need((base / k).resolve().is_relative_to(base))
            write(base / k, z.read(k))
    if action in ("run", "resume-unconfirmed"):
        need(not (root / "superseded-before-dispatch.json").exists())
        check_dispatch(read(root / "schedule.json")["ids"], name)
    if action == "run":
        gate(read(root / "config.json"))
    os.execv(P, [str(P), "-B", str(base / "rollout"), action, str(root), *options])


if __name__ == "__main__":
    os.umask(0o077)
    os.environ["PYTHONPATH"] = str(private / "main-extra")
    try:
        action, *args = sys.argv[1:]
        if action == "build":
            if "--service" in args:
                build(*args[:-2], service=args[-1])
            else:
                build(*args)
        elif action in ("approve", "advance"):
            approve(*args, advance=action == "advance")
        elif action == "swe-pilot":
            swe_pilot(*args)
        elif action == "pilot":
            pilot(*args)
        elif action == "prepare":
            prepare(
                *args[:2],
                read(Path(args[2])),
                service=args[3] if len(args) == 4 else None,
            )
        else:
            operate(args[0], action, *args[1:])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-7:]
            ],
        )
        sys.exit(1)
