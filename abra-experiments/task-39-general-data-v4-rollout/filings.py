"""Match EDGAR accessions to the original HTML column in an immutable filing snapshot."""

from evidence import *
from collections import Counter, defaultdict


def index(job):
    i, f = job
    path = OUT / "filings" / ("accessions-" + str(i) + ".json")
    if path.exists():
        return read(path)
    fr = Remote("sec", f)
    p = pq.ParquetFile(fr)
    groups = []
    for j in range(p.num_row_groups):
        keys = p.read_row_group(
            j, columns=["metadata_accession-number"], use_threads=False
        ).column(0)
        col = p.metadata.row_group(j).column(0)
        groups.append(
            dict(
                ids=[key.replace("-", "") for key in keys.to_pylist()],
                size=col.total_compressed_size,
            )
        )
    save(path, groups)
    return groups


def match():
    (OUT / "filings").mkdir(exist_ok=True)
    secure(OUT / "filings")
    ids = read(OUT / "sec-urls.json")["rows"]
    wanted = {url.split("/")[-2] for _, urls in ids for url in urls}
    found = defaultdict(list)
    n = 0
    work = list(enumerate(parts("sec")))
    with cf.ThreadPoolExecutor(6) as pool:
        jobs = {pool.submit(index, job): job[0] for job in work}
        for fut in cf.as_completed(jobs):
            try:
                groups = fut.result()
            except Exception as exc:
                print("error", jobs[fut], type(exc).__name__, flush=True)
                continue
            n += 1
            for g, group in enumerate(groups):
                for r, key in enumerate(group["ids"]):
                    if key in wanted:
                        found[key].append([jobs[fut], g, r])
            if n % 10 == 0:
                print(n, len(found), flush=True)
    stats = Counter(matched=len(found), wanted=len(wanted), shards=n)
    for i, urls in ids:
        hit = {u.split("/")[-2] for u in urls if u.split("/")[-2] in found}
        stats["one_or_more"] += bool(hit)
        stats["multiple"] += len(hit) >= 2
    print(stats, flush=True)
    if n == len(work):
        save(OUT / "filings" / "matched.json", dict(stats=stats, index=found))


if __name__ == "__main__":
    match()
