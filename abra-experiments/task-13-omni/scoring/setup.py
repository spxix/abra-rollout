"""Restore exact upstream files and NLTK data into the private Python 3.12 validator environment."""

import concurrent.futures as cf, hashlib, json, os, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ENV = ROOT / ".private/general-rollout/omni"
LOCK = json.loads((ROOT / "general-rollout/benchmarks/validators.json").read_text())


def get(job):
    url, path, sha = job
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (
        path.read_bytes()
        if path.exists()
        else urllib.request.urlopen(url, timeout=120).read()
    )
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("upstream digest mismatch")
    if not path.exists():
        path.write_bytes(data)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            z.extractall(path.parent)


if __name__ == "__main__":
    os.umask(0o077)
    jobs = []
    for repo, rev in LOCK["revisions"].items():
        name = repo.split("/")[-1]
        for rel, sha in LOCK["files"][name].items():
            jobs.append(
                (
                    f"https://raw.githubusercontent.com/{repo}/{rev}/{rel}",
                    ENV / "official" / name / rel,
                    sha,
                )
            )
    for rel, sha in LOCK["nltk"].items():
        jobs.append(
            (
                "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/"
                + rel,
                ENV / "nltk" / rel,
                sha,
            )
        )
    with cf.ThreadPoolExecutor(6) as pool:
        list(pool.map(get, jobs))
