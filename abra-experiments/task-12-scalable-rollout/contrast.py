"""Separate binary pass/fail contrast from nonconstant signed AA scores."""

import gzip, json, os, tempfile, hashlib
from execute import D, archive, read, freeze
from core.trajectories import directory
from verify_export import check


def main():
    root = D / "task12-multi"
    report = read(root / "report.json")
    groups = {
        (b, c): g["n"]
        for b, v in report["groups"].items()
        for c, g in v["sampling"]["cases"].items()
        if g["state"] == "mixed"
    }
    folder = directory(archive.PRIVATE / "experiments" / root.name / "exports")
    ref = read(root / "checks/groups.json")["mixed"]
    source = folder / ref["file"]
    with source.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == ref["sha256"], "source")
    seen = set()
    with tempfile.NamedTemporaryFile(dir=folder) as tmp:
        with (
            gzip.open(source, "rb") as stream,
            gzip.GzipFile(fileobj=tmp, mode="wb", filename="", mtime=0) as out,
        ):
            for line in stream:
                s = json.loads(line)["sample"]
                key = s["dataset"], s["case"]
                if key in groups:
                    seen.add((*key, s["index"]))
                    out.write(line)
        check(
            seen == {(*k, i) for k, n in groups.items() for i in range(1, n + 1)},
            "coverage",
        )
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.seek(0)
        digest = hashlib.file_digest(tmp, "sha256").hexdigest()
        target = folder / (digest + ".jsonl.gz")
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            pass
        with target.open("rb") as f:
            check(hashlib.file_digest(f, "sha256").hexdigest() == digest, "digest")
    freeze(
        root / "checks/contrast.json",
        dict(groups=len(groups), exported=len(seen), file=target.name, sha256=digest),
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
