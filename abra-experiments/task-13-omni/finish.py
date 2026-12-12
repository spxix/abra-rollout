"""Report, export, independently compare AgenticFS sources, and retire fully settled batches."""

from live import *
import collections


def finish(name):
    root = D / name
    v = read(root / "runtime.json")
    base = ROOT / (".task13-runtime-" + v["sha256"])
    rows = ledger.manifest(root, G, historical=True)
    if name.startswith("round4-"):
        import accept

        allocated = accept.selections(*accept.expansion())
        groups, _ = accept.expansion_batch(root)
        need(
            all(
                allocated[s.dataset, s.case] == root
                and m["backend"] in ("local", "dind")
                for s, m in rows.items()
            )
        )
        need(not list(root.glob("resources/*/templates.json")))

    def op(action):
        p = subprocess.run([P, "-B", D / "live.py", action, name], capture_output=True)
        if p.returncode:
            raise RuntimeError(action)
        return json.loads(p.stdout)

    report = op("report")
    x = op("export")
    if x["exported"]:
        if x["file"].endswith(".jsonl"):
            from core import trajectories

            path = (
                archive.material(root, next(iter(rows))).parents[1]
                / "exports"
                / x["file"]
            )
            raw = path.read_bytes()
            need(sha(raw) == x["sha256"])
            actual = [json.loads(line) for line in raw.splitlines()]
            # Match the per-batch projection even when later exports add subscores.
            import importlib.util

            spec = importlib.util.spec_from_file_location(
                "core.frozen_trajectories", base / "core/trajectories.py"
            )
            original = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(original)
            expected = [
                original.index_row(trajectories.scored(root, s))
                for s in rows
                if (root / s.path / "score.json").exists()
            ]
            need(actual == expected and len(actual) == x["exported"])
            freeze(
                root / "checks" / (x["sha256"] + "-source.json"),
                dict(remote=True, file=x["file"], verified=len(actual)),
            )
        else:
            import verify_export as verify

            verify.G = base
            verify.verify(root, x["file"], True)
        freeze(root / "checks" / (x["sha256"] + "-export.json"), x)
    if x["exported"] == len(rows):
        if name.startswith("round4-"):
            if isolated := accept.approved_units(root, groups):
                freeze(root / "checks/isolated-pilots.json", isolated)
        if not (root / "retirement.json").exists():
            op("retire")
        freeze(root / "checks/export.json", x)
    elif name.startswith("round4-") and report["quarantined"] + x["exported"] == len(
        rows
    ):
        accept.partial_export(root, rows, x)
    elif name.startswith("round5-") and report["quarantined"] + x["exported"] == len(rows):
        import accept

        need(not read(root / "status.json")["reserved"])
        pending = [issue for s in rows if (issue := accept.unresolved(root, s, reread=True))]
        need(len(pending) == report["quarantined"] and not (root / "retirement.json").exists())
        freeze(accept.partial_path(root, pending), dict(
            manifest=read(root / "manifest.sha256"), verified_scored=x["exported"],
            export=x, pending=pending, retired=False,
        ))
    evidence = {}
    for s in rows:
        f = root / s.path
        if not (f / "score.json").exists():
            continue
        a = read(f / "answer.json")
        evidence.setdefault(s.dataset, []).append(
            dict(
                case=s.case,
                sample=s.index,
                identity=a["identity"],
                termination=a["termination"],
                result=read(f / "score.json")["result"],
            )
        )
    freeze(root / "checks" / (x["sha256"] + "-examples.json"), evidence)
    print(name, x["exported"], len(rows), (root / "retirement.json").exists())


def ready_round5():
    from concurrent.futures import ThreadPoolExecutor

    candidates = []
    for path in sorted(D.glob("round5-*/status.json")):
        root = path.parent
        state = read(path)
        if state["reserved"] or state["scored"] + state["quarantined"] != state["planned"]:
            continue
        if (root / "retirement.json").is_file():
            continue
        if state["quarantined"]:
            import accept

            rows = ledger.manifest(root, G, historical=True)
            pending = [issue for s in rows if (issue := accept.unresolved(root, s))]
            if len(pending) == state["quarantined"] and accept.partial_path(root, pending).is_file():
                continue
        try:
            with ledger.locked(root):
                pass
        except BlockingIOError:
            continue
        candidates.append(root.name)
    def export_one(name):
        return subprocess.run([P, "-B", D / "finish.py", name]).returncode

    with ThreadPoolExecutor(max_workers=3) as workers:
        results = list(workers.map(export_one, candidates))
    need(not any(results))


def ready_batches(round4=False):
    import accept

    if round4:
        roots = set(accept.selections(*accept.expansion()).values())
    else:
        roots = [*D.glob("alignment-*"), *D.glob("round3-*")]
    for root in sorted(roots):
        if (
            not (root / "status.json").exists()
            or (root / "checks/acceptance.json").exists()
        ):
            continue
        state = read(root / "status.json")
        if (
            state["scored"] + (state["quarantined"] if round4 else 0)
            != state["planned"]
            or state["reserved"]
        ):
            continue
        try:
            with ledger.locked(root):
                pass
            if round4 and state["quarantined"]:
                rows = ledger.manifest(root, G, historical=True)
                if not accept.verified_partial(root, rows):
                    finish(root.name)
                need(accept.verified_partial(root, rows))
                print(
                    root.name,
                    "partial",
                    state["scored"],
                    state["quarantined"],
                    flush=True,
                )
                continue
            if not (root / "retirement.json").exists():
                finish(root.name)
            proof = accept.batch(root)
            freeze(root / "checks/acceptance.json", proof)
            print(root.name, "verified", flush=True)
        except Exception as exc:
            print(
                root.name,
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
                flush=True,
            )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["--ready", "--round5"]:
            ready_round5()
        elif sys.argv[1] == "--ready":
            ready_batches("--round4" in sys.argv)
        elif sys.argv[1].startswith("round5-"):
            import fcntl

            root = D / sys.argv[1]
            with (root / "checks/export.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    sys.exit(0)
                finish(root.name)
        else:
            finish(sys.argv[1])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
