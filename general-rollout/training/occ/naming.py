"""Stable public names, separate from immutable collection and scoring keys."""

import re
from pathlib import Path

from . import check, read

SOURCES = read(Path(__file__).with_name("sources.json"))


def normalize(name):
    result = re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower()
    check(result and not result.startswith("abra_"))
    return result


def identifier(name, version):
    check(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-v[0-9]+(?:\.[0-9]+)*", version))
    return normalize(name) + "_" + normalize(version)


def asset_name(version, item):
    check(item in SOURCES)
    return identifier(SOURCES[item]["name"], version)


def resolve(spec):
    """Map public recipe references back to the frozen internal sampler keys."""
    resolved = []
    seen = set()
    for entry in spec["sources"]:
        version = entry["version"]
        names = {asset_name(version, k): k for k in SOURCES}
        check(len(names) == len(SOURCES))
        key = entry["data_id"]
        check(key in names and key not in seen and "item" not in entry)
        seen.add(key)
        resolved.append(dict(entry, item=names[key]))
    return dict(spec, sources=resolved)
