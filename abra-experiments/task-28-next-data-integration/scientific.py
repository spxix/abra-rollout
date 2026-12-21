"""Rebuild the offline scientific Python environment and check every newly supported task."""

import io, os, zipfile, tarfile
from admit import RAW, DATA, freeze, digest, require, write, sha
from test_all import BASE, RUNNER, controls
from full_pool import CHECK, screened
from probe import verify
from benchmarks import deepcoder


def bundle():
    paths = sorted(
        p for d in ("wheels", "scientific") for p in (RAW / "bigcode" / d).glob("*.whl")
    )
    require(len(paths) == 26)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for path in paths:
            require(path.stat().st_mode & 0o777 == 0o600)
            z.writestr(zipfile.ZipInfo(path.name), path.read_bytes())
    target = DATA / "full/bigcode-libraries.zip"
    write(target, stream.getvalue())
    freeze(
        CHECK / "bigcode.packages.json",
        dict(sha256=digest(target), wheels={p.name: digest(p) for p in paths}),
    )
    target = DATA / "full/bigcode-libraries.tar.xz"
    if not target.exists():
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:xz", preset=5) as tar:
            for path in paths:
                with zipfile.ZipFile(path) as wheel:
                    for record in sorted(wheel.infolist(), key=lambda x: x.filename):
                        name = record.filename
                        if record.is_dir() or {
                            "test",
                            "tests",
                            "benchmarks",
                            "__pycache__",
                        } & set(name.split("/")):
                            continue
                        require(
                            not name.startswith("/") and ".." not in name.split("/")
                        )
                        item = tarfile.TarInfo(name)
                        item.size = record.file_size
                        with wheel.open(record) as raw:
                            tar.addfile(item, raw)
        write(target, output.getvalue())
    freeze(
        CHECK / "bigcode.runtime.json",
        dict(
            sha256=digest(target),
            bytes=target.stat().st_size,
            source=digest(CHECK / "bigcode.packages.json"),
        ),
    )
    print("archive", target.stat().st_size, flush=True)
    return target.read_bytes()


def run():
    rows = list(screened("bigcode_extra"))
    libs = bundle()
    files = {
        "runner.py": (BASE / "scientific.py").read_bytes(),
        "verifier.py": RUNNER.read_bytes(),
        "libraries-a.bin": libs[: len(libs) // 2],
        "libraries-b.bin": libs[len(libs) // 2 :],
        "input.gz": controls("bigcode", rows),
    }
    env = deepcoder.verification_env(None, "control", {})
    env["limits"] = dict(cpu=4, memory_mib=6144)
    result = verify("big-science-parts", files, timeout=5400, env=env, lane=3)
    flags = []
    for row, (gold, nop, wrong) in zip(rows, result, strict=True):
        count = row["reference"]["count"]
        flags.append(
            gold == [count, 0] and nop[1] > 0 and wrong[1] > 0 and wrong[0] == count
        )
    freeze(
        CHECK / "bigcode_extra.publisher.json",
        dict(
            screen=digest(CHECK / "bigcode_extra.screen.json"),
            valid=flags,
            passed=sum(flags),
            results=result,
            verifier_files={k: sha(v) for k, v in files.items() if k != "input.gz"},
        ),
    )
    print("bigcode_extra", len(flags), sum(flags), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    run()
