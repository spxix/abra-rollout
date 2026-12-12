"""One-time migration. Every pool is replayed byte-for-byte before retiring copies."""

import collections
import hashlib
import json
import os
import re
import subprocess
import sys
import traceback
from pathlib import Path

D = Path(__file__).resolve().parents[1]
BASE = D.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))
from core.pool import ENTRY, DATA, records
from core.files import freeze, sha, read, write, encoded

OLD = BASE / ".private/task-13-omni"
OUT = D / "checks/round6"
HOME = DATA / "processed/omni"


def require(test):
    if not test:
        raise ValueError("migration invariant")


def audit(root):
    for base, dirs, files in os.walk(root):
        for p in [Path(base), *(Path(base, k) for k in files)]:
            require(
                not p.is_symlink()
                and p.stat().st_mode & 0o777 == (0o700 if p.is_dir() else 0o600)
            )
        require(not any((Path(base, d)).is_symlink() for d in dirs))


def groups():
    parts = collections.defaultdict(list)
    for p in sorted((OLD / "pools").rglob("*.jsonl")):
        name = re.split(r"[-.]|_candidates", p.name, 1)[0]
        parts[name].append(p)
    return sorted(
        parts.items(), key=lambda pair: -sum(p.stat().st_size for p in pair[1])
    )


def index():
    audit(OLD / "pools")
    audit(DATA / "pools")
    active = read(D / "data/active.json")["pools"]
    for name, paths in groups():
        done = OUT / "pools" / (name + ".json")
        if done.exists():
            continue
        positions = {}
        store = DATA / "processed/records" / (name + ".bin")
        store.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = store.with_suffix(".partial")
        stats = {}
        with tmp.open("wb") as f:
            for p in paths:
                idx = bytearray()
                h = hashlib.sha256()
                with p.open("rb") as src:
                    for line in src:
                        h.update(line)
                        key = hashlib.sha256(line).digest()
                        if key not in positions:
                            row = json.loads(line)
                            identity = hashlib.sha256(str(row["id"]).encode()).digest()
                            positions[key] = (f.tell(), identity)
                            f.write(line)
                        pos, identity = positions[key]
                        idx.extend(ENTRY.pack(pos, len(line), key, identity))
                digest = h.hexdigest()
                if "-accepted-" in p.name or "-pilot-" in p.name:
                    require(digest in p.name)
                write(DATA / "pools" / name / (digest + ".idx"), idx)
                stats[str(p.relative_to(OLD / "pools"))] = dict(
                    sha256=digest,
                    index_sha256=sha(idx),
                    count=len(idx) // ENTRY.size,
                    bytes=p.stat().st_size,
                )
            f.flush()
            os.fsync(f.fileno())
        if store.exists():
            with store.open("rb") as a, tmp.open("rb") as b:
                require(
                    hashlib.file_digest(a, "sha256").digest()
                    == hashlib.file_digest(b, "sha256").digest()
                )
            tmp.unlink()
        else:
            tmp.rename(store)
        for binding in {v["sha256"]: v for v in stats.values()}.values():
            require(sum(1 for _ in records(name, binding)) == binding["count"])
        if name in active:
            require(
                any(
                    v["sha256"] == active[name]["sha256"]
                    and v["count"] == active[name]["accepted"]
                    for v in stats.values()
                )
            )
        freeze(
            done, dict(unique=len(positions), stored=store.stat().st_size, views=stats)
        )
        print(name, len(stats), len(positions), flush=True)
    current = {}
    for name, x in active.items():
        info = read(OUT / "pools" / (name + ".json"))
        current[name] = next(
            v for v in info["views"].values() if v["sha256"] == x["sha256"]
        )
    freeze(D / "data/indices.json", current)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        for root in (DATA, BASE / ".private"):
            require(root.stat().st_mode & 0o777 == 0o700)
            subprocess.run(
                ["git", "check-ignore", "-q", str(root / "probe")], cwd=BASE, check=True
            )
        index()
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)


