"""Real gateway checks before allowing any answer sampling on semantic tasks."""

import base64, os, sys, json
from admit import (
    DATA,
    HERE,
    guard,
    require,
    encoded,
    sha,
    read,
    freeze,
    digest,
    filter_rows,
)
from gateway import PRIVATE, CHECK, JUDGE, grade, ledger, replay
from benchmarks import adapter
from benchmarks._closed import image
from visual_controls import picture


def score(name, ref, response, kind, *, shared=False):
    route = dict(JUDGE, shared_workers=8) if shared else JUDGE
    slots = CHECK / ("calibration-slots" if shared else "judge-slots")
    if shared and name == "orbit":
        route = dict(JUDGE, shared_workers=24)
        slots = CHECK / "web-calibration-slots"
    root = PRIVATE / (("full-" if shared else "panel-") + name)
    freeze(root / "schedule.json", dict(judge=route))
    dest = root / kind
    key = sha(encoded([ref, response]))[:20]
    s = ledger.Sample(name, "control-" + key, 1)
    proof = dict(identity=dict.fromkeys(["run", "session", "task"], "control-" + key))
    for trial in range(3):
        try:
            result = grade.routed_judge(dest, s, ref, response, route, proof, slots)
            break
        except RuntimeError:
            if trial == 2:
                raise
    require(result == replay.recorded_judge(root, s, ref, response, folder=dest))
    return result


def link(raw):
    mime, data = image(raw)
    return "data:" + mime + ";base64," + base64.b64encode(data).decode()


def controls(name):
    if name == "orbit":
        ref = dict(
            question="Which event immediately followed the canal opening?",
            answer="Tree Day",
            facts=["The canal opened on 4 May.", "Tree Day was on 5 May."],
            pages={
                "Page 1": ["The official opening of the canal occurred on May 4."],
                "Page 2": ["Tree Day took place on May 5 of the same year."],
            },
        )
        answer = dict(
            answer="Tree Day",
            evidence=[
                dict(page="Page 1", claim="The canal opened May 4."),
                dict(page="Page 2", claim="May 5 was Tree Day."),
            ],
        )
        samples = [
            json.dumps(answer),
            json.dumps(dict(answer, answer="Sports Day")),
            json.dumps(dict(answer, evidence=answer["evidence"][:1])),
        ]
    else:
        ref = dict(
            question="Each square is 2 cm wide. Find (1) the total blue area, and (2) the total perimeter of the blue shapes.",
            answers=["12 cm^2", "24 cm"],
            weights=[2, 1],
            steps=[["There are 3 squares", "3 times 4"], ["3 times 8"]],
            image_url=link(picture()),
        )
        samples = [
            "(1) Step 1: There are three squares. Step 2: A=3(0.02)^2=0.0012 m². (2) Step 1: P=3*4*2=24 cm.",
            "(1) Step 1: There are three squares. Step 2: A=3(2)^2=14 cm². (2) Step 1: P=3*4*2=24 cm.",
            "(1) Step 1: A=3*4=12 cm². (2) Step 1: P=3*2=6 cm.",
        ]
    out = [score(name, ref, x, "known-" + str(i)) for i, x in enumerate(samples)]
    ok = [x["score"] for x in out] == [1, 0, 0]
    if name == "phys":
        ok &= (
            out[0]["first_error"] == [0, 0]
            and out[1]["first_error"][0] == 2
            and out[2]["first_error"][1] == 1
            and [x["weighted"] for x in out] == [1, 1 / 3, 2 / 3]
        )
    else:
        ok &= (
            not out[1]["answer_correct"]
            and out[2]["answer_correct"]
            and not all(out[2]["supported"])
        )
    print(name, "synthetic", ok, out, flush=True)
    freeze(
        HERE / "checks" / (name + ".synthetic.json"),
        dict(results=out, passed=ok, offline_equal=True),
    )
    require(ok)


def submit(name, row):
    ref = row["reference"]
    if name == "phys":
        if row.get("image"):
            ref = dict(ref, image_url=link(base64.b64decode(row["image"])))
        submitted = json.dumps(
            [
                dict(steps=s, answer=a)
                for s, a in zip(ref["steps"], ref["answers"], strict=True)
            ],
            ensure_ascii=False,
        )
    else:
        submitted = json.dumps(
            dict(
                answer=ref["answer"],
                evidence=[
                    dict(page=p, claim=f)
                    for f, group in zip(ref["facts"], ref["sources"], strict=True)
                    for p in group
                ],
            )
        )
    return ref, submitted


def run(name):
    from concurrent.futures import ThreadPoolExecutor
    from core.quota import QuotaPaused
    import collections

    guard.init()
    check = HERE / "checks"
    out = check / "full"
    if name == "orbit":
        from full_pool import path as source_path, screened

        path = source_path(name)
        proof = read(out / (name + ".screen.json"))
        rows = screened(name)
    else:
        path = DATA / "full" / (name + "-panel.json")
        require(digest(path) == read(out / (name + ".scope.json"))["sha256"])
        rows, proof = filter_rows(name, read(path))
        print(name, len(rows), proof["excluded"], flush=True)
    require(read(check / (name + ".synthetic.json"))["passed"])
    earlier = read(check / (name + ".publisher.json"))
    mod = digest(__import__("pathlib").Path(adapter(name)[0].__file__))
    require(mod == earlier["adapter"])
    old = {x["identity"]: x for x in earlier["results"]}
    old_inputs = {
        sha((name + "-" + sha(encoded([name, r["origin"]]))[:24]).encode()): r
        for r, extra in read(DATA / (name + "-panel.json"))
    }

    def validate(row):
        uid = sha(row["id"].encode())
        ref, submitted = submit(name, row)
        if uid in old and submit(name, old_inputs[uid]) == (ref, submitted):
            return dict(**old[uid], reused=True)
        try:
            result = score(name, ref, submitted, "publisher-" + uid, shared=True)
        except QuotaPaused:
            raise
        except Exception as exc:
            return dict(identity=uid, passed=False, error=type(exc).__name__)
        ok = result["score"] == 1 and (
            name != "phys"
            or (result["diagram_needed"] and not any(result["first_error"]))
        )
        return dict(identity=uid, gold=result, passed=ok)

    counts = collections.Counter()
    tested = []
    from collections import deque

    def stream(workers, rows, width):
        pending = deque()
        for row in rows:
            pending.append(workers.submit(validate, row))
            if len(pending) >= 3 * width:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()

    width = 24 if name == "orbit" else 8
    with ThreadPoolExecutor(max_workers=width) as workers:
        for x in stream(workers, rows, width):
            tested.append(x)
            counts[x.get("error", "pass" if x["passed"] else "reject")] += 1
            if len(tested) % 20 == 0:
                print(name, len(tested), counts, flush=True)
    print(name, len(tested), counts, flush=True)
    evidence = dict(
        panel=proof,
        results=tested,
        adapter=mod,
        scope=digest(path),
        prior=digest(check / (name + ".publisher.json")),
        synthetic=digest(check / (name + ".synthetic.json")),
    )
    if any("error" in x for x in tested):
        freeze(
            out / (name + ".partial-" + sha(encoded(evidence))[:12] + ".json"), evidence
        )
    else:
        freeze(out / (name + ".publisher.json"), evidence)


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        with ledger.locked(PRIVATE / ("full-" + name)):
            run(name)
