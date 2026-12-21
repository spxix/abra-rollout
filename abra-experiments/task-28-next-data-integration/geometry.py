"""Verify train diagrams against explicit predicates only. Never infer perpendiculars from pixels."""

from pathlib import Path
import base64, collections, json, math, os, re
from admit import HERE, DATA, require, read, sha, digest, encoded, freeze, build
from figures import originals
from benchmarks import geometry

TARGET = r"Find\(LengthOf\(Line\(([A-Z]),([A-Z])\)\)\)"
VAL = r"Equals\(LengthOf\(Line\(([A-Z]),([A-Z])\)\),(\d+(?:\.\d+)?)\)"
PERP = r"Perpendicular\(Line\(([A-Z]),([A-Z])\),Line\(([A-Z]),([A-Z])\)\)"
ANG = r"Equals\(MeasureOf\(Angle\(([A-Z]),([A-Z]),([A-Z])\)\),(\d+(?:\.\d+)?)\)"


def parts(pat, group):
    return [m.groups() for v in group if (m := re.fullmatch(pat, v))]


def parse(row, c):
    log = row["logic"]
    d = {re.sub(r"\s", "", v) for v in log["diagram_logic_form"]}
    t = {re.sub(r"\s", "", v) for v in log["text_logic_form"]}
    find = parts(TARGET, t)
    if len(find) != 1 or sum("Find(" in v for v in t) != 1:
        return
    a, b = find[0]
    c["length_target"] += 1
    text = row["problem_text"]
    ref = row["precise_value"][ord(row["answer"]) - 65]
    if not isinstance(ref, (float, int)) or ref <= 0:
        return
    lengths = collections.defaultdict(set)
    for x, y, v in parts(VAL, d | t):
        lengths[frozenset((x, y))].add(float(v))
    right = {(frozenset((x, z)), y) for x, y, z, v in parts(ANG, d) if float(v) == 90}
    for x, y, v, w in parts(PERP, d):
        common = set((x, y)) & set((v, w))
        if len(common) == 1:
            right.add((frozenset((x, y, v, w)) - common, common.pop()))
    endpoints = frozenset((a, b))
    valid = []
    for h in set(log["point_positions"]) - endpoints:
        legs = [lengths[frozenset((x, h))] for x in (a, b)]
        if any(len(v) != 1 for v in legs):
            continue
        c["adjacent_pairs"] += 1
        if (endpoints, h) not in right:
            continue
        c["diagram_right"] += 1
        p, q = [next(iter(v)) for v in legs]
        if min(p, q) <= 0 or not math.isclose(
            math.hypot(p, q), ref, abs_tol=1e-5, rel_tol=0
        ):
            continue
        if (
            len(h) != 1
            or not endpoints <= set(text)
            or not endpoints <= set(log["point_positions"])
            or endpoints in lengths
        ):
            continue
        if (
            parts(PERP, t)
            or parts(ANG, t)
            or re.search(r"(?i)hypotenuse|diagonal|right|perpendicular|90", text)
        ):
            continue
        if (
            sum(
                isinstance(v, (float, int)) and math.isclose(v, ref, abs_tol=1e-5)
                for v in row["precise_value"]
            )
            != 1
        ):
            continue
        valid.append(
            dict(
                legs={"".join(sorted((u, h))): v for u, v in zip((a, b), (p, q))},
                vertex=h,
                target=a + b,
                value=ref,
            )
        )
    if len(valid) == 1:
        c["verified"] += 1
        return valid[0]


def loader():
    seen = DATA / "geometry-figures.json"
    require(digest(seen) == read(HERE / "checks/geometry.figures.json")["sha256"])
    keep = read(seen)
    c = collections.Counter()
    for n, row, raw in originals("geometry"):
        if keep.get(sha(n.encode())) != sha(raw):
            continue
        c["image"] += 1
        certificate = parse(row, c)
        if certificate:
            yield (
                dict(
                    prompt=row["problem_text"],
                    origin=n,
                    family="geometry-right-hypotenuse",
                    stratum="diagram",
                    image=base64.b64encode(raw).decode(),
                    image_sha256=sha(raw),
                    reference=certificate,
                ),
                [
                    json.dumps(row["logic"]),
                    json.dumps(row["choices"]),
                    row["detailed_solution"],
                ],
            )
    freeze(HERE / "checks/geometry.scope.json", dict(counts=c))


def controls():
    count = 0
    for line in (DATA / "prepared/geometry/rows.bin").read_bytes().splitlines():
        ref = json.loads(line)["reference"]
        a, b = [v * v for v in ref["legs"].values()]
        ans = dict(ref, squares=[a, b, a + b])
        equiv = dict(
            ans,
            target=ans["target"][::-1],
            legs={k[::-1]: v for k, v in ans["legs"].items()},
            squares=[b, a, a + b],
        )
        wrong = [
            {},
            ref,
            dict(ans, vertex="?"),
            dict(ans, squares=[a, b, a + b + 1]),
            dict(ans, value=ans["value"] + 1),
            dict(ans, legs={}),
            "A",
        ]
        for case, expected in [(ans, 1), (equiv, 1)] + [(w, 0) for w in wrong]:
            require(
                geometry.score_answer(None, None, ref, json.dumps(case))["score"]
                == expected
            )
        count += 1
    freeze(
        HERE / "checks/geometry.controls.json",
        dict(
            sha256=read(HERE / "checks/geometry.json")["sha256"],
            gold=count,
            equivalent=count,
            wrong=count * len(wrong),
            adapter=digest(Path(geometry.__file__)),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    build("geometry", loader, "geometry")
    controls()
