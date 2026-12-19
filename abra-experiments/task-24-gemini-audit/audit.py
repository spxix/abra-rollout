"""Rebuild 1214 measurements from verified teacher originals without copying source logs."""

import base64
import gzip
import io
import json
import shlex
import zipfile
from pathlib import Path

import export_parquet as ex
import training
from evidence import HOST_ROOT, analysis_host
from remote import BOOT, bundle

ROOT = Path(__file__).resolve().parent


def remote(rows, mode="raw"):
    assert mode in {"raw", "repair", "control", "language", "missing", "overlap"}
    buf = io.BytesIO(base64.b64decode(training.bundle(screen=True)))
    with (
        zipfile.ZipFile(buf, "a") as z,
        zipfile.ZipFile(
            io.BytesIO(
                bundle("delivery")
                if mode in ("raw", "repair")
                else bundle("traces", False)
            )
        ) as ds,
    ):
        module = {"control": "language", "missing": "raw"}.get(mode, mode)
        z.write(ROOT / (module + ".py"), module + ".py")
        for name in ds.namelist():
            z.writestr(name, ds.read(name))
    code = buf.getvalue()
    cmd = (
        "umask 077; nice -n 10 python3 -B -c "
        + shlex.quote(BOOT)
        + " "
        + shlex.quote(module)
    )
    if mode in ("language", "overlap"):
        rows = [HOST_ROOT, rows]
    elif mode in ("control", "missing"):
        rows = {mode: rows}
    data = str(len(code)).encode() + b"\n" + code + json.dumps(rows).encode()
    result = json.loads(gzip.decompress(analysis_host.ssh(cmd, data)))
    if "error" in result:
        raise RuntimeError(result)
    return result["result"]


def sources():
    _, parts = ex.inputs()
    for rows in parts.values():
        for r in rows:
            assert r["source"]["path"].startswith(HOST_ROOT + "/")
            yield {
                "source": r["source"],
                "id": r["projection_sha256"],
                "item": r["item"],
            }


CACHE = ROOT / "cache"


def collect():
    from concurrent.futures import ThreadPoolExecutor

    rows = list(sources())
    CACHE.mkdir(exist_ok=True)

    def work(pair):
        j, group = pair
        path = CACHE / f"{j:02}.json"
        if not path.exists():
            result = remote(group)
            assert [r["id"] for r in result] == [r["id"] for r in group]
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(result, separators=(",", ":")))
            tmp.replace(path)
        print("verified group", j, flush=True)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(work, enumerate(rows[j::36] for j in range(36))))


if __name__ == "__main__":
    collect()
    gaps = [r for r in sources() if r["id"].startswith("00d927c62a55")]
    (CACHE / "missing.json").write_text(json.dumps(remote(gaps, "missing")))
