"""Recreate historical input files only after verifying the original batch and every digest."""

import json, os, subprocess, sys, tempfile, traceback
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiment import D, G, HOME, binding, read, sha, encoded, require, ledger
from core.files import write
from core.prepare import ENVS, prepare_one
from benchmarks import adapter

OUT = D / "checks/round6"


def inventory(names):
    by_dataset = defaultdict(list)
    versions = read(D / "sources.json")["batches"]
    for name in names:
        root = D / name
        require(
            sha((root / "manifest.json").read_bytes())
            == versions[name]["manifest"]
            == read(root / "manifest.sha256")
        )
        manifest = read(root / "manifest.json")
        for row in manifest["cases"]:
            s = ledger.Sample(row["dataset"], row["case"], 1)
            by_dataset[s.dataset].append(
                (root, s, row["inputs"], manifest["config"].get("solve_timeout_sec"))
            )
    for b, group in by_dataset.items():
        checks = {
            (x["batch"], x["sample_sha256"]): x
            for x in read(OUT / "rebuilt" / (b + ".json"))
        }
        for root, s, meta, limit in group:
            key = sha(encoded(vars(s)))
            check = checks[root.name, key]
            require(sha(encoded(meta)) == check["inputs"])
            hashes = {"inputs/" + k: v for k, v in meta["files"].items()} | {
                "reference.json": meta["reference"]
            }
            require(check["files"] == len(hashes))
            yield root, s, meta, limit, check["exact"], hashes


def restore(name):
    from core.archive import material

    grouped = defaultdict(list)
    images = read(OUT / "previous-images.json")
    for root, s, meta, limit, exact, hashes in inventory([name]):
        folder = material(root, s)
        if exact:
            grouped[s.dataset, limit].append((s.case, meta, hashes, folder))
        else:
            require(all(sha((folder / k).read_bytes()) == v for k, v in hashes.items()))
    for (b, limit), group in grouped.items():
        mod, _, backend = adapter(b)
        ids = [c for c, *_ in group]
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            args = [b, tmp, ids, backend, None, None, limit, binding(b, ids, images)]
            if getattr(mod, "interpreter", None):
                proc = subprocess.run(
                    [ENVS / mod.interpreter, "-B", "-m", "core.prepare"],
                    cwd=G,
                    input=encoded(args),
                    capture_output=True,
                )
                require(proc.returncode == 0)
                actual = json.loads(proc.stdout)
            else:
                actual = prepare_one(b, Path(tmp), *args[2:])
            for cid, meta, hashes, folder in group:
                require(actual[cid] == meta)
                for k, h in hashes.items():
                    data = (Path(tmp) / b / cid / k).read_bytes()
                    require(sha(data) == h and (folder / k).resolve() == folder / k)
                    write(folder / k, data)
    return sum(map(len, grouped.values()))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        for name in sys.argv[1:]:
            require(name in read(D / "sources.json")["batches"])
            with ledger.locked(D / name):
                print("verified", restore(name))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
