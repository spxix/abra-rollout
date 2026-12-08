"""Freeze shared code before G2 and verify installed, wire and kernel evidence afterwards."""

import os, sys, traceback
from execute import D, G, version, ledger, archive, abra, read, encoded, freeze, sha
from backends.audit import check_params, fingerprint
from verify_export import check


def pin():
    trees = {}
    for name in ("core", "backends"):
        files = [
            p
            for p in (G / name).rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        ]
        trees[name] = sha(encoded(ledger.snapshot(G, files)))
    freeze(D / "g2" / "versions.json", dict(commit=version(), trees=trees))


def audit(level):
    root = D / ("task12-" + level)
    c = read(root / "config.json")
    schedule = read(root / "schedule.json")
    check(c["commit"] == version() and c["thinking_level"] == level, "config")
    records = []
    multi = False
    thought = False
    for s in ledger.manifest(root, G):
        answer = read(root / s.path / "answer.json")
        i = answer["identity"]
        a = read(archive.packet(root, s, "answer") / i["run"] / "archive.json")
        profile = archive.profile_for(i["run"])
        (installed,) = [
            m
            for m in profile["agentConfig"]["harnessSettings"]["models"]
            if m["id"] == c["model"]
        ]
        entry = abra.entry(c, schedule, s.dataset)
        check(installed["thinkingLevelMap"] == entry["thinkingLevelMap"], "installed")
        requests = [v for k, v in a["wire"] if k == "abra.request"]
        check(
            requests and all(m["thinkingLevel"] == level for m in a["assistants"]),
            "level",
        )
        for req in requests:
            check_params(req["params"], entry)
            try:
                check_params(
                    req["params"],
                    dict(
                        entry,
                        thinkingLevelMap={"max": "medium" if level == "max" else "max"},
                    ),
                )
            except ValueError:
                pass
            else:
                raise ValueError("negative control")
        thoughts = sum(
            any(h != fingerprint("") for h in (v.get("reasoning") or {}).values())
            for k, v in a["wire"]
            if k == "abra.response"
        )
        thought |= bool(thoughts)
        r = a["receipt"]
        vm = None
        cpu = None
        memory = None
        if s.dataset == "automation":
            vm = profile["resources"]
            cpu = r["cgroup_cpu"]
            memory = r["cgroup_limit_bytes"]
            check(
                vm == abra.resources(c, s.dataset)
                and cpu == (4 if level == "medium" else 2)
                and memory == (12 if level == "medium" else 8) * 2**30,
                "limits",
            )
            multi |= bool(a["tools"] and any(q["replay"] for q in requests))
        records.append(
            dict(
                identity=i,
                installed=sha(encoded(installed)),
                requests=len(requests),
                params=sorted({sha(encoded(q["params"])) for q in requests}),
                thoughts=thoughts,
                tools=len(a["tools"]),
                vm=vm,
                cpu=cpu,
                memory=memory,
            )
        )
    check(multi and thought == (level != "off"), "reasoning evidence")
    freeze(
        D / "g2" / (level + ".json"),
        dict(level=level, wrong_level_rejected=True, records=records),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        pin()
        for level in sys.argv[1:]:
            audit(level)
    except Exception as e:
        print(
            type(e).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]],
        )
        sys.exit(1)
