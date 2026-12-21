"""Calibrate dialogue scorers against public synthetic turns, also after offline replay."""

import os, json, sys
from admit import SOURCE, HERE, require, freeze, read, digest, encoded, sha
from publish import BASE, publish
from compatibility import multiround
from benchmarks import multi_if, sequor
from concurrent.futures import ThreadPoolExecutor


def validate(name):
    from judged import score

    if name == "sequor":
        path = BASE / "benchmarks/sequor/source.json"
        if not path.exists():
            freeze(
                path,
                dict(pool=name, revision=read(SOURCE / "sequor/git.json")["revision"]),
            )
    n = 3 if name == "multi_if" else 50
    result = multiround(n)
    require(result["projected_user"] == result["projected_assistant"] == n)
    lock = dict(rounds=n)
    if name == "multi_if":
        src = read(SOURCE / name / "git.json")
        lock.update(checker_revision=src["revision"], archive_sha256=src["sha256"])
        rules = dict(
            instructions=["detectable_format:number_bullet_lists"],
            arguments=[dict(num_bullets=2)],
        )
        ref = dict(turns=["给出两条项目符号。"] * 3, checks=[rules] * 3)

        def run(i):
            a = ["* 一\n* 二"] * 3
            if i:
                a[i] = "* 一"
            return multi_if.score_answer(None, lock, ref, json.dumps(a))
    else:
        ref = dict(
            turns=[
                "Reply with exactly amber.",
                "Replace amber by blue.",
                "Drop the color rule. Return one digit.",
            ],
            checks=[
                [dict(text=x)]
                for x in [
                    "Only the word amber",
                    "Only the word blue",
                    "Only a single digit",
                ]
            ],
        )

        def run(i):
            a = ["amber", "blue", "7"]
            if i:
                a[i] = "amber" if i == 1 else "blue"
            return score(name, ref, json.dumps(a), "turns-" + str(i), shared=True)

    with ThreadPoolExecutor() as executor:
        outcomes = list(executor.map(run, range(3)))
    require(
        [x["turn_pass"] for x in outcomes]
        == [[True, True, True], [True, False, True], [True, True, False]]
    )
    freeze(
        HERE / f"checks/{name}.controls.json",
        dict(
            sha256=read(HERE / f"checks/{name}.json")["sha256"],
            binding=lock,
            adapter=digest(BASE / f"benchmarks/{name}/__init__.py"),
            rounds=n,
            users=result["projected_user"],
            assistants=result["projected_assistant"],
            outcomes=outcomes,
        ),
    )
    return name


if __name__ == "__main__":
    os.umask(0o077)
    with ThreadPoolExecutor() as executor:
        for name in executor.map(validate, sys.argv[1:]):
            publish(name)
