"""Count exact judge dependencies for all metadata-qualified 5x rows."""

from contests import Remote, secure, jobs, COLUMNS
from admit import HERE, read, require, freeze
from collections import Counter
import pyarrow.parquet as pq
import os


def scan():
    secure()
    c = Counter()
    for job in jobs():
        t = pq.ParquetFile(Remote(*job))
        for batch in t.iter_batches(batch_size=32, columns=COLUMNS, use_threads=False):
            for x in batch.to_pylist():
                if (
                    min(
                        len(x[k] or [])
                        for k in ["correct_submissions", "incorrect_submissions"]
                    )
                    < 10
                    or min(
                        x[k] or 0 for k in ["true_positive_rate", "true_negative_rate"]
                    )
                    < 0.9
                ):
                    continue
                c["hq"] += 1
                checker = x["checker"] or ""
                c["testlib"] += "testlib.h" in checker
                c["cpp_main"] += "int main" in checker
                c["checker"] += bool(checker.strip())
                c["interactive"] += "interactive" in (x["description"] or "").lower()
    require(c["hq"] == read(HERE / "checks/contests.runtime.json")["hq"])
    print(c)
    freeze(HERE / "checks/contests.checkers.json", c)


if __name__ == "__main__":
    os.umask(0o077)
    scan()
