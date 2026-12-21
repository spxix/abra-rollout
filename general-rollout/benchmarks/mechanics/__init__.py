"""Scalar ClassicalMechanicsV1 with the existing persistent, offline Python guest."""

import json
import math
from ..science_python import allow_internet, backend, dependencies, material, tools
from .._closed import selected_pool

dependencies = (*dependencies, "science_python/__init__.py")
UNITS = {
    "m": {"cm": 0.01, "mm": 0.001, "km": 1000},
    "m/s": {"km/h": 1 / 3.6, "cm/s": 0.01},
    "m/s^2": {"cm/s^2": 0.01, "m/s²": 1},
    "N": {"kN": 1000},
    "kg": {"g": 0.001},
    "J": {"kJ": 1000},
    "rad/s": {"rpm": math.pi / 30},
    "degrees": {"deg": 1, "rad": 180 / math.pi, "°": 1},
    "s": {"ms": 0.001, "min": 60},
    "W": {"kW": 1000},
    "rad/s^2": {"rad/s²": 1},
    "N/m": {"kN/m": 1000},
}

# Conversion factors are expressed in the publisher's requested output unit.
for aliases, choices in [
    (("meter/second",), {"m/s": 1, "km/h": 1 / 3.6}),
    (("meter",), {"m": 1, "cm": 0.01}),
    (("Newton",), {"N": 1, "kN": 1000}),
    (("second",), {"s": 1, "min": 60}),
    (("joule",), {"J": 1, "kJ": 1000}),
    (("watt",), {"W": 1, "kW": 1000}),
    (("m/s²", "meter/second^2"), {"m/s^2": 1, "cm/s^2": 0.01}),
    (("radian/second", "radian per second"), {"rad/s": 1, "rpm": math.pi / 30}),
    (("radian/second^2",), {"rad/s^2": 1}),
    (("radian", "rad"), {"degrees": math.pi / 180, "rad": 1}),
    (("degree",), {"degrees": 1, "rad": 180 / math.pi}),
    (("rpm", "RPM"), {"rad/s": 30 / math.pi}),
    (("revolution", "revolutions"), {"rad": 1 / (2 * math.pi), "degrees": 1 / 360}),
    (("unitless", "dimensionless"), {"1": 1, "unitless": 1, "dimensionless": 1}),
    (("Hz",), {"kHz": 1000, "1/s": 1}),
    (("N·s", "N*s", "kg·m/s"), {"N s": 1, "kg*m/s": 1, "N*s": 1}),
    (
        ("kg·m²/s", "kg*m^2/s", "kg·m^2/s", "J-s", "Joule-seconds"),
        {"J*s": 1, "kg*m^2/s": 1},
    ),
    (("kg-m^2", "kg·m²", "kg*m^2", "kg·m^2"), {"kg m^2": 1, "kg*m^2": 1}),
    (("N·m", "N-m"), {"N*m": 1, "N m": 1}),
    (("N m^2",), {"N*m^2": 1}),
]:
    for alias in aliases:
        UNITS[alias] = choices


def prepare(src, lock, wanted=None):
    python = dict(
        type="function",
        name=tools[0],
        description="Run a Python cell. Variables persist across calls. Use print for output.",
        parameters=dict(
            type="object",
            properties={"code": {"type": "string"}},
            required=["code"],
            additionalProperties=False,
        ),
    )
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        if wanted is not None and row["id"] not in wanted:
            continue
        unit = row["reference"]["unit"]
        if unit not in UNITS:
            raise ValueError("Unsupported reference unit")
        row["prompt"] += (
            f'\n\nPython is available for calculations. Return only JSON with a numeric "value" and "unit" equal to "{unit}". Keep at least six significant digits.'
        )
        yield row["id"], material(dict(row, tools=[python]))


def grade(ref, a, files, *, src, lock):
    try:
        obj = json.loads(a["answer"])
        n, unit = obj["value"], obj["unit"]
        if (
            type(n) not in (float, int)
            or not isinstance(unit, str)
            or not math.isfinite(n)
        ):
            raise ValueError()
        scale = 1 if unit == ref["unit"] else UNITS[ref["unit"]].get(unit)
        if scale is None:
            return dict(score=0, label="dimension")
        ok = math.isclose(n * scale, ref["answer"], rel_tol=1e-4, abs_tol=1e-12)
        return dict(score=int(ok), label="pass" if ok else "numeric")
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return dict(score=0, label="format")
