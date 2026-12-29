"""Restrict SPIQA to papers carrying a matching permissive license in the frozen metadata."""

from evidence import *
import collections


def paper_inputs():
    ref = inspect_tree("spiqa")
    path = RAW / "spiqa/train_val/SPIQA_train.json"
    if sha(path) != ref["files"][15]["lfs"]["sha256"]:
        raise ValueError("pin")
    return read(path)


def scan(job):
    n, f, ids = job
    path = OUT / f"paper-{n}.json"
    if path.exists():
        return read(path)
    p = pq.ParquetFile(Remote("papers", f))
    seen = {}
    for i in range(p.num_row_groups):
        group = p.metadata.row_group(i)
        s = group.column(0).statistics
        if s and s.has_min_max and not any(s.min <= k <= s.max for k in ids):
            continue
        cols = p.read_row_group(i, columns=["id", "license"], use_threads=False)
        for key, value in zip(
            cols["id"].to_pylist(), cols["license"].to_pylist(), strict=True
        ):
            if key in ids:
                seen[key] = value or ""
    save(path, seen)
    return seen


if __name__ == "__main__":
    data = paper_inputs()
    ids = {k.split("v")[0] for k in data}
    seen = {}
    work = [(i, f, ids) for i, f in enumerate(parts("papers"))]
    with cf.ThreadPoolExecutor(5) as pool:
        for fut in cf.as_completed([pool.submit(scan, j) for j in work]):
            try:
                seen.update(fut.result())
                print("matched", len(seen), flush=True)
            except Exception as e:
                print(type(e).__name__, flush=True)
    counts = collections.Counter(
        (v or "").replace("https:", "http:") for v in seen.values()
    )
    print(counts.most_common(9))
    if len(list(OUT.glob("paper-*.json"))) == len(work):
        save(OUT / "licenses.json", seen)
