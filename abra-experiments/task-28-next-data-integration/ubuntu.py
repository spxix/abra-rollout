"""One bounded package-only OCI build. No task fixtures or credentials in the context."""

import os, subprocess, sys, json, shutil
from pathlib import Path
from gateway import (
    HERE,
    ROOT,
    PRIVATE,
    freeze,
    sha,
    read,
    require,
    abra,
    ledger,
    grade,
    TEACHER,
    CHECK,
    encoded,
)
from publish import private
from backends import platform
from core.dispatch import TERMINAL
from sources import secure
from admit import digest

FOLDER = PRIVATE.parent / "ubuntu"
CTX = FOLDER / "context"
TAG = "t28-shared:ubuntu-noble"


def run(cmd, key, timeout=1800):
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    out = p.stdout + p.stderr
    if p.returncode:
        import re

        print(
            key,
            p.returncode,
            [
                x
                for x in (
                    "No matching distribution",
                    "E: ",
                    "failed",
                    "Could not",
                    "not found",
                    "denied",
                    "timeout",
                    "unsupported",
                    "unknown",
                    "certificate",
                    "invalid",
                    "no such",
                    "Conflict",
                    "permission",
                    "memory",
                    "pull access",
                    "cannot",
                    "proxy",
                )
                if x.encode() in out
            ],
            re.findall(
                rb"(?:Unable to locate package |No matching distribution found for |No module named .)([0-9a-zA-Z_.=-]+)",
                out,
            )[:4],
            flush=True,
        )
        raise ValueError(key)
    return p.stdout


def base():
    secure()
    private(FOLDER / "before.json")
    img = read(HERE / "checks/images/ubuntu.json")
    h = img["manifest"]["sha256"]
    tag = "t28-ubuntu:" + h[:12]
    src = "ubuntu@sha256:" + h
    check = ["docker", "image", "inspect", tag, "--format", "{{.Id}}"]
    record = FOLDER / "before.json"
    if not record.exists():
        require(subprocess.run(check, capture_output=True).returncode != 0)
        clear = abra.preflight(read(CHECK / "t28-affinity-tool/config.json"))
        active = [
            r for r in platform.get("runs")["runs"] if r["status"] not in TERMINAL
        ]
        require(len(active) < 60)
        freeze(
            record,
            dict(
                at=abra.now(),
                sha256=digest(HERE / "checks/images/ubuntu.json"),
                active=len(active),
                cleared={k: len(v) for k, v in clear.items()},
                source=src,
                tag=tag,
            ),
        )
    require(read(record)["source"] == src and read(record)["tag"] == tag)
    if subprocess.run(check, capture_output=True).returncode:
        run(
            [
                "skopeo",
                "copy",
                "docker://docker.io/library/" + src,
                "docker-daemon:" + tag,
            ],
            "base",
        )
    # skopeo converts OCI config to Docker's daemon format on import.
    if (HERE / "checks/images/ubuntu.build.json").exists():
        local = read(HERE / "checks/images/ubuntu.build.json")["receipt"]["config"][
            "base"
        ]
        require(run(check, "base").decode().strip() == local)


def prepare():
    secure()
    private(FOLDER / "before.json")
    base()
    before = read(FOLDER / "before.json")
    if (HERE / "checks/images/ubuntu.build.json").exists():
        info = read(HERE / "checks/images/ubuntu.build.json")
        require(
            info["receipt"]["config"]["recipe"] == digest(HERE / "Ubuntu.Dockerfile")
        )
        require(
            run(["docker", "image", "inspect", TAG, "--format", "{{.Id}}"], "identity")
            .decode()
            .strip()
            == info["image"]
        )
        return
    require(
        before["source"].endswith(
            read(HERE / "checks/images/ubuntu.json")["manifest"]["sha256"]
        )
    )
    wheels = CTX / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    req = "pytest==8.4.1 pytest-json-ctrf==0.3.5 pytest-asyncio openpyxl==3.1.5 numpy==2.2.6 pandas==2.3.3 scipy==1.15.3 PyYAML psutil toml packaging tqdm pillow requests lxml matplotlib scikit-learn networkx tabulate beautifulsoup4 python-dotenv jsonschema sympy"
    run(
        [
            sys.executable,
            "-m",
            "pip",
            "download",
            "--only-binary=:all:",
            "-d",
            str(wheels),
            *req.split(),
        ],
        "wheels",
    )
    print("wheels", len(list(wheels.glob("*.whl"))), flush=True)
    shutil.copyfile(HERE / "Ubuntu.Dockerfile", CTX / "Dockerfile")
    local = (
        run(
            ["docker", "image", "inspect", before["tag"], "--format", "{{.Id}}"], "base"
        )
        .decode()
        .strip()
    )
    require(local.startswith("sha256:"))
    require(not grade.quota(TEACHER).paused())
    clear = abra.preflight(read(CHECK / "t28-affinity-tool/config.json"))
    active = [r for r in platform.get("runs")["runs"] if r["status"] not in TERMINAL]
    require(len(active) < 60)
    config = dict(
        base=local,
        manifest=before["source"],
        recipe=digest(CTX / "Dockerfile"),
        wheels={p.name: digest(p) for p in sorted(wheels.iterdir())},
        tag=TAG,
    )
    key = sha(encoded(config))
    receipt = FOLDER / (key + ".json")
    if not receipt.exists():
        require(
            subprocess.run(
                ["docker", "image", "inspect", TAG], capture_output=True
            ).returncode
            != 0
        )
        freeze(
            receipt,
            dict(
                config=config,
                active=len(active),
                clear={k: len(v) for k, v in clear.items()},
                at=abra.now(),
            ),
        )
    run(
        [
            "docker",
            "build",
            "--network=host",
            "--memory=1536m",
            "--cpu-quota=100000",
            "--force-rm",
            "--pull=false",
            "-t",
            TAG,
            str(CTX),
        ],
        "build",
    )
    frozen = (
        run(["docker", "image", "inspect", TAG, "--format", "{{.Id}}"], "identity")
        .decode()
        .strip()
    )
    require(frozen.startswith("sha256:"))
    freeze(
        HERE / "checks/images/ubuntu.build.json",
        dict(receipt=read(receipt), image=frozen),
    )
    print("built", frozen, flush=True)


