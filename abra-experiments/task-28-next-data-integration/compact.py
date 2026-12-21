"""Build a CPU-only Sphinx image from the pinned FeatureBench layers on the analysis host."""

import json, os, sys, shlex, inspect, uuid
from pathlib import Path
from gateway import HERE, CHECK, TEACHER, require, abra, analysis_host, grade
from admit import DATA, read, encoded, freeze, sha, digest, write
from backends import mirror, platform
from core.dispatch import TERMINAL
from backends.fc import api
from publish import private

DEST = DATA / "compact"
INFO = HERE / "checks/images/feature.bound.json"
LOCK = HERE / "checks/images/feature.cpu.json"


def compact_remote():
    import sys, json, os, subprocess, hashlib, base64, tempfile, tarfile, concurrent.futures, shutil, gzip
    from pathlib import Path

    os.umask(0o077)
    req = json.load(sys.stdin)
    work = Path.home() / ".data/processed/task-28-next-data-integration/feature-image"
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    assert work.resolve() == work and work.stat().st_mode & 0o777 == 0o700
    root = work / "cpu"
    blobs = root / "blobs/sha256"
    blobs.mkdir(parents=True, exist_ok=True)

    def h(path):
        with path.open("rb") as f:
            return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()

    def store(obj, kind):
        raw = json.dumps(obj, separators=(",", ":")).encode()
        key = hashlib.sha256(raw).hexdigest()
        (blobs / key).write_bytes(raw)
        return dict(mediaType=kind, digest="sha256:" + key, size=len(raw))

    with tempfile.TemporaryDirectory() as td:
        auth = base64.b64encode(":".join(req["auth"]).encode()).decode()
        (Path(td) / "config.json").write_text(
            json.dumps(dict(auths={req["registry"]: dict(auth=auth)}))
        )
        env = dict(os.environ, DOCKER_CONFIG=td, TMPDIR=str(work))

        def crane(*args, stdout=subprocess.PIPE):
            return subprocess.run(
                [Path.home() / "bin/crane", *args],
                stdout=stdout,
                stderr=subprocess.PIPE,
                env=env,
                timeout=1200,
                check=True,
            ).stdout

        source = req["source"]
        m = json.loads(crane("manifest", source))
        cfg = json.loads(crane("config", source))
        assert (
            len(m["layers"]) == 19
            and cfg["config"]["WorkingDir"].rstrip("/") == "/testbed"
        )

        def layer(i):
            e = m["layers"][i]
            key = e["digest"].split(":")[1]
            path = work / key
            if not path.exists():
                with tempfile.NamedTemporaryFile(dir=work, delete=False) as f:
                    crane("blob", source.split("@")[0] + "@" + e["digest"], stdout=f)
                os.replace(f.name, path)
            assert path.stat().st_size == e["size"] and h(path) == e["digest"]
            if i not in (8, 15):
                if not (blobs / key).exists():
                    os.link(path, blobs / key)
                assert h(blobs / key) == e["digest"]
                return e, cfg["rootfs"]["diff_ids"][i], 0
            cache = work / f"cpu-{key}.json"
            if cache.is_file():
                item = json.loads(cache.read_bytes())
                if h(blobs / item[0]["digest"][7:]) == item[0]["digest"]:
                    return item

            def omit(name):
                name = name.removeprefix("./")
                return name.startswith("root/.cache/") or any(
                    p in name
                    for p in (
                        "/site-packages/nvidia/",
                        "/site-packages/torch/",
                        "/site-packages/torchvision/",
                        "/site-packages/torchaudio/",
                        "/site-packages/triton/",
                    )
                )

            total = 0
            tmp = work / f"slim-{i}.tar"
            with (
                subprocess.Popen(
                    ["gzip", "-dc", str(path)], stdout=subprocess.PIPE
                ) as pipe,
                tarfile.open(fileobj=pipe.stdout, mode="r|", bufsize=2**20) as src,
                tarfile.open(tmp, "w") as out,
            ):
                for ent in src:
                    src.members.clear()
                    if omit(ent.name):
                        total += ent.size
                        continue
                    assert not ent.islnk() or not omit(ent.linkname)
                    out.addfile(ent, src.extractfile(ent) if ent.isfile() else None)
                pipe.stdout.read()
                assert pipe.wait() == 0
            diff = h(tmp)
            z = tmp.with_suffix(".gz")
            with (
                tmp.open("rb") as f,
                z.open("wb") as output,
                gzip.GzipFile(
                    filename="", fileobj=output, mode="wb", compresslevel=2, mtime=0
                ) as g,
            ):
                shutil.copyfileobj(f, g, 1024 * 1024)
            tmp.unlink()
            digest = h(z)
            rec = (dict(e, digest=digest, size=z.stat().st_size), diff, total)
            os.replace(z, blobs / digest[7:])
            cache.write_text(json.dumps(rec))
            return rec

        # Layer 16 is the second complete repository copy under /root.
        with concurrent.futures.ThreadPoolExecutor() as ex:
            layers = list(ex.map(layer, [*range(16), 17, 18]))
        m["layers"] = [v[0] for v in layers]
        cfg["rootfs"]["diff_ids"] = [v[1] for v in layers]
        cfg.pop("history", None)
        m["config"] = store(cfg, m["config"]["mediaType"])
        desc = store(m, m["mediaType"])
        (root / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
        (root / "index.json").write_text(
            json.dumps(dict(schemaVersion=2, manifests=[desc]))
        )
        if req["publish"]:
            assert req["publish"] == desc["digest"]
            crane("push", str(root), req["dst"])
        print(
            json.dumps(
                dict(
                    digest=desc["digest"],
                    size=sum(x[0]["size"] for x in layers),
                    pruned=sum(x[2] for x in layers),
                    layers=[x[0]["digest"] for x in layers],
                    last=layers[-1][1],
                )
            )
        )


def build():
    os.umask(0o077)
    private(DEST / "before.json")
    before = read(INFO)
    im = before["image"]
    name = im["repo"].split("/")[-1]
    cfg = read(CHECK / "t28-affinity-tool/config.json")
    clear = abra.preflight(cfg)
    analysis_host.configure(cfg)
    acr = api.ACR()
    rid = acr.repository(im["repo"])
    with mirror.locked(DEST):
        inventory = mirror.snapshot([name])
        tags = inventory["repos"][name]["tags"]
        require(tags[im["tag"]] == im["digest"])
        if not (DEST / "before.json").exists():
            freeze(DEST / "before.json", inventory)

        def execute(target=False, tag=None):
            payload = dict(
                source=api.REGISTRY + "/" + im["repo"] + "@" + im["digest"],
                dst=api.REGISTRY + "/" + im["repo"] + ":" + str(tag),
                auth=acr.token(),
                registry=api.REGISTRY,
                publish=target,
            )
            cmd = (
                inspect.getsource(compact_remote)
                + """
import json,traceback
try:compact_remote()
except Exception as e:
 print(json.dumps(dict(error=type(e).__name__,lines=[f.lineno for f in traceback.extract_tb(e.__traceback__)],flags=[k for k in ('denied','timeout','unknown','invalid','not found','unauthorized','connection','failed','quota','immutable','403','space','permission','expired','eof','500','502','503') if k.encode() in (getattr(e,'stderr',b'') or b'')])))
"""
            )
            rec = json.loads(
                analysis_host.ssh(
                    "python3 -c " + shlex.quote(cmd), encoded(payload), timeout=3000
                )
            )
            if "error" in rec:
                print(rec, flush=True)
                raise RuntimeError("compact image failed")
            return rec

        if not (DEST / "plan.json").exists():
            freeze(DEST / "plan.json", execute())
        plan = read(DEST / "plan.json")
        tag = "sha-" + plan["digest"][7:31]
        print("compact", plan["size"], plan["digest"], flush=True)
        if not (DEST / "receipt.json").exists():
            active = [
                x for x in platform.get("runs")["runs"] if x["status"] not in TERMINAL
            ]
            require(
                tag not in tags
                and tag not in read(DEST / "before.json")["repos"][name]["tags"]
                and len(active) < 60
                and not grade.quota(TEACHER).paused()
            )
            freeze(
                DEST / "receipt.json",
                dict(
                    uuid=str(uuid.uuid4()),
                    time=abra.now(),
                    commit=read(CHECK / "history.json")["commit"],
                    active=len(active),
                    repo_id=rid,
                    base=im["digest"],
                    tag=tag,
                    digest=plan["digest"],
                    before=digest(DEST / "before.json"),
                    recipe=sha(inspect.getsource(compact_remote).encode()),
                    cleared={k: len(v) for k, v in clear.items()},
                ),
            )
        rec = read(DEST / "receipt.json")
        require(
            rec["recipe"] == sha(inspect.getsource(compact_remote).encode())
            and rec["repo_id"] == rid
            and rec["digest"] == plan["digest"]
        )
        if tag not in api.tags(acr, rid):
            require(execute(plan["digest"], tag) == plan)
        require(api.tags(acr, rid)[tag] == plan["digest"])
        entry = api.registry(acr, im["repo"], plan["digest"])
        require(
            entry["layers"] == plan["layers"]
            and entry["last"] == plan["last"]
            and entry["config"]["WorkingDir"].rstrip("/") == "/testbed"
        )
        if not LOCK.exists():
            freeze(
                LOCK,
                dict(
                    image=dict(repo=im["repo"], tag=tag, digest=plan["digest"]),
                    job=before["job"],
                    receipt=rec,
                    build=plan,
                    time=abra.now(),
                ),
            )
        print("readback", tag, flush=True)


if __name__ == "__main__":
    build()
