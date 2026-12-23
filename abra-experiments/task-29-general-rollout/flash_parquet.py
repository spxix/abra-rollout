"""Measure published segments directly. Only event-dependent flags need the remote journal."""

import gzip
import io
import json
import shlex
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import flash_measure as flash


def run(payload):
    import behavior
    import reader
    from functools import lru_cache

    get = reader.source_rows

    @lru_cache(1)
    def once(key):
        return get(json.loads(key))

    reader.source_rows = lambda source: once(json.dumps(source))
    result = []
    for ref, pair in json.loads(gzip.decompress(payload)):
        if pair is None:
            result.append(flash.measure(ref))
            continue
        ms, tools = pair
        h = ref["projection_sha256"]
        reader.check(reader.fingerprint(pair) == h and not ref["source"]["compactions"])
        calls = [q["function"] for m in ms for q in m.get("tool_calls", [])]
        if any(
            set(behavior.callspec(f["name"], f["arguments"])) & {"edit", "rewrite"}
            for f in calls
        ):
            result.append(flash.measure(ref))
            continue
        x, _, _ = flash.encode(ms, tools, 0)
        x.update(
            segment=0,
            retained_from=0,
            target_start=0,
            target_end=x["turns"],
            original_at=x["at"],
        )
        flags = {}
        if calls:
            flags["tool_use"] = len(calls)
        last = ms[-1]
        if (
            last["content"].strip()
            and not last.get("tool_calls")
            and ref["termination"] in ("stop", "end_turn")
        ):
            if x["last"] >= 8192:
                flags["long_final"] = x["last"]
            if x["last"] > 65536:
                flags["deep_final"] = x["last"]
        result.append(
            dict(
                original_id=h, original_tokens=x["full_tokens"], parts=[x], flags=flags
            )
        )
    return result


def collect(v):
    from itertools import batched

    boot, code, pins = flash.pack(v)
    buf = io.BytesIO(code)
    with zipfile.ZipFile(buf, "a") as z:
        z.write(__file__, "flash_parquet.py")
    code = buf.getvalue()
    signature = v.sha(Path(__file__).read_bytes())
    cmd = (
        "umask 077; export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 RAYON_NUM_THREADS=1; "
        "nice -n 10 python3 -B -c " + shlex.quote(boot) + " flash_parquet"
    )
    v.validate_release(v.V2)
    folders = v.load_parts()[v.V2]
    root = v.d.old.BASE / v.V2
    meta = iter(map(json.loads, (root / v.d.SEGMENTS).read_bytes().splitlines()))
    mount = v.PRIVATE / "flash-measure"
    v.d.protected(mount, 0o700)

    def inputs():
        for filename, group in folders.items():
            data = v.records(root / filename)
            for x in group:
                ref = {
                    k: x[k]
                    for k in (
                        "source",
                        "projection_sha256",
                        "termination",
                        "sample_sha256",
                        "k3",
                    )
                }
                last = 0
                pair = None
                while last < ref["k3"]["assistant_turns"]:
                    m = next(meta)
                    y = next(data)
                    v.require(
                        m["id"] == y["id"]
                        and m["original_id"] == ref["projection_sha256"]
                    )
                    v.require(m["target_start"] == last < m["target_end"])
                    last = m["target_end"]
                    if not ref["source"]["compactions"]:
                        v.require(y["id"] == m["original_id"])
                        pair = [json.loads(y["messages"]), json.loads(y["tools"])]
                yield [ref, pair]
            v.require(next(data, None) is None)
        v.require(next(meta, None) is None)

    def work(offset, path, key, body):
        data = str(len(code)).encode() + b"\n" + code + body
        response = json.loads(gzip.decompress(v.analysis_host.ssh(cmd, data)))
        if "error" in response:
            print(response["error"], response["where"])
            raise ValueError("measurement failed")
        rows = response["result"]
        if path.exists():
            cached = v.read(path)
            v.require(cached["key"] == key and cached["rows"] == rows)
            print("cross-check", len(rows))
        else:
            v.freeze(path, dict(key=key, rows=rows, parquet=signature))
            print("verified", offset, len(rows), flush=True)

    with ThreadPoolExecutor(4) as pool:
        jobs = []
        for j, group in enumerate(batched(inputs(), 180)):
            offset = 180 * j
            path = mount / (v.V2 + "-" + str(offset) + ".json")
            if offset and (offset < 1440 or path.exists()):
                continue
            key = v.sha(v.encoded(pins) + v.encoded([ref for ref, _ in group]))
            body = gzip.compress(v.d.compact(group).encode(), compresslevel=1)
            if len(jobs) >= 5:
                jobs.pop(0).result()
            jobs.append(pool.submit(work, offset, path, key, body))
        for f in jobs:
            f.result()


if __name__ == "__main__":
    import versions as v

    try:
        v.configure()
        v.analysis_host.configure(v.read(v.root_for(1) / "runtime.json"))
        collect(v)
    except Exception as e:
        v.failure(e)
        sys.exit(1)
