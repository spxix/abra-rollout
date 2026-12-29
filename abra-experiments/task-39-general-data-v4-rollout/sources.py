"""Retrieve locked publisher metadata and verify restricted downloads by size and digest."""

from pathlib import Path
import concurrent.futures as cf
import sys, os, re, json, time, requests, hashlib, stat, subprocess
from urllib.parse import urlsplit

os.umask(0o077)
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW, OUT, POOL = [ROOT / ".data" / d / HERE.name for d in ("raw", "processed", "pools")]


def secure(p):
    if (
        p.is_symlink()
        or stat.S_IMODE(p.stat().st_mode) != (0o700 if p.is_dir() else 0o600)
        or p.stat().st_uid != os.getuid()
    ):
        raise ValueError("permissions")


for d in (RAW, OUT, POOL):
    for p in (d, d.parent, d.parent.parent):
        secure(p)
    subprocess.run(["git", "check-ignore", "-q", str(d / "test")], cwd=ROOT, check=True)


def save(path, data):
    b = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False).encode() + b"\n"
    if path.exists():
        secure(path)
        if b != path.read_bytes():
            raise ValueError("drift")
    else:
        tmp = path.with_suffix(".part")
        tmp.write_bytes(b)
        tmp.rename(path)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pins():
    s = (ROOT / "abra-tasks" / HERE.name / "plan.md").read_text()
    s = s.split("## 执行进展")[0]
    matches = re.findall(
        r"huggingface.co/datasets/([\w.-]+/[\w.-]+)/(?:blob|tree)/([0-9a-f]{40})", s
    )
    return dict(
        zip(
            "enti multi finance agent toolace omr r1 science knowledge longmit longcite syn spiqa molmo".split(),
            matches,
            strict=True,
        )
    )


def get(url, **kw):
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=(10, 60), **kw)
            if r.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
                return r
            r.close()
        except requests.RequestException:
            if attempt == 2:
                raise
        time.sleep(2 + attempt)


def inspect(name):
    repo, rev = pins()[name]
    path = RAW / name
    path.mkdir(exist_ok=True)
    secure(path)
    meta = path / "tree.json"
    if not meta.exists():
        r = get(f"https://huggingface.co/api/datasets/{repo}/revision/{rev}?blobs=true")
        if r.status_code != 200:
            return (name, r.status_code)
        x = r.json()
        if x["sha"] != rev:
            raise ValueError("revision")
        save(
            meta,
            dict(
                repo=repo,
                revision=rev,
                license=(x.get("cardData") or {}).get("license"),
                files=x["siblings"],
            ),
        )
    m = read(meta)
    files = m["files"]
    return (
        name,
        m["license"],
        len(files),
        sum(f.get("size", 0) for f in files),
        [f["rfilename"] for f in files[:9]],
    )


def download(pair):
    name, i = pair
    m = read(RAW / name / "tree.json")
    f = m["files"][i]
    rel = f["rfilename"]
    if ".." in rel or rel.startswith("/"):
        raise ValueError("path")
    path = RAW / name / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    secure(path.parent)
    if not path.exists():
        url = (
            f"https://huggingface.co/datasets/{m['repo']}/resolve/{m['revision']}/{rel}"
        )
        tmp = path.with_suffix(path.suffix + ".part")
        with get(url, stream=True) as r:
            if r.status_code != 200:
                return name, i, r.status_code, urlsplit(r.url).hostname
            with tmp.open("wb") as stream:
                for b in r.iter_content(1024**2):
                    stream.write(b)
        if tmp.stat().st_size != f["size"]:
            return name, i, "size", tmp.stat().st_size
        if f.get("lfs"):
            if sha(tmp) != f["lfs"]["sha256"]:
                raise ValueError("sha256")
        elif (
            hashlib.sha1(f"blob {f['size']}\0".encode() + tmp.read_bytes()).hexdigest()
            != f["blobId"]
        ):
            raise ValueError("git")
        tmp.rename(path)
    secure(path)
    return name, i, path.stat().st_size, sha(path)


def musique():
    path = RAW / "musique"
    path.mkdir(exist_ok=True)
    for rel in ["metrics.py", "evaluate.py", "download_data.sh", "README.md"]:
        r = get(
            "https://raw.githubusercontent.com/StonyBrookNLP/musique/922ac98f19a201998dbdae6d7f2887a5258dbdeb/"
            + rel
        )
        if r.ok:
            (path / rel).write_bytes(r.content)
    with get(
        "https://drive.usercontent.google.com/download?id=1tGdADlNjWFaHLeZZGShh2IRcpO6Lv24h&export=download&confirm=t",
        stream=True,
    ) as r:
        if r.ok and "html" not in r.headers.get("Content-Type", ""):
            with (path / "musique_v1.0.zip").open("wb") as stream:
                for b in r.iter_content(1024**2):
                    stream.write(b)
        return "musique", r.status_code, r.headers.get("Content-Type")


def task(x):
    try:
        if x == "musique":
            return musique()
        if ":" in x:
            name, i = x.split(":")
            return download((name, int(i)))
        return inspect(x)
    except Exception as e:
        return x, type(e).__name__


if __name__ == "__main__":
    with cf.ThreadPoolExecutor(5) as pool:
        for item in cf.as_completed(
            pool.submit(task, x) for x in (sys.argv[1:] or [*pins(), "musique"])
        ):
            print(item.result(), flush=True)
