"""Build a read-only OCI search guest on the analysis host. Only hashes and totals leave it."""

import hashlib, json, os, sys, subprocess, shutil, tarfile, gzip, struct, fcntl, tempfile, traceback
from pathlib import Path

os.umask(0o077)
OCI = Path("layout")
BLOBS = OCI / "blobs/sha256"
CRANE = Path.home() / "bin/crane"
BASE = "sha256:c29afa28cd5da85fd3bf146c0a922bcd16d10277eaceac2cae3780939e46c06b"
KINDS = "application/vnd.docker."
CHUNKS = 98


def check(ok):
    if not ok:
        raise ValueError("invalid search image material")


def encoded(data):
    return json.dumps(data, separators=(",", ":"), sort_keys=True).encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def freeze(p, value):
    data = encoded(value)
    if p.exists():
        check(p.read_bytes() == data)
    else:
        tmp = p.with_name(p.name + ".partial")
        tmp.write_bytes(data)
        tmp.rename(p)


def load(p):
    return json.loads(p.read_bytes())


def crane(*args, sink=subprocess.PIPE):
    p = subprocess.run([CRANE, *args], stdout=sink, stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError("registry operation failed")
    return p.stdout


def blob(name):
    check(name.startswith("sha256:") and len(name) == 71 and name[7:].isalnum())
    return BLOBS / name[7:]


def base(req):
    ref = req["repo"] + "@" + BASE
    manifest = json.loads(crane("manifest", ref))
    desc = manifest["config"]
    raw = crane("blob", req["repo"] + "@" + desc["digest"])
    check("sha256:" + sha(raw) == desc["digest"])
    cfg = json.loads(raw)
    layers = manifest["layers"]
    check(
        len(layers) == 7
        and layers[5]["size"] == 4058911819
        and cfg["architecture"] == "amd64"
        and cfg["os"] == "linux"
    )
    for h in layers[:6]:
        p = blob(h["digest"])
        if not p.exists():
            t = p.with_suffix(".partial")
            with t.open("wb") as f:
                crane("blob", req["repo"] + "@" + h["digest"], sink=f)
            check(t.stat().st_size == h["size"] and digest(t) == p.name)
            t.rename(p)
        else:
            check(digest(p) == p.name)
    # The original layer also contains DR data. Only extract the runtime and the search dependencies.
    runtime = Path("runtime")
    runtime.mkdir(exist_ok=True)
    with tarfile.open(blob(layers[5]["digest"]), mode="r|gz") as src:
        for entry in src:
            rel = Path(entry.name)
            if not entry.isfile() or not rel.parts or rel.parts[0] != "app":
                continue
            if not (
                rel.as_posix() == "app/anserini.jar"
                or rel.as_posix().startswith(
                    (
                        "app/lib/pyarrow/",
                        "app/lib/jnius/",
                        "app/lib/jnius_config/",
                        "app/lib/jdk4py/",
                        "app/native/lib",
                    )
                )
            ):
                continue
            check(".." not in rel.parts and not rel.is_absolute())
            target = runtime / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as out:
                shutil.copyfileobj(src.extractfile(entry), out)
            target.chmod(0o700 if entry.mode & 0o111 else 0o600)
    check(digest(runtime / "app/anserini.jar") == digest(Path("anserini.jar")))
    check(
        (runtime / "app/lib/jdk4py/java-runtime/bin/java").is_file()
        and (runtime / "app/lib/pyarrow/__init__.py").exists()
    )
    check(
        cfg["config"]["User"] == "1001:1001" and cfg["config"]["WorkingDir"] == "/app"
    )
    config = {k: cfg["config"][k] for k in ("User", "Env", "WorkingDir", "Cmd")}
    check(
        all(
            x.split("=")[0]
            in {
                "PATH",
                "LANG",
                "GPG_KEY",
                "PYTHON_VERSION",
                "PYTHON_SHA256",
                "PYTHONPATH",
                "PYTHONDONTWRITEBYTECODE",
                "LD_LIBRARY_PATH",
                "OPENBLAS_NUM_THREADS",
                "OMP_NUM_THREADS",
                "PYTHONUNBUFFERED",
                "JAVA_HOME",
                "LC_ALL",
                "HOME",
                "PYTHONIOENCODING",
            }
            for x in config["Env"]
        )
    )
    record = dict(
        layers=layers[:5], config=config, ids=cfg["rootfs"]["diff_ids"][:5], source=BASE
    )
    freeze(Path("base.json"), record)
    return dict(runtime=True, base=BASE, sha256=digest(Path("base.json")))


def login(req):
    auth = json.load(sys.stdin)
    proc = subprocess.run(
        [
            CRANE,
            "auth",
            "login",
            req["repo"].split("/")[0],
            "-u",
            auth["user"],
            "--password-stdin",
        ],
        input=auth["token"].encode(),
        capture_output=True,
    )
    check(proc.returncode == 0)


def publish(req):
    check(req["tag"].startswith("t39-or-") and "/" not in req["tag"])
    receipt = load(Path("built.json"))
    check(req["digest"] == receipt["digest"])
    check(load(OCI / "index.json")["manifests"][0]["digest"] == req["digest"])
    name = req["repo"] + ":" + req["tag"]
    crane("push", str(OCI), name)
    check(crane("digest", name).decode().strip() == req["digest"])
    return dict(digest=req["digest"])


def main():
    BLOBS.mkdir(parents=True, exist_ok=True)
    req = json.loads(sys.argv[1])
    action = req["action"]
    with open("image.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action in ("base", "publish"):
            with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
                os.environ["DOCKER_CONFIG"] = tmp
                login(req)
                data = (base if action == "base" else publish)(req)
        elif action == "pack":
            from pack_search import pack

            data = pack()
        else:
            raise ValueError()
        print(json.dumps(data), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(
            json.dumps(
                dict(
                    error=type(e).__name__,
                    locations=[
                        (Path(x.filename).name, x.lineno)
                        for x in traceback.extract_tb(e.__traceback__)[-6:]
                    ],
                )
            )
        )