def publish():
    from backends import mirror, analysis_host
    from backends.fc import api
    import uuid

    secure()
    info = read(HERE / "checks/images/ubuntu.build.json")
    require(
        run(["docker", "image", "inspect", TAG, "--format", "{{.Id}}"], "identity")
        .decode()
        .strip()
        == info["image"]
    )
    layout = FOLDER / "layout"
    private(layout / "index.json")
    with ledger.locked(FOLDER):
        if not (layout / "index.json").exists():
            run(
                [
                    "skopeo",
                    "copy",
                    "docker-daemon:" + TAG,
                    "oci:" + str(layout) + ":t28",
                ],
                "oci",
            )
        # OCI tools can force mode 0644 even under a restrictive umask.
        for item in layout.rglob("*"):
            require(not item.is_symlink() and item.resolve() == item)
            if item.is_file():
                item.chmod(0o600)
        (desc,) = read(layout / "index.json")["manifests"]
        h = desc["digest"]

        def check_blob(entry):
            p = layout / "blobs/sha256" / entry["digest"].split(":")[1]
            require(
                entry["size"] == p.stat().st_size
                and "sha256:" + digest(p) == entry["digest"]
            )
            return p

        manifest = read(check_blob(desc))
        check_blob(manifest["config"])
        for layer in manifest["layers"]:
            check_blob(layer)
        repo = "t28-shared"
        remote = "spx-sandbox/" + repo
        tag = "sha-" + h[7:31]
        args = dict(repo_namespace_name="spx-sandbox", repo_name=repo)
        acr = api.ACR()
        c = read(CHECK / "t28-affinity-tool/config.json")
        clear = abra.preflight(c)
        analysis_host.configure(c)
        current = [
            r for r in platform.get("runs")["runs"] if r["status"] not in TERMINAL
        ]
        require(len(current) < 60 and not grade.quota(TEACHER).paused())
        before = acr.call("get_repository", **args)
        loc = FOLDER / "registry"
        receipt = loc / "receipt.json"
        if not receipt.exists():
            require(before.code == "REPO_NOT_EXIST")
            snap = mirror.snapshot([])
            freeze(loc / "before.json", snap)
            freeze(
                receipt,
                dict(
                    uuid=str(uuid.uuid4()),
                    at=abra.now(),
                    tag=tag,
                    repo=remote,
                    image=h,
                    source=info["image"],
                    before=digest(loc / "before.json"),
                    repo_status=before.code,
                    active=len(current),
                    commit=read(CHECK / "history.json")["commit"],
                    clear={k: len(v) for k, v in clear.items()},
                ),
            )
            status = acr.call(
                "create_repository",
                **args,
                repo_type="PRIVATE",
                summary="Task 28 shared offline software",
                tag_immutability=True,
            )
            require(status.code == "success")
            freeze(
                loc / "created.json",
                dict(
                    uuid=read(receipt)["uuid"],
                    rid=acr.repository(remote),
                    at=abra.now(),
                ),
            )
        rec = read(receipt)
        rid = acr.repository(remote)
        require(
            rec["image"] == h
            and rec["tag"] == tag
            and read(loc / "created.json")["rid"] == rid
        )
        tags = api.tags(acr, rid)
        if tag not in tags:
            require(not (loc / "publishing.json").exists() and not tags)
            freeze(
                loc / "publishing.json", dict(at=abra.now(), uuid=rec["uuid"], rid=rid)
            )
            print("upload", h, flush=True)
            analysis_host.ssh("true")
            result = mirror.transfer(
                layout, api.REGISTRY + "/" + remote + ":" + tag, acr.token()
            )
            require(result.get("digest") == h)
            freeze(loc / "published.json", dict(result, at=abra.now()))
        require(api.tags(acr, rid).get(tag) == h)
        freeze(
            HERE / "checks/images/ubuntu.bound.json",
            dict(
                image=dict(repo=remote, tag=tag, digest=h),
                receipt=rec,
                ownership={
                    p.stem: read(p)
                    for p in loc.glob("*.json")
                    if p.stem not in ("before", "receipt")
                },
            ),
        )
        print("bound", h)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["publish"]:
        publish()
    else:
        require(not sys.argv[1:])
        with ledger.locked(FOLDER):
            prepare()
