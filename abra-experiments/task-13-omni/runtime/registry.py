"""Probe source image manifests without a daemon or local layer cache."""

from pathlib import Path
import concurrent.futures as cf, datetime, hashlib, inspect, json, os, re, shlex, sys, tomllib

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
sys.path.insert(0, str(ROOT / "general-rollout"))
from backends.analysis_host import ssh

PRIVATE = ROOT / ".private/task-13-omni"
RAW = PRIVATE / "data/raw"


def sha(x):
    return hashlib.sha256(x).hexdigest()


def save(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x") as f:
        json.dump(x, f, indent=2, sort_keys=True)


def probe(ref, remote):
    import subprocess, os, json, hashlib

    # skopeo rejects tag@digest. Resolve the same immutable digest directly.
    if "@" in ref:
        repo, digest = ref.split("@", 1)
        if ":" in repo.rsplit("/", 1)[-1]:
            repo = repo.rsplit(":", 1)[0]
        ref = repo + "@" + digest

    def run(kind):
        if remote:
            cmd = [
                os.path.expanduser("~/bin/crane"),
                kind,
                "--platform",
                "linux/amd64",
                ref,
            ]
        else:
            cmd = [
                "skopeo",
                "inspect",
                "--override-os",
                "linux",
                "--override-arch",
                "amd64",
                "--raw" if kind == "manifest" else "--config",
                "docker://" + ref,
            ]
        proc = subprocess.run(cmd, capture_output=True, timeout=75)
        if proc.returncode:
            raw = proc.stderr.lower()
            flags = [
                x
                for x in (
                    "timeout",
                    "timed out",
                    "connection",
                    "denied",
                    "unauthorized",
                    "forbidden",
                    "unknown",
                    "tls",
                    "not found",
                    "no such host",
                    "401",
                    "403",
                    "404",
                    "429",
                    "502",
                    "unsupported",
                    "invalid",
                    "deadline",
                    "eof",
                    "authentication",
                    "rate limit",
                )
                if x.encode() in raw
            ]
            return None, dict(
                exit=proc.returncode,
                flags=flags,
                error_sha256=hashlib.sha256(raw).hexdigest(),
            )
        return json.loads(proc.stdout), dict(
            sha256=hashlib.sha256(proc.stdout).hexdigest()
        )

    result = {}
    try:
        manifest, result["manifest"] = run("manifest")
        if manifest and "manifests" in manifest:
            result["index"] = result.pop("manifest")
            (choice,) = [
                x
                for x in manifest["manifests"]
                if (
                    x.get("platform", {}).get("os"),
                    x.get("platform", {}).get("architecture"),
                )
                == ("linux", "amd64")
            ]
            ref = ref.split("@")[0].rsplit(":", 1)[0] + "@" + choice["digest"]
            manifest, result["manifest"] = run("manifest")
            if (
                manifest
                and "sha256:" + result["manifest"]["sha256"] != choice["digest"]
            ):
                raise ValueError()
        if manifest:
            result["compressed_bytes"] = (
                sum(x["size"] for x in manifest.get("layers", [])) or None
            )
            cfg, result["config"] = run("config")
            if cfg:
                user = cfg["config"].get("User", "") or "root"
                result.update(
                    platform=cfg["os"] + "/" + cfg["architecture"],
                    user=user,
                    cwd=cfg["config"].get("WorkingDir", "") or "/",
                    volumes=len(cfg["config"].get("Volumes") or {}),
                    entrypoint=bool(cfg["config"].get("Entrypoint")),
                    entrypoint_sha256=hashlib.sha256(
                        json.dumps(cfg["config"].get("Entrypoint")).encode()
                    ).hexdigest(),
                )
    except Exception as e:
        result["failure"] = type(e).__name__
    return result


def refs():
    for f in sorted((RAW / "harborframework/terminal-bench-2.1").rglob("task.toml"))[
        :3
    ]:
        env = tomllib.loads(f.read_text())["environment"]
        yield "terminal", env["docker_image"]
    f = RAW / "harness-hub/UltraTerminal/data/hard.jsonl"
    if f.exists():
        count = 0
        for l in f.open():
            x = json.loads(l)
            if (
                x.get("training_admissible") is True
                and x.get("usage") != "held_out_eval"
            ):
                yield "ultra-hard", x["docker_image"]
                count += 1
                if count == 3:
                    break
    for folder in sorted((RAW / "SWE-bench").glob("SWE-smith-*")):
        import pyarrow.parquet as pq

        seen = set()
        for f in sorted(folder.rglob("train-*.parquet")):
            for batch in pq.ParquetFile(f).iter_batches(
                columns=["image_name"], batch_size=512
            ):
                for r in batch.to_pylist():
                    ref = r["image_name"]
                    if ref not in seen and len(seen) < 3:
                        seen.add(ref)
                        yield folder.name, ref
                if len(seen) >= 3:
                    break
            if len(seen) >= 3:
                break


def one(pair):
    group, ref = pair
    if not re.fullmatch(r"[a-zA-Z0-9._:@/-]+", ref):
        raise ValueError("image")
    if "." not in ref.split("/")[0]:
        ref = "docker.io/" + ref
    result = dict(
        group=group, registry=ref.split("/")[0], source_sha256=sha(ref.encode())
    )
    try:
        if "--dev-only" in sys.argv:
            raise NotImplementedError("local registry probe")
        code = (
            inspect.getsource(probe)
            + "\nimport sys,json;print(json.dumps(probe(sys.stdin.read(),True)))"
        )
        result["analysis"] = json.loads(
            ssh("python3 -c " + shlex.quote(code), ref.encode(), timeout=170)
        )
    except Exception as e:
        result["analysis"] = dict(failure=type(e).__name__)
    result["dev"] = probe(ref, False)
    print(
        group,
        result["analysis"].get("manifest", {}).get("flags"),
        result["dev"].get("manifest", {}).get("flags"),
        flush=True,
    )
    return result


if __name__ == "__main__":
    os.umask(0o077)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if "--alignment" in sys.argv:
        jobs = []
        for name in ("swe_rebench", "tmax"):
            (path,) = (PRIVATE / "pools/alignment").glob(name + "-pilot-*.jsonl")
            raw = path.read_bytes()
            assert sha(raw) in path.name
            jobs.extend((name, json.loads(line)["image"]) for line in raw.splitlines())
    else:
        jobs = [p for p in refs() if not sys.argv[1:] or p[0] in sys.argv[1:]]
    save(PRIVATE / "runtime" / (stamp + ".json"), jobs)
    with cf.ThreadPoolExecutor(6) as pool:
        save(D / ("registry-" + stamp + ".json"), list(pool.map(one, jobs)))
