"""Verify completed shards while the remaining source journals are still streaming."""

import json, sys, time, traceback, os
from pathlib import Path

import delivery as d
from core.files import read, freeze, sha, write
from readback import verify_part, readback
from concurrent.futures import ThreadPoolExecutor


def pipeline(parts, release):
    folder = d.PRIVATE / release
    aux = folder.with_name(release + "-proofs")
    if (
        not folder.exists()
        and (d.HERE / "checks" / (release + "-published.json")).exists()
    ):
        folder = d.WORK.parent / "general-rollout-traj" / "legacy" / release
    d.bundle()

    def check(name):
        path = aux / (name + ".json")
        while not path.exists():
            time.sleep(5)
        proof = read(path)
        d.need(proof["key"] == sha(d.compact([d.version(), parts[name]]).encode()))
        index = aux / (name + ".jsonl")
        write(
            index,
            b"".join(
                (d.compact(m) + "\n").encode()
                for _, track in proof["rows"]
                for m, _ in track
            ),
        )
        values = list(map(json.loads, index.read_bytes().splitlines()))
        stamp = aux / (name + ".verified")
        key = sha(
            d.compact(
                [
                    d.version(),
                    proof["sha256"],
                    sha(path.read_bytes()),
                    sha(index.read_bytes()),
                    sha(Path(__file__).with_name("readback.py").read_bytes()),
                ]
            ).encode()
        )
        if not stamp.exists():
            result = verify_part(d, folder / name, parts[name], proof, values)
            freeze(stamp, dict(key=key, verified=result))
        saved = read(stamp)
        d.need(
            saved["key"] == key and d.verify.file_hash(folder / name) == proof["sha256"]
        )
        return proof, saved["verified"]

    with ThreadPoolExecutor(3) as pool:
        results = dict(zip(parts, pool.map(check, parts), strict=True))
    while not (folder / d.SEGMENTS).exists():
        time.sleep(2)
    d.need(
        (folder / d.SEGMENTS).read_bytes()
        == b"".join((aux / (n + ".jsonl")).read_bytes() for n in parts)
    )
    return readback(
        d,
        folder,
        parts,
        {n: v[0] for n, v in results.items()},
        verified=[v[1] for v in results.values()],
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        pipeline(d.inputs(), d.V1)
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
