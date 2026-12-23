"""Read each new sealed export using the pinned 1214 encoder, matching the original loss ledger."""

from json_scores import *
import flash_measure as fm, flash_parquet as fp
import gzip, io, zipfile, shlex, functools
from itertools import batched

S = v.SUP
F = "full_tokens"
ALL = (*NAMES, "geometry")


@functools.cache
def measured():
    origin = v.PRIVATE / "flash-stages/measured.json"
    rows = read(origin)["rows"]
    return {x["sample"]: x for x in rows if x["stage"] == "loss"}


@functools.cache
def pack():
    boot, code, pins = fm.pack(v)
    require(pins == read(v.CHECKS / "flash-1214.json")["pins"])
    buf = io.BytesIO(code)
    with zipfile.ZipFile(buf, "a") as z:
        z.write(fp.__file__, "flash_parquet.py")
    cmd = (
        "umask 077; export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 RAYON_NUM_THREADS=1; nice -n 10 python3 -B -c "
        + shlex.quote(boot)
        + " flash_parquet"
    )
    return cmd, buf.getvalue(), sha(encoded(pins) + Path(fp.__file__).read_bytes())


def data(k, n):
    folder = BASE / "screen" / k / post.VERSION / str(n)
    info = read(folder / "export.json")
    rep = read(folder / "report.json")
    require(info["review"] == sha(encoded(rep)) and info["rows"] == rep["kept"])
    decisions = read(folder / "decisions.json")
    require(sha(encoded(decisions)) == rep["decisions_sha256"])
    rows = v.effective.training(folder, info)
    require(
        [r["sample_sha256"] for r in rows]
        == [x["sample_sha256"] for x in decisions if x["action"] == "KEEP"]
    )
    return rows


def inspect(k, n):
    filename = f"{k}-{n}.parquet"
    path = BASE / "delta" / filename
    rows = data(k, n)
    if not rows:
        return
    ref = read(BASE / "delta-proofs" / (filename + ".json"))
    require(
        ref["key"] == sha(v.d.compact([v.d.version(), rows]).encode())
        and ref["sha256"] == v.d.verify.file_hash(path)
    )
    cmd, code, signature = pack()
    key = sha(encoded([ref["key"], ref["sha256"], signature]))
    target = BASE / "measured" / (filename + ".json")
    if not target.exists():
        values = []
        stream = v.records(path)
        for r, entry in zip(rows, ref["rows"], strict=True):
            pair = None
            for meta, _ in entry[1]:
                z = next(stream)
                require(
                    meta["id"] == z["id"]
                    and meta["original_id"] == r["projection_sha256"]
                    and z["dataset"] == v.d.names[k]
                )
                if not r["source"]["compactions"]:
                    pair = [json.loads(z["messages"]), json.loads(z["tools"])]
                    require(
                        v.d.old.fingerprint(pair) == meta["id"] == meta["original_id"]
                    )
            values.append(
                [
                    {
                        key: r[key]
                        for key in (
                            "source",
                            "projection_sha256",
                            "termination",
                            "sample_sha256",
                            "k3",
                        )
                    },
                    pair,
                ]
            )
        require(next(stream, None) is None)
        payload = (
            str(len(code)).encode()
            + b"\n"
            + code
            + gzip.compress(v.d.compact(values).encode(), compresslevel=1)
        )
        reply = json.loads(gzip.decompress(analysis_host.ssh(cmd, payload)))
        require("result" in reply and "error" not in reply)
        freeze(target, dict(key=key, rows=reply["result"]))
    cache = read(target)
    require(cache["key"] == key)
    for r, m in zip(rows, cache["rows"], strict=True):
        orig = measured()[r["sample_sha256"]]
        require(
            orig["batch"] == n
            and r["case_sha256"] == orig["case"]
            and r["projection_sha256"] == m["original_id"]
        )
        require(
            sum(x[S] for x in m["parts"]) == orig[S] and m["original_tokens"] == orig[F]
        )
    print("1214", k, n, len(rows), flush=True)


def wait_for_exports():
    pack()
    measured()
    missing = {(k, n) for k in ALL for n in range(1, 11)}
    start = time.time()
    with ThreadPoolExecutor(5) as pool:
        jobs = []
        while missing:
            for k, n in sorted(missing):
                p = BASE / "screen" / k / post.VERSION / str(n) / "export.json"
                if p.is_file() and (
                    not read(p)["rows"]
                    or (BASE / "delta-proofs" / f"{k}-{n}.parquet.json").exists()
                ):
                    jobs.append(pool.submit(inspect, k, n))
                    missing.remove((k, n))
            for future in jobs:
                if future.done():
                    future.result()
            if time.time() - start > 1500:
                raise TimeoutError()
            if missing:
                time.sleep(2)
        for future in jobs:
            future.result()
    print("delta measured", flush=True)


if __name__ == "__main__":
    try:
        setup()
        wait_for_exports()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
