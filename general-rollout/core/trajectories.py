"""Private, independently decompressible JSONL members and verified scored exports."""

import fcntl, gzip, hashlib, json, os, tempfile
from pathlib import Path
from backends.collect import validate
from .files import sha, read
from .archive import material, packet


def line(value):
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    ).encode()


def directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.resolve() != path or path.stat().st_mode & 0o077:
        raise ValueError("unsafe private directory")
    return path


def store(base, trace):
    validate(trace)
    raw = line(trace)
    blob = gzip.compress(raw, compresslevel=4, mtime=0)
    folder = directory(base / "trajectories")
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        paths = sorted(folder.glob("part-*.jsonl.gz"))
        index = int(paths[-1].name[5:13]) if paths else 0
        if paths and paths[-1].stat().st_size + len(blob) > 64 * 1024**2:
            index += 1
        path = folder / f"part-{index:08d}.jsonl.gz"
        with os.fdopen(
            os.open(
                path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600
            ),
            "ab",
        ) as f:
            offset = f.tell()
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        return dict(file=path.name, offset=offset, size=len(blob), sha256=sha(raw))


def load(base, ref):
    folder = base / "trajectories"
    path = folder / ref["file"]
    if path.parent != folder or path.resolve() != path or path.stat().st_mode & 0o077:
        raise ValueError("unsafe trajectory path")
    with path.open("rb") as f:
        f.seek(ref["offset"])
        raw = gzip.decompress(f.read(ref["size"]))
    if sha(raw) != ref["sha256"]:
        raise ValueError("trajectory digest")
    trace = json.loads(raw)
    validate(trace)
    return trace


def score_path(root, s):
    folder = root / s.path
    incident = root / "quarantine" / s.path / "incident.json"
    standard = folder / "score.json"
    separate = folder / "adjudication.json"
    if separate.exists():
        if standard.exists() or not incident.exists():
            raise ValueError("conflicting adjudication")
        return separate
    if standard.exists() and not incident.exists():
        return standard
    return None


def scored(root, s):
    folder = root / s.path
    path = score_path(root, s)
    if path is None:
        raise ValueError("unresolved score")
    score_bytes = path.read_bytes()
    score = json.loads(score_bytes)
    raw = (folder / "answer.json").read_bytes()
    answer = json.loads(raw)
    proof = answer["artifacts"]
    identity = answer["identity"]
    if (
        score["answer_sha256"] != sha(raw)
        or score["sample"] != vars(s)
        or answer["sample"] != vars(s)
        or proof["identity"] != identity
    ):
        raise ValueError("score identity")
    if path.name == "adjudication.json":
        incident = root / "quarantine" / s.path / "incident.json"
        if not (
            score["identity"] == identity
            and score["manifest"] == read(root / "manifest.sha256")
            and score["archive_sha256"] == proof["archive_sha256"]
            and score["incident_sha256"] == sha(incident.read_bytes())
            and read(incident)["sample"] == vars(s)
            and score["reference"]
            == sha((material(root, s) / "reference.json").read_bytes())
            and score["additional_generation"] == 0
            and score["result"]["origin"] == "independent_replay"
        ):
            raise ValueError("adjudication identity")
    dest = packet(root, s, "answer") / identity["run"]
    archive = (dest / "archive.json").read_bytes()
    if sha(archive) != proof["archive_sha256"] or any(
        sha((dest / "files" / k).read_bytes()) != v for k, v in proof["files"].items()
    ):
        raise ValueError("archive digest")
    if "source" in proof:
        from .archive import read_source

        ref = proof["source"]
        read_source(root, s, proof, json.loads(archive))
        if not ref["verified"]:
            raise ValueError("incomplete AgenticFS trajectory")
        return dict(
            sample=vars(s),
            identity=identity,
            termination=answer["termination"],
            result=score["result"],
            source=ref,
            clean=answer["termination"] in ("stop", "end_turn")
            and not any(
                json.loads(archive)["receipt"].get(k)
                for k in ("budget_exhausted", "step_limit_reached", "export_error")
            ),
        )
    ref = json.loads(archive)["trajectory"]
    trace = load(material(root, s).parents[1], ref)
    if (
        trace["session"] != identity["session"]
        or trace["task"] != identity["task"]
        or trace.get("execution") != identity.get("execution")
    ):
        raise ValueError("trajectory origin")
    primary = next(session for session in trace["sessions"] if not session["parent"])
    receipt = json.loads(archive)["receipt"]
    return dict(
        schema="abra.messages.v1",
        messages=primary["messages"],
        contexts=primary["contexts"],
        clean=not any(
            receipt.get(k)
            for k in ("budget_exhausted", "step_limit_reached", "export_error")
        )
        and answer["termination"] in ("stop", "end_turn"),
        sample=vars(s),
        identity=identity,
        termination=answer["termination"],
        artifacts=proof["files"],
        result=score["result"],
        score_sha256=sha(score_bytes),
        answer_sha256=sha(raw),
        archive_sha256=sha(archive),
        trajectory_sha256=ref["sha256"],
        trajectory=trace,
    )


