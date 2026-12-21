"""Real gateway checks before allowing any answer sampling on semantic tasks."""

import base64, os, sys, json, traceback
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
    build,
    filter_rows,
)
from gateway import PRIVATE, CHECK, JUDGE, grade, ledger, replay
from benchmarks import adapter
from benchmarks._closed import image
from visual_controls import picture


def score(name, ref, response, kind):
    root = PRIVATE / ("panel-" + name)
    freeze(root / "schedule.json", dict(judge=JUDGE))
    dest = root / kind
    key = sha(encoded([ref, response]))[:20]
    s = ledger.Sample(name, "control-" + key, 1)
    proof = dict(identity=dict.fromkeys(["run", "session", "task"], "control-" + key))
    for trial in range(3):
        try:
            result = grade.routed_judge(
                dest, s, ref, response, JUDGE, proof, CHECK / "judge-slots"
            )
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


def run(name):
    guard.init()
    path = DATA / (name + "-panel.json")
    require(digest(path) == read(HERE / "checks" / (name + ".scope.json"))["sha256"])
    rows, proof = filter_rows(name, read(path))
    print(name, len(rows), proof["excluded"], flush=True)
    controls(name)
    earlier = read(HERE / "checks/panel" / (name + ".publisher.json"))["results"]
    positions = {x["identity"]: str(i) for i, x in enumerate(earlier)}
    tested = []
    for i, row in enumerate(rows):
        ref = row["reference"]
        if name == "phys":
            ref = dict(ref, image_url=link(base64.b64decode(row["image"])))
            submitted = json.dumps(
                [dict(steps=s, answer=a) for s, a in zip(ref["steps"], ref["answers"])],
                ensure_ascii=False,
            )
        else:
            submitted = json.dumps(
                dict(
                    answer=ref["answer"],
                    evidence=[
                        dict(page=p, claim=f)
                        for f, group in zip(ref["facts"], ref["sources"])
                        for p in group
                    ],
                )
            )
        identity = sha(row["id"].encode())
        result = score(
            name, ref, submitted, "publisher-" + positions.get(identity, identity[:16])
        )
        if identity in positions:
            require(result == earlier[int(positions[identity])]["gold"])
        ok = result["score"] == 1 and (
            name != "phys"
            or (result["diagram_needed"] and not any(result["first_error"]))
        )
        tested.append(dict(identity=sha(row["id"].encode()), gold=result, passed=ok))
        print(name, i, ok, flush=True)
    freeze(
        HERE / "checks" / (name + ".publisher.json"),
        dict(
            panel=proof,
            results=tested,
            adapter=digest(__import__("pathlib").Path(adapter(name)[0].__file__)),
        ),
    )
    valid = {x["identity"] for x in tested if x["passed"]}
    require(valid)

    def loader():
        for row, extra in read(path):
            key = name + "-" + sha(encoded([name, row["origin"]]))[:24]
            if sha(key.encode()) in valid:
                yield row, extra
            else:
                yield "panel_gate"

    build(name, loader, name)
    freeze(
        HERE / "checks" / (name + ".controls.json"),
        dict(
            sha256=read(HERE / "checks" / (name + ".json"))["sha256"],
            positive=len(valid),
            publisher=digest(HERE / "checks" / (name + ".publisher.json")),
            synthetic=digest(HERE / "checks" / (name + ".synthetic.json")),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(CHECK):
        for name in sys.argv[1:]:
            try:
                run(name)
            except Exception as exc:
                print(
                    name,
                    type(exc).__name__,
                    [
                        (os.path.basename(f.filename), f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)[-4:]
                    ],
                    flush=True,
                )
