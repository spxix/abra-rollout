"""Pin upstream code archives and unpack only regular source files in restricted storage."""

import sys, concurrent.futures, hashlib, json, os, shutil, tarfile, tempfile, urllib.request
from check import D, ROOT, freeze, abra
from pathlib import Path

sources = {
    "texttron/BrowseComp-Plus": "046949032b03",
    "NVIDIA-NeMo/Gym": "1c3b656c4288",
    "allenai/dr-tulu2": "9ef5fd0db83c",
    "SWE-bench/SWE-smith": "9b74ac08118a",
}
alignment = {
    "SWE-rebench/SWE-rebench-V2": "c24af324a648fe21673b253f628e42b5d596040f",
    "rllm-org/rllm": "eedfda9148ec0bf75aec0760bbaee0a654e2a681",
    "google-research/pix2struct": "6fe25c1dc815",
    "facebookresearch/mmf": "2dc099af7ce2",
    "NVIDIA-NeMo/Gym": "bba99447857d3d5ffe9e1f0779badc67d6f8e4ea",
}
base = ROOT / ".private/task-13-omni/upstream"


def fetch(pair):
    repo, prefix = pair
    name = repo.split("/")[1]
    if repo == "NVIDIA-NeMo/Gym" and prefix == alignment[repo]:
        name += "-" + prefix[:12]
    rev = prefix
    if len(prefix) != 40:
        with urllib.request.urlopen(
            f"https://api.github.com/repos/{repo}/commits/{prefix}", timeout=60
        ) as f:
            rev = json.load(f)["sha"]
    if not rev.startswith(prefix):
        raise ValueError()
    archive = base / (rev + ".tar.gz")
    if not archive.exists():
        with (
            urllib.request.urlopen(
                f"https://codeload.github.com/{repo}/tar.gz/{rev}", timeout=240
            ) as f,
            tempfile.NamedTemporaryFile(dir=base, delete=False) as t,
        ):
            shutil.copyfileobj(f, t)
        os.rename(t.name, archive)
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if not (base / name).exists():
        with tempfile.TemporaryDirectory(dir=base) as tmp, tarfile.open(archive) as tar:
            for entry in tar:
                if not entry.isfile():
                    continue
                p = Path(tmp).joinpath(*Path(entry.name).parts[1:])
                if not p.resolve().is_relative_to(tmp):
                    raise ValueError()
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("xb") as f:
                    shutil.copyfileobj(tar.extractfile(entry), f)
            os.rename(tmp, base / name)
    freeze(
        D / "checks" / (name + ".json"),
        dict(repo=repo, revision=rev, archive_sha256=digest),
    )
    print(name, "ready", flush=True)


def run(pair):
    for _ in range(3):
        try:
            fetch(pair)
            return True
        except Exception as e:
            print(pair[0], type(e).__name__, getattr(e, "code", None), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    base.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        selected = alignment if "--alignment" in sys.argv else sources
        raise SystemExit(not all(pool.map(run, selected.items())))
