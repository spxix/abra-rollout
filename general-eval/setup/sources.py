"""Populate or verify the independent publisher cache for the selected evaluations."""

import hashlib, io, json, os, subprocess, sys, tarfile, tempfile, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
PRIVATE = HERE.parent / ".private"
RAW = "https://raw.githubusercontent.com"
HF = "https://huggingface.co/datasets"


def read(path):
    return json.loads(path.read_bytes())


def fetch(url):
    headers = {}
    if url.startswith(HF + "/") and (PRIVATE / "hf_token.key").exists():
        headers["Authorization"] = (
            "Bearer " + (PRIVATE / "hf_token.key").read_text().strip()
        )

    # Never forward an Authorization header to a different redirect origin.
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            nxt = super().redirect_request(req, fp, code, msg, hdrs, newurl)
            if (
                nxt
                and urllib.parse.urlsplit(req.full_url).netloc
                != urllib.parse.urlsplit(newurl).netloc
            ):
                nxt.remove_header("Authorization")
            return nxt

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.build_opener(Redirect()).open(req, timeout=180) as f:
        return f.read()


def material(path, expected, load, git=False):
    data = path.read_bytes() if path.exists() else load()
    h = (
        hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        if git
        else hashlib.sha256(data).hexdigest()
    )
    if h != expected:
        raise ValueError("publisher digest mismatch")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        # Both controllers may populate the same digest-checked publisher cache.
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / "source"
            staged.write_bytes(data)
            try:
                os.link(staged, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise ValueError("publisher cache conflict")


def prepare(out):
    order = set(read(out / "schedule.json")["order"])
    root = PRIVATE / out.name
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError("private root")
    folder = root / "sources"
    for lock, groups in (
        ("math-sources.json", {"arxivmath", "apex"}),
        ("benchmarks/knowledge.json", {"aa", "hle_diamond"}),
    ):
        if not order & groups:
            continue
        for name, r in read(HERE / lock).items():
            path = folder / name
            if "url" in r:
                path = Path.home() / ".cache/abra-leaderboard-official/sources" / name
                url = r["url"]
            else:
                if "aa" in groups:
                    b = (
                        "aa"
                        if r["source"].startswith("ArtificialAnalysis/")
                        else "hle_diamond"
                    )
                    if b not in order:
                        continue
                github = r["source"] in ("eth-sri/matharena", "centerforaisafety/hle")
                url = "/".join(
                    [
                        RAW if github else HF,
                        r["source"],
                        *(() if github else ("resolve",)),
                        r["revision"],
                        r["path"],
                    ]
                )
            material(path, r["sha256"], lambda: fetch(url))
    if "deepswe" in order:
        src = read(HERE / "cloud/deep.json")
        files = {
            f"tasks/{cid}/{name}": h
            for cid, r in src["cases"].items()
            for name, h in r["files"].items()
        }
        missing = {}
        for name, h in files.items():
            path = folder / "deep" / name.removeprefix("tasks/")
            if path.exists():
                material(path, h, None)
            else:
                missing[name] = path
        if missing:
            data = fetch(
                "https://codeload.github.com/"
                + src["repo"]
                + "/tar.gz/"
                + src["revision"]
            )
            if hashlib.sha256(data).hexdigest() != src["archive_sha256"]:
                raise ValueError("release digest")
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                for member in archive:
                    name = member.name.partition("/")[2]
                    if name in missing and member.isfile():
                        material(
                            missing.pop(name),
                            files[name],
                            lambda: archive.extractfile(member).read(),
                        )
            if missing:
                raise ValueError("missing release files")
    for b in ("office", "automation"):
        if b not in order:
            continue
        src = read(HERE / "cloud" / (b + ".json"))
        if b == "office":
            material(
                folder / b / "table.csv",
                src["files"]["officeqa_pro.csv"],
                lambda: fetch(
                    f"{HF}/databricks/officeqa/resolve/{src['revision']}/officeqa_pro.csv"
                ),
            )
            material(
                folder / b / "reward.py",
                src["grader_sha256"],
                lambda: fetch(
                    f"{RAW}/databricks/officeqa/{src['grader_revision']}/reward.py"
                ),
            )
            python = sys.executable
        else:
            for name, h in src["git_blobs"].items():
                material(
                    folder / b / name,
                    h,
                    lambda: fetch(
                        f"{RAW}/zapier/AutomationBench/{src['revision']}/{urllib.parse.quote(name)}"
                    ),
                    True,
                )
            python = root / "automation-env/bin/python"
            if not python.exists():
                subprocess.run(
                    ["uv", "venv", "--python", "3.13", python.parents[1]],
                    check=True,
                    capture_output=True,
                )
            subprocess.run(
                [
                    "uv",
                    "pip",
                    "install",
                    "--python",
                    python,
                    "-r",
                    HERE / "cloud/automation-requirements.txt",
                ],
                check=True,
                capture_output=True,
            )
        subprocess.run(
            [python, "-B", HERE / "cloud/cases.py", root, b],
            check=True,
            capture_output=True,
            env=dict(
                os.environ,
                HF_HOME=str(root / "hf"),
                HF_HUB_OFFLINE="1",
                HF_DATASETS_OFFLINE="1",
            ),
        )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        prepare(Path(sys.argv[1]).resolve())
    except Exception as exc:
        import traceback

        sys.exit(
            f"{type(exc).__name__} at {traceback.extract_tb(exc.__traceback__)[-1].lineno}"
        )