def index_row(entry):
    result = entry["result"]
    parts = {
        k: v
        for k, v in result.items()
        if k
        in (
            "matched",
            "weights",
            "exact",
            "strict",
            "loose",
            "instruction_strict",
            "instruction_loose",
            "follow_instruction_list",
            "passed",
            "total",
            "results",
            "parsed_counts",
        )
    }
    identity = entry["identity"]
    row = dict(
        **entry["sample"],
        path=entry["source"]["path"],
        **{k: identity[k] for k in ("run", "session", "task")},
        score=result["score"],
        termination=entry["termination"],
    )
    if "decision" in entry:
        row.update(entry["decision"])
    if parts:
        row["subscores"] = parts
    return row


def export(root, rows, report, args):
    from contextlib import nullcontext
    from concurrent.futures import ThreadPoolExecutor

    from . import decisions

    final = decisions.effective(root, rows)
    config = root / "config.json"
    indexed = (
        config.exists()
        and read(config).get("trajectory_storage") == "agenticfs"
        and not args.quarantine
    )
    base = material(root, next(iter(rows))).parents[1]
    out = directory(base / "exports")
    count = 0
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as tmp:
        path = Path(tmp.name)
        try:
            with (
                (
                    nullcontext(tmp)
                    if indexed
                    else gzip.GzipFile(fileobj=tmp, mode="wb", filename="", mtime=0)
                ) as stream,
                ThreadPoolExecutor(6) if indexed else nullcontext() as pool,
            ):
                samples = [
                    s
                    for s in rows
                    if (not args.dataset or s.dataset == args.dataset)
                    and (
                        args.quarantine
                        or (
                            final[s]["result"]
                            if final is not None
                            else score_path(root, s)
                        )
                    )
                ]
                if indexed:
                    entries = pool.map(
                        lambda s: (
                            decisions.entry(root, s, final[s])
                            if final is not None
                            else scored(root, s)
                        ),
                        samples,
                    )
                for s in samples:
                    if args.quarantine:
                        incident = root / "quarantine" / s.path / "incident.json"
                        if incident.exists():
                            stream.write(
                                line(dict(schema="abra.audit.v1", **read(incident)))
                            )
                            count += 1
                        continue
                    entry = next(entries) if indexed else scored(root, s)
                    result = entry["result"]
                    if not args.min_score <= result["score"] <= args.max_score:
                        continue
                    if args.clean and not entry["clean"]:
                        continue
                    if args.min_variance is not None:
                        group = (
                            report["groups"][s.dataset]
                            .get("sampling", {})
                            .get("cases", {})
                            .get(s.case)
                        )
                        if (
                            not group
                            or group["pending"]
                            or group["metrics"]["score"]["variance"] < args.min_variance
                        ):
                            continue
                    stream.write(line(index_row(entry) if indexed else entry))
                    count += 1
            tmp.flush()
            os.fsync(tmp.fileno())
            with path.open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            target = out / (digest + (".jsonl" if indexed else ".jsonl.gz"))
            try:
                os.link(path, target)
            except FileExistsError:
                with target.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                        raise ValueError("export drift")
            return dict(
                file=target.name, sha256=digest, exported=count, planned=len(rows)
            )
        finally:
            path.unlink(missing_ok=True)


def verify_index(root, rows, result, *, assessed=None):
    """Compare an unfiltered export with the same immutable score and source records."""
    path = material(root, next(iter(rows))).parents[1] / "exports" / result["file"]
    raw = path.read_bytes()
    if sha(raw) != result["sha256"]:
        raise ValueError("export digest")
    actual = [json.loads(line) for line in raw.splitlines()]
    from . import decisions

    final = decisions.effective(root, rows)
    if final is not None:
        expected = [
            index_row(decisions.entry(root, s, r))
            for s, r in final.items()
            if r["state"] == "scored"
        ]
    elif assessed is None:
        expected = [index_row(scored(root, s)) for s in rows if score_path(root, s)]
    else:
        # Derive membership from independent replay, including adjudicated incidents.
        expected = []
        for s in rows:
            row = assessed.get(s)
            if row is None or row["score"] is None:
                continue
            result_record = read(score_path(root, s))["result"]
            if result_record["score"] != row["score"]:
                raise ValueError("assessed score differs from record")
            expected.append(
                index_row(
                    dict(
                        sample=vars(s),
                        identity=row["identity"],
                        source={"path": row["original"]},
                        result=result_record,
                        termination=row["termination"],
                    )
                )
            )
    if actual != expected or len(actual) != result["exported"]:
        raise ValueError("export identity")
    return len(actual)
