"""OfficeRL official rule package, immutable seeds and clean render round trips."""

import base64, io, json, os, zipfile
from admit import HERE, RAW, DATA, archive, sha, encoded, read, require, digest, freeze
from compatibility import records
from probe import verify
from benchmarks import deepcoder
from backends.fc import api


def packages():
    data = {}
    for wheel in (RAW / "office_rl/renderer").glob("*.whl"):
        data[wheel.name.split("-")[0] + ".zip"] = wheel.read_bytes()
    buf = io.BytesIO()
    with archive("office_rl") as t, zipfile.ZipFile(buf, "w") as z:
        for m in t:
            if (
                "/officerl_rules/" in m.name
                and m.name.endswith(".py")
                and "/tests/" not in m.name
            ):
                z.writestr(
                    zipfile.ZipInfo(m.name.split("/", 1)[1]),
                    t.extractfile(m).read(),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
    data["rules.zip"] = buf.getvalue()
    from core.files import write

    for leaf, content in data.items():
        write(RAW / "office_rl/renderer" / leaf, content)
    return data


def main():
    source = HERE / "runtime/office_rl/runner.py"
    if not source.exists():
        source = HERE.parents[1] / "general-rollout/benchmarks/office_rl/runner.py"
    data = packages() | {"runner.py": source.read_bytes()}
    selected = {}
    for line in (DATA / "prepared/office_rl/rows.bin").open("rb"):
        row = json.loads(line)
        selected.setdefault(row["stratum"], row)
    samples = []
    for i, r in enumerate(records("office_rl", ["extra_info"])):
        for app, row in selected.items():
            if i != row["row"]:
                continue
            item = r["extra_info"]["tools_kwargs"]["task"]["metadata"]
            seed = next(
                x["content_b64"]
                for x in item["seed_files"]
                if x["name"] == row["target"]
            )
            require(sha(base64.b64decode(seed)) == row["seeds"][row["target"]])
            samples.append(
                dict(
                    app=app,
                    seed=seed,
                    student=seed,
                    control=True,
                    rules=json.loads(row["reference"]["definition"])["rules"][app],
                )
            )
    require(len(samples) == 2)
    data["data.json"] = encoded(samples)
    env = deepcoder.verification_env(None, "control", {})
    s = read(HERE / "checks/images/office.bound.json")["image"]
    env.update(image=api.REGISTRY + "/" + s["repo"] + "@" + s["digest"], cwd="/tmp")
    hashes = {k: sha(v) for k, v in data.items()}
    tag = "native-office-" + sha(encoded(hashes))[:10]
    result = verify(tag, data, env=env, lane=2)
    print(result, flush=True)
    require(
        isinstance(result, list)
        and len(result) == 2
        and all(
            r["rendered"]
            and r["gold"]["passed"] == r["resaved"]["passed"] == 1
            and r["negative"]["passed"] == 0
            and not r["seed"]["faults"]
            and r["seed"]["passed"] < r["seed"]["groups"]
            for r in result
        )
    )
    hashes.pop("data.json")
    freeze(
        HERE / "checks/office_rl.controls.json",
        dict(
            sha256=read(HERE / "checks/office_rl.json")["sha256"],
            image=s,
            files=hashes,
            controls=result,
            probe=tag,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