def versions():
    """Import verified dependency trees into a local Git history, without checkout."""
    import zipfile
    import tempfile
    import functools

    folder = D / "runtime"
    snapshots = {}
    git_env = dict(
        os.environ,
        GIT_AUTHOR_NAME="Codex",
        GIT_AUTHOR_EMAIL="codex@users.noreply.github.com",
        GIT_COMMITTER_NAME="Codex",
        GIT_COMMITTER_EMAIL="codex@users.noreply.github.com",
    )

    def git(*args, raw=b""):
        return (
            subprocess.check_output(
                ["git", *args],
                cwd=BASE,
                input=raw,
                env=git_env,
                stderr=subprocess.DEVNULL,
            )
            .decode()
            .strip()
        )

    def blob(data):
        return git("hash-object", "-w", "--stdin", raw=data)

    blobs = {}
    head = "da888eca1041b93f2ea3c19d03563d615ac83e8a"
    revs = {}
    with tempfile.TemporaryDirectory() as tmp:
        git_env["GIT_INDEX_FILE"] = str(Path(tmp) / "index")
        for p in sorted(folder.glob("*.zip")):
            require(p.stem == sha(p.read_bytes()))
            files = {}
            with zipfile.ZipFile(p) as z:
                for name in z.namelist():
                    require(
                        re.fullmatch(
                            r"rollout|(?:core|benchmarks|configs|backends)/[a-zA-Z0-9_./-]+\.(?:py|txt|json)",
                            name,
                        )
                        and ".." not in name
                        and name not in files
                    )
                    data = z.read(name)
                    require(
                        not re.search(
                            rb"(?<![\w])sk-[a-zA-Z0-9_-]{26,}|AKIA[0-9A-Z]{16}|-----BEGIN (RSA |OPENSSH )?PRIVATE KEY-----",
                            data,
                        )
                    )
                    h = sha(data)
                    files[name] = h
                    if h not in blobs:
                        blobs[h] = blob(data)
            git("read-tree", "--empty")
            git(
                "update-index",
                "--index-info",
                raw="".join(
                    f"100644 blob {blobs[h]}\tgeneral-rollout/{k}\n"
                    for k, h in files.items()
                ).encode(),
            )
            tree = git("write-tree")
            head = git(
                "commit-tree",
                tree,
                "-p",
                head,
                "-m",
                "Preserve verified dependency tree " + p.stem,
            )
            revs[p.stem] = head
            snapshots[p.stem] = files
    batches = {}
    for path in D.glob("*/runtime.json"):
        old = read(path)
        root = path.parent
        checksum = old["sha256"]
        require(old["snapshot"] == f"runtime/{checksum}.zip")
        digest = sha((root / "manifest.json").read_bytes())
        require(digest == old["manifest"] == read(root / "manifest.sha256"))
        versions = read(root / "manifest.json")["versions"]
        require(all(snapshots[checksum].get(k) == h for k, h in versions.items()))
        batches[root.name] = dict(
            manifest=digest,
            archive=checksum,
            commit=revs[checksum],
            files=len(versions),
        )
    for h, oid in blobs.items():
        require(
            sha(subprocess.check_output(["git", "cat-file", "blob", oid], cwd=BASE))
            == h
        )
    git("update-ref", "refs/heads/codex/task13-history", head, "0" * 40)
    freeze(D / "sources.json", dict(head=head, batches=batches, trees=revs))
    print(len(revs), len(blobs), len(batches), head)


def rebuild():
    """Reconstruct inputs apart from their frozen originals. Only matched files may be retired."""
    import tempfile
    import concurrent.futures

    sys.path.insert(0, str(D))
    from experiment import binding
    from benchmarks import adapter
    from core.prepare import prepare_one, ENVS, PRIVATE

    outputs = collections.defaultdict(list)
    index = read(D / "sources.json")["batches"]
    for name, x in index.items():
        root = D / name
        require(sha((root / "manifest.json").read_bytes()) == x["manifest"])
        m = read(root / "manifest.json")
        for c in m["cases"]:
            outputs[c["dataset"]].append(
                (name, c["case"], c["inputs"], m["config"].get("solve_timeout_sec"))
            )
    images = read(OUT / "previous-images.json")

    def verify(b):
        target = OUT / "rebuilt" / (b + ".json")
        if target.exists():
            return
        group = outputs[b]
        results = []
        mod, lock, backend = adapter(b)
        indices = read(D / "data/indices.json")
        for limit in {x[3] for x in group}:
            selected = [(n, c, m) for n, c, m, t in group if t == limit]
            wanted = {c for n, c, m in selected}
            if b in indices:
                from core.pool import ENTRY, DATA

                source = indices[b]
                idx = (DATA / "pools" / b / (source["sha256"] + ".idx")).read_bytes()
                available = {k.hex() for _, _, _, k in ENTRY.iter_unpack(idx)}
                wanted = {c for c in wanted if sha(c.encode()) in available}
            if b in ("structured", "swe_smith", "ultraterminal", "finevision"):
                wanted = set()
            with tempfile.TemporaryDirectory(dir=HOME) as tmp:
                ids = sorted(wanted)
                args = [
                    b,
                    tmp,
                    ids,
                    backend,
                    None,
                    None,
                    limit,
                    binding(b, ids, images),
                ]
                if not ids:
                    restored = {}
                elif getattr(mod, "interpreter", None):
                    proc = subprocess.run(
                        [ENVS / mod.interpreter, "-B", "-m", "core.prepare"],
                        cwd=BASE / "general-rollout",
                        input=encoded(args),
                        capture_output=True,
                    )
                    require(proc.returncode == 0)
                    restored = json.loads(proc.stdout)
                else:
                    restored = prepare_one(b, Path(tmp), *args[2:])
                require(set(restored) == wanted)
                for n, c, m in selected:
                    p = PRIVATE / "experiments" / n / b / c
                    key = sha(encoded(dict(dataset=b, case=c, index=1)))
                    original = {
                        **{"inputs/" + k: v for k, v in m["files"].items()},
                        "reference.json": m["reference"],
                    }
                    for filename, h in original.items():
                        file = p / filename
                        require(
                            file.is_file()
                            and file.resolve() == file
                            and sha(file.read_bytes()) == h
                        )
                    exact = restored.get(c) == m
                    results.append(
                        dict(
                            batch=n,
                            sample_sha256=key,
                            inputs=sha(encoded(m)),
                            exact=exact,
                            files=len(original),
                        )
                    )
        results.sort(key=lambda r: (r["batch"], r["sample_sha256"]))
        freeze(target, results)
        print(b, len(results), sum(r["exact"] for r in results), flush=True)

    def run(b):
        try:
            verify(b)
        except Exception as e:
            print(
                b,
                type(e).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(e.__traceback__)[-4:]
                ],
                flush=True,
            )

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(run, outputs))
    require(all((OUT / "rebuilt" / (b + ".json")).is_file() for b in outputs))
