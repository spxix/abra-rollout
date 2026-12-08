"""Build a tools-only image and reuse the frozen FC ownership ledger."""

import fcntl, shutil, subprocess, tempfile, sys, uuid
from pathlib import Path
from release import H, P, D, q, live_sandboxes
import shared_image as images, templates as t
from runtime import PROTECTED
from fc_inventory import inventory

F = H / "office"
REPO = "spx-sandbox/officeqa-pro-v2"
images.PRIVATE = P
images.REPOS["office"] = REPO
CHECK = """import os,shutil,pymupdf,PIL,numpy,scipy,sympy,subprocess
assert os.getuid()!=0 and not os.listdir('/app/corpus')
assert shutil.which('jq') and shutil.which('rg') and not shutil.which('tesseract')
subprocess.run(['pdf-page','--help'],check=True)
"""
images.CHECK["office"] = CHECK


def dependencies():
    """Restore missing build inputs from the pinned package hashes."""
    import lzma
    import requests

    for kind in ("deb", "wheels"):
        folder = P / kind
        folder.mkdir(exist_ok=True)
        hashes = {
            name: h
            for h, name in (
                line.split()
                for line in (H / "image" / (kind + ".sha256")).read_text().splitlines()
            )
        }
        missing = {name for name in hashes if not (folder / name).exists()}
        if missing and kind == "wheels":
            packages = [n.split("-")[0] + "==" + n.split("-")[1] for n in missing]
            subprocess.run(
                [
                    "/root/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/bin/python3.13",
                    "-m",
                    "pip",
                    "download",
                    "--no-deps",
                    "--only-binary=:all:",
                    "--dest",
                    folder,
                    *packages,
                ],
                capture_output=True,
                check=True,
            )
        if missing and kind == "deb":
            url = "https://deb.debian.org/debian/"
            data = requests.get(
                url + "dists/trixie/main/binary-amd64/Packages.xz", timeout=120
            ).content
            for entry in lzma.decompress(data).decode().split("\n\n"):
                for line in entry.splitlines():
                    if not line.startswith("Filename: "):
                        continue
                    rel = line.split()[1]
                    name = Path(rel).name
                    if name in missing:
                        data = requests.get(url + rel, timeout=120).content
                        assert q.sha(data) == hashes[name]
                        (folder / name).write_bytes(data)
        for name, h in hashes.items():
            assert q.sha((folder / name).read_bytes()) == h
        suffix = ".deb" if kind == "deb" else ".whl"
        assert {x.name for x in folder.glob("*" + suffix)} == set(hashes)


def build():
    path = F / "publication/receipt.json"
    if not path.exists():
        uid = uuid.uuid4().hex
        q.save(
            path,
            dict(
                id=uid,
                prepared_at=q.now(),
                repo=REPO,
                tag="original",
                local="calibration-" + uid + ":build",
                before=images.docker(
                    "image",
                    "ls",
                    "--no-trunc",
                    "--format",
                    "{{.Repository}}:{{.Tag}} {{.ID}}",
                ).splitlines(),
            ),
            True,
        )
    local = q.read(path)["local"]
    proof = path.with_name("checked.json")
    if proof.exists():
        return
    dependencies()
    with tempfile.TemporaryDirectory(dir=P) as tmp:
        for name in ("Dockerfile", "pdf-page", "wheels.sha256", "deb.sha256"):
            shutil.copyfile(H / "image" / name, tmp + "/" + name)
        (Path(tmp) / "deb").mkdir()
        for f in (P / "deb").glob("*.deb"):
            shutil.copyfile(f, Path(tmp) / "deb" / f.name)
        shutil.copytree(P / "wheels", tmp + "/wheels")
        with (P / "build.log").open("wb") as log:
            subprocess.run(
                [
                    "docker",
                    "build",
                    "--network",
                    "none",
                    "--platform",
                    "linux/amd64",
                    "--force-rm",
                    "-t",
                    local,
                    tmp,
                ],
                stdout=log,
                stderr=log,
                check=True,
            )
    identity = images.docker("image", "inspect", "--format", "{{.Id}}", local)
    images.docker("run", "--rm", "--network", "none", local, "python", "-c", CHECK)
    q.save(
        proof,
        dict(
            image_id=identity,
            checked_at=q.now(),
            sources={
                p.name: q.sha(p.read_bytes())
                for p in (H / "image").iterdir()
                if p.is_file()
            },
        ),
        True,
    )


class Peers:
    ids = {"office": ["office-" + str(i) for i in range(1, 91)]}

    @staticmethod
    def scope(folder):
        return REPO, {"original": q.read(folder / "image.json")["digest"]}, ["original"]

    @staticmethod
    def protected(folder):
        return set(PROTECTED)

    @staticmethod
    def references(folder, runs, boxes):
        return runs, boxes


def publish():
    import storage

    assert (D / "verified.json").exists() and q.read(storage.LEDGER)[
        "sha256_readback"
    ] == 1435
    assert (
        not q.active_runs() and not live_sandboxes() and set(inventory()) == PROTECTED
    )
    path = F / "publication/registry-before.json"
    if not path.exists():
        repo = t.ACR().call(
            "get_repository",
            repo_namespace_name="spx-sandbox",
            repo_name="officeqa-pro-v2",
        )
        assert repo.code == "REPO_NOT_EXIST"
        q.save(path, dict(observed_at=q.now(), code=repo.code), True)
    images.publish(F)
    if (
        not (F / "templates.json").exists()
        or q.read(F / "templates.json")["status"] == "preparing"
    ):
        t.build(F, Peers)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    try:
        with (P / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            {"build": build, "publish": publish}[sys.argv[1]]()
    except Exception as e:
        import traceback

        print(
            type(e).__name__,
            [(t.name, t.lineno) for t in traceback.extract_tb(e.__traceback__)],
        )
        sys.exit(1)
