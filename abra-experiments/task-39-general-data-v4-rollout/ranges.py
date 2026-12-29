"""Resume the original publisher files in bounded chunks with full LFS verification."""

from sources import RAW, read, secure, get, sha, cf, os, sys, time
import fcntl


def fetch(job):
    url, path, lo, hi, size = job
    part = path.with_suffix(path.suffix + "." + str(lo))
    for trial in range(4):
        start = lo + (part.stat().st_size if part.exists() else 0)
        if start == hi:
            return
        if start > hi:
            raise ValueError("size")
        try:
            with get(
                url, headers={"Range": f"bytes={start}-{hi - 1}"}, stream=True
            ) as r:
                if (
                    r.status_code != 206
                    or r.headers.get("Content-Range")
                    != f"bytes {start}-{hi - 1}/{size}"
                ):
                    raise ValueError("range")
                with part.open("ab") as out:
                    for b in r.iter_content(2**20):
                        out.write(b)
            if part.stat().st_size == hi - lo:
                return
        except Exception:
            time.sleep(1 + trial)
    raise ValueError("incomplete range")


def run(n, specs):
    state = []
    for spec in specs:
        name, i = spec.split(":")
        meta = read(RAW / name / "tree.json")
        f = meta["files"][int(i)]
        path = RAW / name / f["rfilename"]
        path.parent.mkdir(exist_ok=True, parents=True)
        secure(path.parent)
        if path.exists():
            if sha(path) != f["lfs"]["sha256"]:
                raise ValueError("drift")
            continue
        tmp = path.with_suffix(path.suffix + ".part")
        lo = tmp.stat().st_size if tmp.exists() else 0
        size = f["size"]
        stride = 96 * 2**20
        url = f"https://huggingface.co/datasets/{meta['repo']}/resolve/{meta['revision']}/{f['rfilename']}"
        state.append(
            (
                spec,
                path,
                tmp,
                f,
                [
                    (url, path, start, min(start + stride, size), size)
                    for start in range(lo, size, stride)
                ],
            )
        )
    with cf.ThreadPoolExecutor(n) as pool:
        tasks = {j: pool.submit(fetch, j) for _, _, _, _, jobs in state for j in jobs}
        for spec, path, tmp, f, jobs in state:
            for job in jobs:
                tasks[job].result()
                part = path.with_suffix(path.suffix + "." + str(job[2]))
                with tmp.open("ab") as dst, part.open("rb") as src:
                    if dst.tell() != job[2]:
                        raise ValueError("offset")
                    while b := src.read(2**20):
                        dst.write(b)
                part.unlink()
            if sha(tmp) != f["lfs"]["sha256"]:
                raise ValueError("drift")
            tmp.rename(path)
            print(spec, f["size"], f["lfs"]["sha256"], flush=True)


if __name__ == "__main__":
    run(int(sys.argv[1]), sys.argv[2:])
