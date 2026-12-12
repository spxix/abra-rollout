"""Private, independently decompressible JSONL members and verified scored exports."""

import fcntl, gzip, hashlib, json, os, tempfile
from pathlib import Path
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


def validate(trace):
    sessions = trace["sessions"]
    ids = {s["id"] for s in sessions}
    roots = [s["id"] for s in sessions if not s["parent"]]
    if len(ids) != len(sessions) or len(roots) != 1 or not trace["events"]:
        raise ValueError("trajectory identity")
    parents = {s["id"]: s["parent"] for s in sessions}
    for s in sessions:
        current = s["id"]
        seen = set()
        while current != roots[0]:
            if current in seen or current not in parents:
                raise ValueError("broken parent link")
            seen.add(current)
            current = parents[current]
        if not s["contexts"] or not s["messages"] or len(s["sha256"]) != 64:
            raise ValueError("missing session context")
        contexts = {x["hash"] for x in s["contexts"]}
        if not s["requests"] or any(
            r["context"] not in contexts for r in s["requests"]
        ):
            raise ValueError("missing request context")
        calls = {}
        used = set()
        for m in s["messages"]:
            if m["role"] == "assistant":
                for block in m["content"]:
                    if block["type"] == "toolCall":
                        key = block["id"]
                        if key in used:
                            raise ValueError("duplicate tool call")
                        used.add(key)
                        calls[key] = block["name"]
            elif m["role"] == "toolResult":
                if calls.pop(m["toolCallId"], None) != m["toolName"]:
                    raise ValueError("unmatched tool result")
        if calls:
            # Pi may append an aborted tool result and an empty error turn
            # after the harness stops a multi-call turn. Only a trailing suffix
            # of that turn can lack results. Earlier holes remain fatal.
            messages = s["messages"]
            end = len(messages) - 1
            last = messages[end]
            if (
                last["role"] == "assistant"
                and not last.get("content")
                and last.get("stopReason") in ("error", "aborted", "cancelled")
            ):
                end -= 1
            while end >= 0 and messages[end]["role"] == "toolResult":
                end -= 1
            if (
                not trace.get("interrupted")
                or end < 0
                or messages[end]["role"] != "assistant"
            ):
                raise ValueError("missing tool result")
            terminal = [
                x["id"]
                for x in messages[end]["content"]
                if isinstance(x, dict) and x.get("type") == "toolCall"
            ]
            if terminal[-len(calls) :] != list(calls):
                raise ValueError("missing tool result")
            s["unexecuted_at_stop"] = sorted(calls)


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


def scored(root, s):
    folder = root / s.path
    score_bytes = (folder / "score.json").read_bytes()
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
    dest = packet(root, s, "answer") / identity["run"]
    archive = (dest / "archive.json").read_bytes()
    if sha(archive) != proof["archive_sha256"] or any(
        sha((dest / "files" / k).read_bytes()) != v for k, v in proof["files"].items()
    ):
        raise ValueError("archive digest")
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


def export(root, rows, report, args):
    base = material(root, next(iter(rows))).parents[1]
    out = directory(base / "exports")
    count = 0
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as tmp:
        path = Path(tmp.name)
        try:
            with gzip.GzipFile(fileobj=tmp, mode="wb", filename="", mtime=0) as stream:
                for s in rows:
                    if args.dataset and s.dataset != args.dataset:
                        continue
                    folder = root / s.path
                    if args.quarantine:
                        incident = root / "quarantine" / s.path / "incident.json"
                        if incident.exists():
                            stream.write(
                                line(dict(schema="abra.audit.v1", **read(incident)))
                            )
                            count += 1
                        continue
                    if (
                        not (folder / "score.json").exists()
                        or (root / "quarantine" / s.path).exists()
                    ):
                        continue
                    entry = scored(root, s)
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
                    stream.write(line(entry))
                    count += 1
            tmp.flush()
            os.fsync(tmp.fileno())
            with path.open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            target = out / (digest + ".jsonl.gz")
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
