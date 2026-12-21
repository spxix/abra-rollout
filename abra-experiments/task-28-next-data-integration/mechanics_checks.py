import importlib.util
import json
from admit import DATA, HERE, require, digest, freeze


def main():
    code = HERE.parents[1] / "general-rollout/benchmarks/mechanics/__init__.py"
    if not code.exists():
        code = HERE.parents[1] / "general-rollout/benchmarks/mechanics/__init__.py"
    spec = importlib.util.spec_from_file_location("benchmarks.mechanics", code)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    path = DATA / "full/mechanics.screen.gz"
    count = 0
    from full_pool import screened

    for row in screened("mechanics"):
        ref = row["reference"]
        unit = ref["unit"]
        value = ref["answer"]
        alt, scale = next(iter(mod.UNITS[unit].items()))
        for n, u, expected in [
            (value, unit, 1),
            (value / scale, alt, 1),
            (value, "wrong", 0),
            (value * 1.01, unit, 0),
            (float("nan"), unit, 0),
            (0, unit, 0),
        ]:
            require(
                mod.grade(
                    ref,
                    {"answer": json.dumps(dict(value=n, unit=u))},
                    {},
                    src=None,
                    lock=None,
                )["score"]
                == expected
            )
        require(mod.grade(ref, {"answer": ""}, {}, src=None, lock=None)["score"] == 0)
        count += 1
    freeze(
        HERE / "checks/full/mechanics.units.json",
        dict(
            sha256=digest(path),
            publisher=digest(HERE / "checks/full/mechanics.publisher.json"),
            gold=count,
            nop_rejected=count,
            conversion=count,
            wrong_dimension_rejected=count,
            one_percent_error_rejected=count,
            nonfinite_rejected=count,
        ),
    )
    print("controls", count)


if __name__ == "__main__":
    main()
