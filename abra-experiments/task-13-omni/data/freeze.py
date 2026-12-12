"""Download pinned HF subsets. Public evidence contains only aggregate counts and digests."""

import argparse
import collections
import concurrent.futures as cf
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIVATE = ROOT / ".data/processed/omni"
D = PRIVATE / "data"
RAW = ROOT / ".data/raw/omni"
SOURCES = json.loads((HERE / "sources.json").read_text())


def dump(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    data = (
        json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    if p.exists() and p.parent == HERE and p.name in ("audit.json", "delivery.json"):
        previous = p.read_bytes()
        if previous == data:
            return
        snapshots = D / "receipts" / p.stem
        snapshots.mkdir(parents=True, exist_ok=True)
        archived = snapshots / (hashlib.sha256(previous).hexdigest() + ".json")
        if not archived.exists():
            archived.write_bytes(previous)
        if archived.read_bytes() != previous:
            raise ValueError("receipt archive mismatch")
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def auth():
    return {
        "Authorization": "Bearer "
        + (ROOT / ".private/hf_token.key").read_text().strip()
    }


def metadata(repo):
    p = D / "meta" / repo.replace("/", "__")
    if not p.exists() and repo.endswith("/SWE-rebench-V2.1-harbor"):
        rev = SOURCES[repo]
        r = requests.get(
            f"https://huggingface.co/api/datasets/{repo}/tree/{rev}",
            headers=auth(),
            timeout=100,
        )
        r.raise_for_status()
        row = next(x for x in r.json() if x["path"] == "manifest.parquet")
        row.update(rfilename=row["path"], blobId=row["oid"])
        row["lfs"]["sha256"] = row["lfs"]["oid"]
        dump(p, dict(sha=rev, siblings=[row]))
    if not p.exists():
        r = requests.get(
            f"https://huggingface.co/api/datasets/{repo}/revision/{SOURCES[repo]}?blobs=true",
            headers=auth(),
            timeout=100,
        )
        r.raise_for_status()
        obj = r.json()
        dump(p, {k: obj[k] for k in ("sha", "siblings")})
    obj = json.loads(p.read_text())
    if not (
        re.fullmatch("[a-f0-9]{40}", obj["sha"])
        and obj["sha"].startswith(SOURCES[repo])
    ):
        raise ValueError("revision")
    return obj


def include(repo, name):
    if name == "README.md":
        return True
    if repo.endswith("/SWE-rebench-V2.1-harbor"):
        return name == "manifest.parquet"
    if repo.startswith("TMaxxx/"):
        return name in (
            "tasks.zip",
            "AUDIT.md",
            "dataset_release.json",
            "validation.json",
        ) or (name.startswith("data/") and name.endswith(".parquet"))
    if repo == "lmms-lab/DocVQA":
        return name.startswith(
            ("DocVQA/train-", "InfographicVQA/train-")
        ) and name.endswith(".parquet")
    if repo == "facebook/textvqa":
        return name.startswith("textvqa/train/") and name.endswith(".parquet")
    if repo.startswith("harborframework/"):
        return name != ".gitattributes"
    if repo.endswith("/UltraTerminal"):
        return name in (
            "data/knowledge_work.jsonl",
            "data/hard.jsonl",
            "data/cyber.jsonl",
            "hfcr_images.json",
            "SHA256SUMS",
            "download_task.py",
        )
    if repo.endswith("/harness-adapters"):
        return name == "SHA256SUMS"
    if repo.endswith("/FineVision"):
        return name.split("/")[0] in (
            "docvqa",
            "chartqa",
            "infographic_vqa",
            "textvqa",
        ) and name.endswith(".parquet")
    if repo.endswith("/MMMU_Pro"):
        return (
            name.startswith(("vision/test-", "standard (10 options)/test-"))
            or name == "eval.yaml"
        )
    if "DeepCoder" in repo:
        return bool(
            re.fullmatch(r"(primeintellect|taco|lcbv5)/train-.*\.parquet", name)
        )
    if repo.endswith("-indexes"):
        return name.startswith("bm25/")
    if "/dr-tulu2-" in repo:
        return name == "questions.jsonl" or name.startswith(("corpus/", "index/"))
    if repo.endswith("/AA-LCR"):
        return name.endswith((".csv", ".zip"))
    if repo.endswith("/IFBench_test") and name == "eval.yaml":
        return True
    return name.endswith(".jsonl") or bool(
        re.search(r"/(train|test)-.*\.parquet$", name)
    )


def verify(p, row):
    if p.stat().st_size != row["size"]:
        raise ValueError("size")
    h = hashlib.sha256()
    git = hashlib.sha1(f"blob {row['size']}\0".encode())
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(2**20), b""):
            h.update(chunk)
            if "lfs" not in row:
                git.update(chunk)
    if "lfs" in row:
        if h.hexdigest() != row["lfs"]["sha256"]:
            raise ValueError("sha256")
    elif git.hexdigest() != row["blobId"]:
        raise ValueError("git_blob")
    return h.hexdigest()


def stream(url, headers, direct):
    # The Hub needs the configured proxy, but its signed CDN is directly reachable.
    r = requests.get(
        url, headers=headers, stream=True, timeout=(12, 90), allow_redirects=not direct
    )
    if direct and r.is_redirect:
        target = urljoin(url, r.headers["Location"])
        r.close()
        dest = urlsplit(target)
        if dest.scheme == "https" and (dest.hostname or "").endswith(".cdn.hf.co"):
            session = requests.Session()
            session.trust_env = False
            return session.get(
                target,
                headers={k: v for k, v in headers.items() if k != "Authorization"},
                stream=True,
                timeout=(12, 90),
            )
        return requests.get(url, headers=headers, stream=True, timeout=(12, 90))
    return r


def fetch(job):
    repo, sha, row = job
    name = row["rfilename"]
    path = RAW / repo / name
    if not path.resolve().is_relative_to((RAW / repo).resolve()):
        raise ValueError("path")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    url = f"https://huggingface.co/datasets/{repo}/resolve/{sha}/" + quote(name)
    status = []
    failures = 0
    for attempt in range(24):
        try:
            if not path.exists():
                offset = tmp.stat().st_size if tmp.exists() else 0
                if not tmp.exists() or offset != row["size"]:
                    headers = auth() | {"Accept-Encoding": "identity"}
                    if offset:
                        headers["Range"] = f"bytes={offset}-"
                    with stream(url, headers, failures < 2) as r:
                        r.raise_for_status()
                        if r.status_code == 206 and not r.headers.get(
                            "Content-Range", ""
                        ).startswith(f"bytes {offset}-"):
                            raise ValueError("range")
                        with tmp.open("ab" if r.status_code == 206 else "wb") as out:
                            start = time.monotonic()
                            received = 0
                            for chunk in r.iter_content(2**20):
                                out.write(chunk)
                                received += len(chunk)
                                elapsed = time.monotonic() - start
                                if (
                                    attempt < 20
                                    and elapsed > 12
                                    and received / elapsed < 1000000
                                    and row["size"] - out.tell() > 16 * 2**20
                                ):
                                    raise TimeoutError("slow transfer")
                                if elapsed > 20:
                                    start = time.monotonic()
                                    received = 0
                checksum = verify(tmp, row)
                tmp.replace(path)
            else:
                checksum = verify(path, row)
            return {"sha256": checksum, "bytes": row["size"], "retries": status}
        except Exception as e:
            code = (
                str(e.response.status_code)
                if isinstance(e, requests.HTTPError)
                else type(e).__name__
            )
            if (
                isinstance(e, ValueError)
                and tmp.exists()
                and tmp.stat().st_size >= row["size"]
            ):
                tmp.unlink()
            status.append(code)
            if not isinstance(e, TimeoutError):
                failures += 1
            if failures >= 4:
                break
            time.sleep(0.25 if isinstance(e, TimeoutError) else 2**failures)
    return {"failure": status}


def go(repos, workers, dest=HERE / "downloads.json"):
    jobs = []
    report = {}
    state = {}
    for repo in repos:
        try:
            obj = metadata(repo)
            rows = [x for x in obj["siblings"] if include(repo, x["rfilename"])]
            if not rows:
                raise ValueError("empty")
            prev = D / "manifests" / repo.replace("/", "__")
            previous = json.loads(prev.read_text()) if prev.exists() else {}
            state[repo] = {
                x["rfilename"]: previous[x["rfilename"]]
                for x in rows
                if x["rfilename"] in previous
            }
            jobs.extend((repo, obj["sha"], x) for x in rows)
            report[repo] = dict(
                revision=obj["sha"],
                expected=len(rows),
                bytes_expected=sum(x["size"] for x in rows),
            )
        except Exception as e:
            report[repo] = {"metadata_error": type(e).__name__}

    def priority(job):
        repo, _, row = job
        n = row["rfilename"]
        if (RAW / repo / n).exists():
            return 0
        if n.endswith((".jsonl", ".md", ".toml", ".csv", ".zip")) or repo.startswith(
            ("harborframework/", "SWE-bench/")
        ):
            return 1
        if repo.endswith(("IFBench_test", "MMMU_Pro", "browsecomp-plus")):
            return 1
        if repo.endswith(("-indexes", "-corpus", "-finance")):
            return 2
        if repo.startswith("allenai/dr-tulu2-"):
            return 3
        if "FineVision" in repo:
            return 4 if "train-00000" in n else 6
        return 5

    old = json.loads(dest.read_text()) if dest.exists() else {}
    dump(dest, old | report)
    with cf.ThreadPoolExecutor(workers) as ex:
        pending = {ex.submit(fetch, j): j for j in sorted(jobs, key=priority)}
        for future in cf.as_completed(pending):
            repo, _, row = pending[future]
            try:
                result = future.result()
            except Exception as e:
                result = {"failure": [type(e).__name__]}
            previous = state[repo].get(row["rfilename"], {})
            if (
                previous.get("sha256")
                and result.get("sha256") == previous["sha256"]
                and not result.get("retries")
            ):
                result = previous
            state[repo][row["rfilename"]] = result
            manifest = D / "manifests" / repo.replace("/", "__")
            dump(manifest, state[repo])
            report[repo].update(
                verified=sum("sha256" in x for x in state[repo].values()),
                failed=dict(
                    collections.Counter(
                        x["failure"][-1] for x in state[repo].values() if "failure" in x
                    )
                ),
                manifest_sha256=digest(manifest),
            )
            dump(dest, old | report)
    return all(r.get("verified") == r.get("expected", -1) for r in report.values())


if __name__ == "__main__":
    os.umask(0o077)
    D.mkdir(parents=True, exist_ok=True)
    arg = argparse.ArgumentParser()
    arg.add_argument("repos", nargs="*")
    arg.add_argument("--workers", type=int, choices=range(1, 17), default=12)
    arg.add_argument("--alignment", action="store_true")
    a = arg.parse_args()
    if a.alignment:
        SOURCES = json.loads((HERE / "alignment-sources.json").read_text())
    with (D / "freeze.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise SystemExit(
            not go(
                a.repos or SOURCES,
                a.workers,
                HERE
                / ("alignment-downloads.json" if a.alignment else "downloads.json"),
            )
        )
