"""Offline Task-5 replay. Run with the frozen contract interpreter and -B."""

import hashlib, json, os, sys, statistics, contextlib, io
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "task-5-frontier-bench"
P = HERE.parents[1] / ".private" / OLD.name
SRC = P / "automationbench-src"
BASE = OLD / "g3/automation"
DATA = P / "verification/g3/automation"
os.environ["AUTOMATIONBENCH_STRICT_ASSERTIONS"] = "1"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SRC))


def checked(path, expected):
    b = path.read_bytes()
    if hashlib.sha256(b).hexdigest() != expected:
        raise ValueError("archive hash mismatch")
    return b


def grade(row, world, length):
    from automationbench.rubric import (
        AssertionRegistry as R,
        partial_credit,
        task_completed_correctly,
    )
    from automationbench.schema.world import WorldState

    initial = row["initial"]["initial_state"]
    before = WorldState.model_validate(initial)
    assert world.meta.allowed_services == row["initial"]["allowed_services"]
    state = dict(
        info=dict(assertions=row["checks"]), initial_state=initial, world=world
    )
    partial = partial_credit(state)
    strict = int(task_completed_correctly(state))
    checks = [
        (
            R.check(before, a) and a.get("excluded") is not False,
            R.is_negative(a["type"]),
            bool(R.check(world, a)),
        )
        for a in row["checks"]
        if a.get("scored") is not False and a.get("excluded") is not True
    ]

    def split(i):
        guards = [x[2] for x in checks if x[i]]
        targets = [x[2] for x in checks if not x[i]]
        if not targets:
            raise ValueError("empty objective denominator")
        broken = guards.count(False)
        return (
            len(guards),
            broken,
            len(targets),
            sum(targets),
            0.0 if broken or length else sum(targets) / len(targets),
        )

    g, b, n, k, aa = split(0)
    assert partial == k / (n + b) and strict == int(k == n and not b)
    return dict(
        guards=g,
        broken=b,
        targets=n,
        passed=k,
        ignored=len(row["checks"]) - len(checks),
        strict=0 if length else strict,
        partial=0 if length else partial,
        aa=aa,
        decorator=split(1)[-1],
    )


def controls():
    from automationbench.schema.world import WorldState
    from automationbench.schema.buffer import BufferPost

    w = WorldState()
    w.meta.allowed_services = ["buffer"]

    def score(counts, length=False):
        checks = [dict(type="buffer_post_count", count=n) for n in counts]
        row = dict(
            initial=dict(initial_state={"buffer": {}}, allowed_services=["buffer"]),
            checks=checks,
        )
        r = grade(row, w, length)
        return r["strict"], r["aa"], r["partial"]

    w.buffer.posts.append(BufferPost(channel_id="fixture", text="control"))
    assert score([1]) == (1, 1, 1)
    assert score([1, 2]) == (0, 0.5, 0.5)
    assert score([1, 0]) == (0, 0, 0.5)
    assert score([1], True) == (0, 0, 0)
    try:
        score([0])
    except ValueError:
        pass
    else:
        raise AssertionError("empty denominator accepted")


def summarize(rows):
    return dict(
        n=len(rows),
        **{
            k: sum(r[k] for r in rows)
            for k in (
                "strict",
                "guards",
                "broken",
                "targets",
                "passed",
                "ignored",
                "length",
            )
        },
        breached=sum(r["broken"] > 0 for r in rows),
        safe_partial=sum(0 < r["aa"] < 1 for r in rows),
        safe_zero=sum(not r["broken"] and not r["aa"] for r in rows),
        min_targets=min(r["targets"] for r in rows),
        **{
            k: statistics.mean(r[k] for r in rows)
            for k in ("aa", "partial", "decorator")
        },
        without_veto=statistics.mean(
            0 if r["length"] else r["passed"] / r["targets"] for r in rows
        ),
    )


def main():
    src = json.loads((BASE / "sources.json").read_bytes())
    assert src["revision"] == "4a8e1061254004d9dac807054eed33fad7d1ff14"
    for name, oid in src["git_blobs"].items():
        b = (SRC / name).read_bytes()
        assert (
            hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest() == oid
        )
    assert all(
        str(p.relative_to(SRC)) in src["git_blobs"]
        for p in (SRC / "automationbench").rglob("*.py")
    )
    from automationbench.schema.world import WorldState

    controls()
    records = json.loads((BASE / "results.json").read_bytes())
    assert len(records) == len(src["tasks"]) == 600 and {
        r["id"] for r in records
    } == set(src["tasks"])
    pairs = []
    for r in records:
        cid = r["id"]
        if cid == "operations-1203":
            assert r["run_id"] == "731b0801-861f-4310-b752-89ac8b8922f0"
        (path,) = DATA.glob("*/" + cid + "/world_state.json")
        h = r["files"]["world_state.json"]
        checked(path, h)
        checked(DATA / "tasks" / (cid + ".json"), src["tasks"][cid])
        pairs.append((r, path, h))
    rows = []
    for r, path, h in pairs:
        cid = r["id"]
        task = json.loads(checked(DATA / "tasks" / (cid + ".json"), src["tasks"][cid]))
        scores = grade(
            task, WorldState.model_validate_json(checked(path, h)), r["length"]
        )
        assert scores["strict"] == r["score"] and scores["partial"] == r["partial"]
        rows.append(
            dict(
                **{
                    k: r[k]
                    for k in (
                        "id",
                        "sample",
                        "run_id",
                        "session_id",
                        "task_id",
                        "length",
                    )
                },
                domain=cid.rsplit("-", 1)[0],
                sha256=h,
                **scores,
            )
        )
    totals = summarize(rows)
    assert totals["strict"] == 334 and totals["partial"] == statistics.mean(
        r["partial"] for r in records
    )
    domains = {
        d: summarize([r for r in rows if r["domain"] == d])
        for d in sorted({r["domain"] for r in rows})
    }
    assert len(domains) == 6
    result = dict(
        source=src["revision"],
        verified_blobs=len(src["git_blobs"]),
        controls_passed=5,
        verified_archives=len(rows),
        matched_unrounded=len(rows),
        total=totals,
        domains=domains,
    )
    for name, data in [
        ("cases.jsonl", "".join(json.dumps(r) + "\n" for r in rows)),
        ("summary.json", json.dumps(result, indent=2) + "\n"),
    ]:
        path = HERE / name
        if path.exists():
            assert path.read_text() == data
        else:
            path.write_text(data)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            main()
    except Exception as e:
        import traceback

        print(
            type(e).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
