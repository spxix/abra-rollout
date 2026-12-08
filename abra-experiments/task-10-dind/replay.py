"""Rebuild closed-book inputs and replay frozen Task-8 answers and judge journals offline."""

import collections, contextlib, io, json, os, sys, tempfile, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
OLD = D.parent / "task-8-general-eval-framework"
P = ROOT / ".private" / OLD.name
sys.path.insert(0, str(ROOT / "general-eval"))
from benchmarks import knowledge
from math_cases import prepare, sha, encoded
import scoring


def read(p):
    return json.loads(p.read_bytes())


def require(ok):
    if not ok:
        raise ValueError("replay mismatch")


def closed():
    cache = Path.home() / ".cache/abra-leaderboard-official/sources"
    revisions = read(OLD / "score-revisions.json")
    counts = collections.Counter()
    points = collections.Counter()
    hashes = []
    with tempfile.TemporaryDirectory(dir=P.parent) as tmp:
        root = Path(tmp)
        (root / "sources").symlink_to(P / "sources", target_is_directory=True)
        rows = prepare(root, cache)
        for b in ("aa", "hle_diamond"):
            rows.update(knowledge.prepare(root, b))
        for cid, m in rows.items():
            b = m["benchmark"]
            for name, h in m["files"].items():
                require(sha((P / "inputs" / cid / name).read_bytes()) == h)
            ref = P / "references" / (cid + ".json")
            require(sha(ref.read_bytes()) == m["reference"])
            path = P / "answers" / ref.name
            score = read(
                OLD / revisions[cid]["path"]
                if cid in revisions
                else OLD / "scores" / ref.name
            )
            require(
                sha(path.read_bytes())
                == score["sha256"]
                == path.with_suffix(".sha256").read_text()
            )
            a = read(path)["archive"]
            if a["length"] or not a["answer"].strip():
                value = 0
            elif b in ("arxivmath", "apex"):
                value = scoring.math(
                    cache,
                    **read(ref),
                    answer=a["answer"],
                    tokens=score["output_tokens"],
                )["score"]
            else:
                folder = P / ("hle-fixed" if cid in revisions else "judge") / cid
                result = knowledge.judge(
                    folder,
                    b,
                    read(ref),
                    a["answer"],
                    read(OLD / "schedule.json")["judge"]["model"],
                    {},
                    lambda: True,
                    lambda _: None,
                )
                require(result["label"] == score["reason"])
                value = result["score"]
            require(value == score["score"])
            counts[b] += 1
            points[b] += value
            hashes.append(sha(encoded([cid, m, score["sha256"], value])))
    require(counts == dict(arxivmath=151, apex=12, aa=300, hle_diamond=1000))
    return dict(
        counts=counts,
        points=points,
        paired_sha256=sha(encoded(sorted(hashes))),
        differences=0,
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            result = closed()
        (D / "closed-replay.json").write_bytes(encoded(result))
        print(result)
    except Exception as exc:
        sys.exit(
            str(
                (
                    type(exc).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)[-5:]
                    ],
                )
            )
        )
