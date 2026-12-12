"""Bind the official SWE-smith profile to the frozen source revision on disk."""

from registry import D, PRIVATE, RAW, sha, save
import concurrent.futures as cf, hashlib, json, os, shutil, sys, tarfile, tempfile, traceback, urllib.request
from pathlib import Path
from unittest.mock import patch
import pyarrow.parquet as pq

sys.path.insert(0, str(PRIVATE / "upstream/SWE-smith"))
from swesmith.profiles import registry
from swesmith.constants import TEST_OUTPUT_START, TEST_OUTPUT_END


def source(profile):
    dest = PRIVATE / "runtime/sources" / profile.repo_name
    digest = dest.with_suffix(".archive-sha256")
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://codeload.github.com/{profile.owner}/{profile.repo}/tar.gz/{profile.commit}"
        with tempfile.TemporaryDirectory(dir=dest.parent) as td:
            tar = Path(td) / "source.tar.gz"
            with (
                urllib.request.urlopen(url, timeout=120) as response,
                tar.open("wb") as f,
            ):
                shutil.copyfileobj(response, f)
            with tar.open("rb") as f:
                digest.write_text(hashlib.file_digest(f, "sha256").hexdigest())
            tree = Path(td) / "tree"
            tree.mkdir()
            with tarfile.open(tar) as archive:
                for e in archive:
                    if not e.isfile():
                        continue
                    path = tree.joinpath(*Path(e.name).parts[1:])
                    if not path.resolve().is_relative_to(tree):
                        raise ValueError("path")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as f:
                        shutil.copyfileobj(archive.extractfile(e), f)
            tree.rename(dest)
    return dest, digest.read_text()


def instance(group, ref):
    candidate = None
    if os.getenv("SMITH_CANDIDATE_POOL"):
        pool = Path(os.environ["SMITH_CANDIDATE_POOL"])
        with pool.open("rb") as f:
            for line in f:
                if ref.encode() not in line:
                    continue
                row = json.loads(line)
                if row["image_name"] == ref:
                    candidate = row["id"]
                    break
        if not candidate:
            raise ValueError("no candidate")
    for f in sorted((RAW / "SWE-bench" / group).rglob("train-*.parquet")):
        for batch in pq.ParquetFile(f).iter_batches(batch_size=32):
            for r in batch.to_pylist():
                if (
                    (not candidate or r["instance_id"] == candidate)
                    and r["image_name"] == ref
                    and r["FAIL_TO_PASS"]
                    and r["patch"].strip()
                ):
                    return r
    raise ValueError("missing")


def prepare(group, ref):
    r = instance(group, ref)
    rp = registry.get_from_inst(r)
    if rp.image_name != ref:
        raise ValueError("profile image")
    tree, digest = source(rp)
    # Only replace the network clone with its immutable checkout. Use the original path mapping and command.
    with patch.object(rp, "clone", return_value=(str(tree), False)):
        f2p, p2p = rp.get_test_files(r)
        command, _ = rp.get_test_cmd(r, f2p_only=False)
    f2p, p2p = sorted(set(f2p)), sorted(set(p2p))
    if not all(
        x and not x.startswith("/") and ".." not in Path(x).parts for x in f2p + p2p
    ):
        raise ValueError("paths")
    script = "\n".join(
        [
            "#!/bin/bash",
            "set -uxo pipefail",
            "cd /testbed",
            f": '{TEST_OUTPUT_START}'",
            command,
            f": '{TEST_OUTPUT_END}'",
            "",
        ]
    )
    key = sha(ref.encode())
    doc = dict(
        instance=r,
        remove=f2p,
        restore=sorted(set(f2p + p2p)),
        script=script,
        source=digest,
    )
    path = PRIVATE / "runtime/profiles" / (key + ".json")
    if (
        path.exists()
        and json.loads(path.read_text()) != doc
        and os.getenv("SMITH_CANDIDATE_POOL")
    ):
        old = sha(path.read_bytes())
        if path.with_suffix(".patch").exists() or any(
            old in p.read_text() for p in (D / "controls").glob("*/contract.json")
        ):
            raise ValueError("already calibrated")
        archive = path.parent / "unused" / (old + ".json")
        archive.parent.mkdir(exist_ok=True)
        if archive.exists():
            raise ValueError("already archived")
        path.rename(archive)
    if not path.exists():
        save(path, doc)
    if json.loads(path.read_text()) != doc:
        raise ValueError("changed")
    return dict(
        group=group,
        key=key,
        case_sha256=sha(r["instance_id"].encode()),
        profile_sha256=sha(path.read_bytes()),
        source_sha256=digest,
        remove=len(f2p),
        restore=len(doc["restore"]),
        target=len(r["FAIL_TO_PASS"]),
        regression=len(r["PASS_TO_PASS"]),
    )


def run(pair):
    try:
        return prepare(*pair)
    except Exception as e:
        return dict(
            group=pair[0],
            error=type(e).__name__,
            code=getattr(e, "code", None),
            lines=[
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-4:]
            ],
        )


if __name__ == "__main__":
    os.umask(0o077)
    jobs = []
    for arg in sys.argv[1:]:
        stamp, *ids = arg.split(",")
        rows = json.loads((PRIVATE / "runtime" / (stamp + ".json")).read_text())
        jobs.extend(rows[int(i)] for i in ids)
    with cf.ThreadPoolExecutor(4) as pool:
        result = list(pool.map(run, jobs))
    save(D / ("profiles-" + sha(json.dumps(result).encode())[:12] + ".json"), result)
    print([(r["group"], r.get("error", "ok"), r.get("code")) for r in result])


def coverage():
    """Record mappings and overlaps for each current representative, without source paths."""
    import subprocess

    rows = []
    for stamp in ("205822", "210240"):
        record = "20261208T" + stamp + "Z.json"
        public = json.loads((D / ("registry-" + record)).read_text())
        for i, (group, ref) in enumerate(
            json.loads((PRIVATE / "runtime" / record).read_text())
        ):
            p = PRIVATE / "runtime/profiles" / (sha(ref.encode()) + ".json")
            if not p.exists():
                continue
            doc = json.loads(p.read_text())
            output = subprocess.run(
                ["git", "apply", "--numstat", "-z"],
                cwd="/tmp",
                input=doc["instance"]["patch"].encode(),
                capture_output=True,
                check=True,
            ).stdout
            paths = {
                entry.split(b"\t", 2)[2].decode()
                for entry in output.rstrip(b"\0").split(b"\0")
            }
            rows.append(
                dict(
                    group=group,
                    record="registry-" + record,
                    index=i,
                    source_sha256=public[i]["source_sha256"],
                    case_sha256=sha(doc["instance"]["instance_id"].encode()),
                    profile_sha256=sha(p.read_bytes()),
                    remove=len(doc["remove"]),
                    restore=len(doc["restore"]),
                    fault_overlaps_hidden=len(paths.intersection(doc["remove"])),
                    fault_overlaps_restored=len(paths.intersection(doc["restore"])),
                )
            )
    path = D / ("coverage-" + sha(json.dumps(rows).encode())[:12] + ".json")
    if not path.exists():
        save(path, rows)
    print(path.name)
