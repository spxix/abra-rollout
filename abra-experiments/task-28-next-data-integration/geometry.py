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


def triangle(row, c):
    # A variable must refer to one labelled segment or angle, with no inference from pixels.
    log = row["logic"]
    d = {re.sub(r"\s", "", v) for v in log["diagram_logic_form"]}
    t = {re.sub(r"\s", "", v) for v in log["text_logic_form"]}
    query = parts(r"Find\((.*)\)", t)
    if len(query) != 1:
        return
    goal = query[0][0]
    if re.fullmatch("[a-z]", goal):
        forms = parts(r"Equals\(((?:LengthOf|MeasureOf)\(.*\))," + goal + r"\)", d | t)
        if len(forms) != 1 or goal not in row["problem_text"]:
            return
        goal = forms[0][0]
    options = row["precise_value"]
    expected = options[ord(row["answer"]) - 65]
    if (
        type(expected) not in (int, float)
        or not math.isfinite(expected)
        or expected <= 0
    ):
        return
    if (
        sum(
            type(x) in (int, float) and math.isclose(x, expected, abs_tol=1e-5)
            for x in options
        )
        != 1
    ):
        return
    matches = []
    if m := re.fullmatch(r"MeasureOf\(Angle\(([A-Z]),([A-Z]),([A-Z])\)\)", goal):
        a, h, b = m.groups()
        vertices = {a, h, b}
        if len(vertices) != 3 or not vertices <= set(log["point_positions"]):
            return
        measured = collections.defaultdict(set)
        visible = set()
        for x, y, z, v in parts(ANG, d | t):
            if {x, y, z} == vertices:
                measured[y].add(float(v))
                if (x, y, z, v) in parts(ANG, d) and (x, y, z, v) not in parts(ANG, t):
                    visible.add(y)
        if visible and h not in measured and len(measured[a]) == len(measured[b]) == 1:
            v, w = next(iter(measured[a])), next(iter(measured[b]))
            if (
                v > 0
                and w > 0
                and math.isclose(v + w + expected, 180, rel_tol=0, abs_tol=1e-5)
            ):
                c["angle_sum"] += 1
                return dict(
                    operation="angles",
                    known={h + a + b: v, h + b + a: w},
                    target=a + h + b,
                    value=expected,
                )
        return
    m = re.fullmatch(r"LengthOf\(Line\(([A-Z]),([A-Z])\)\)", goal)
    if not m:
        return
    a, b = m.groups()
    if a == b or not {a, b} <= set(log["point_positions"]):
        return
    if (
        parts(PERP, t)
        or parts(ANG, t)
        or re.search(
            r"(?i)hypotenuse|diagonal|right|perpendicular|90", row["problem_text"]
        )
    ):
        return
    targets = frozenset((a, b))
    lengths = collections.defaultdict(set)
    for x, y, v in parts(VAL, d | t):
        lengths[frozenset((x, y))].add(float(v))
    if targets in lengths:
        return
    pairs = {(frozenset((x, z)), y) for x, y, z, v in parts(ANG, d) if float(v) == 90}
    for x, y, v, w in parts(PERP, d):
        shared = {x, y} & {v, w}
        if len(shared) == 1:
            pairs.add((frozenset((x, y, v, w)) - shared, shared.pop()))
    for ends, h in pairs:
        vertices = ends | {h}
        if (
            len(vertices) != 3
            or not targets <= vertices
            or not vertices <= set(log["point_positions"])
        ):
            continue
        z = next(iter(vertices - targets))
        sides = [frozenset([u, z]) for u in (a, b)]
        if not all(len(lengths[k]) == 1 for k in sides):
            continue
        values = {"".join(sorted(k)): next(iter(lengths[k])) for k in sides}
        u, v = values.values()
        if min(u, v) <= 0:
            continue
        if h == z:
            if math.isclose(math.hypot(u, v), expected, abs_tol=1e-5, rel_tol=0):
                matches.append(
                    dict(legs=values, vertex=h, target=a + b, value=expected)
                )
        else:
            hyp = values["".join(sorted(ends))]
            other = min(u, v)
            if hyp > other and math.isclose(
                math.sqrt(hyp**2 - other**2), expected, abs_tol=1e-5, rel_tol=0
            ):
                matches.append(
                    dict(
                        operation="leg",
                        known=values,
                        vertex=h,
                        target=a + b,
                        value=expected,
                    )
                )
    if len(matches) == 1:
        c[matches[0].get("operation", "additional_hypotenuse")] += 1
        return matches[0]


def loader():
    seen = DATA / "geometry-figures.json"
    require(digest(seen) == read(HERE / "checks/geometry.figures.json")["sha256"])
    keep = read(seen)
    c = collections.Counter()
    for n, row, raw in originals("geometry"):
        if keep.get(sha(n.encode())) != sha(raw):
            continue
        c["image"] += 1
        certificate = parse(row, c) or triangle(row, c)
        if certificate:
            yield (
                dict(
                    prompt=row["problem_text"],
                    origin=n,
                    family="geometry-right-"
                    + certificate.get("operation", "hypotenuse"),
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
    freeze(HERE / "checks/full/geometry.scope.json", dict(counts=c))


def controls():
    count = 0
    from full_pool import screened, CHECK

    for row in screened("geometry"):
        ref = row["reference"]
        if "known" in ref:
            a, b = sorted(ref["known"].values())
            terms = (
                [a, b, 180 - a - b]
                if ref["operation"] == "angles"
                else [b * b, a * a, b * b - a * a]
            )
            ans = {k: v for k, v in ref.items() if k != "operation"}
            ans["terms"] = terms
            equiv = dict(
                ans,
                target=ans["target"][::-1],
                known={k[::-1]: v for k, v in ans["known"].items()},
            )
            wrong = [
                {},
                ref,
                dict(ans, target="?"),
                dict(ans, terms=terms[:2] + [terms[2] + 1]),
                dict(ans, value=ans["value"] + 1),
                dict(ans, known={}),
                "A",
            ]
        else:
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
        CHECK / "geometry.certificates.json",
        dict(
            sha256=read(CHECK / "geometry.screen.json")["sha256"],
            gold=count,
            equivalent=count,
            wrong=count * len(wrong),
            adapter=digest(Path(geometry.__file__)),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    from full_pool import screening

    screening("geometry")
    controls()
