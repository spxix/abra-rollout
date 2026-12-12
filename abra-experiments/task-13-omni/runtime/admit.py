"""Admit one calibrated representative only after its full pool audit succeeds."""

from control import D, PRIVATE, G, read, encoded, write, need, freeze, sha, ledger
from benchmarks import adapter
import os, sys, re, subprocess, tarfile
from pathlib import Path


def admit(record, index):
    item = read(record)[index]
    group, ref = read(PRIVATE / "runtime" / record.name.removeprefix("registry-"))[
        index
    ]
    need(item["group"] == group)
    ultra = group == "ultra-hard"
    dataset = "ultraterminal" if ultra else "swe_smith"
    repo = "ultraterminal" if ultra else "swe-smith"
    key = "mimo_code" if ultra else group.removeprefix("SWE-smith-")
    digest = item["dev"]["manifest"]["sha256"]
    tag = "sha-" + digest[:24]
    mirror = D / "mirror" / repo / tag
    image = dict(repo="spx-sandbox/" + repo, tag=tag, digest="sha256:" + digest)
    need(read(mirror / "published.json")["digest"] == image["digest"])
    need(read(mirror / "receipt.json")["source"] == item["source_sha256"])
    prefix = "omni-" + ("ultra-code" if ultra else group.lower()) + "-" + digest[:12]
    cases = (
        ["oracle", "nop", "oracle-verify", "nop-verify"]
        if ultra
        else ["oracle", "nop", "interference", "initialize"]
    )
    checks = {}
    if ultra:
        (row,) = [
            x
            for p in (PRIVATE / "data/ultra_probes").glob("*.json")
            if (x := read(p))["pool"] == key
        ]
        cid = row["id"]
        case = dict(
            image=image,
            image_cwd=item["dev"]["cwd"],
            source_sha256=item["source_sha256"],
        )
    else:
        profile = PRIVATE / "runtime/profiles" / (sha(ref.encode()) + ".json")
        info = read(profile)
        need(info["remove"] and info["restore"])
        # The fault index must carry the exact clean test bytes restored during replay.
        diff = info["instance"]["patch"].encode()
        changed = subprocess.run(
            ["git", "apply", "--numstat", "-z"],
            input=diff,
            capture_output=True,
            check=True,
            cwd="/tmp",
        ).stdout
        paths = {
            entry.split(b"\t", 2)[2].decode()
            for entry in changed.rstrip(b"\0").split(b"\0")
        }
        need(paths and "" not in paths and paths.isdisjoint(info["restore"]))
        upstream = read(D.parent / "checks/SWE-smith.json")
        bundle = PRIVATE / "upstream" / (upstream["revision"] + ".tar.gz")
        need(sha(bundle.read_bytes()) == upstream["archive_sha256"])
        source = PRIVATE / "upstream/SWE-smith"
        expected = set()
        with tarfile.open(bundle) as tar:
            for member in tar:
                rel = Path(*Path(member.name).parts[1:])
                if (
                    member.isfile()
                    and rel.parts[:1] == ("swesmith",)
                    and rel.suffix == ".py"
                ):
                    need((source / rel).read_bytes() == tar.extractfile(member).read())
                    expected.add(source / rel)
        need(expected and expected == set((source / "swesmith").rglob("*.py")))
        cid = info["instance"]["instance_id"]
        case = dict(
            image=image,
            profile_sha256=sha(profile.read_bytes()),
            initial_sha256=sha(profile.with_suffix(".patch").read_bytes()),
        )
    for kind in cases:
        path = D / "controls" / (prefix + "-" + kind)
        contract = read(path / "contract.json")
        need(
            contract["source"] == item["source_sha256"]
            and contract["image"].endswith("/" + image["repo"] + "@" + image["digest"])
        )
        need(
            contract["archive"] == row["sha256"]
            if ultra
            else contract["profile"] == case["profile_sha256"]
        )
        result = read(path / "result.json")
        need(result["metrics"]["kill_ok"] and result["metrics"]["model_requests"] == 0)
        score = result["result"]
        if ultra and kind in ("oracle", "nop"):
            need((score["bytes"] > 0) == (kind == "oracle"))
        elif kind == "initialize":
            need(score["initial_sha256"] == case["initial_sha256"])
        else:
            need(score["score"] == score["expected"] == int(kind.startswith("oracle")))
        checks[kind] = dict(
            run=result["identity"]["run"],
            result_sha256=sha((path / "result.json").read_bytes()),
            commit=read(path / "config.json")["commit"],
        )
    need(len({v["run"] for v in checks.values()}) == len(checks))
    need(len({v["commit"] for v in checks.values()}) == 1)
    audit = read(D.parent / "data/clean.json")[dataset]
    need(
        audit["document_rescan_hits"]
        == audit["rescan_hits"]
        == audit["choice_filter_hits"]
        == 0
        and audit["status"] == "accepted"
    )
    need(
        read(D.parent / "data/audit.json")[dataset]["sha256"] == audit["source_sha256"]
    )
    with ledger.locked(D / "admission"):
        mod, lock, _ = adapter(dataset)
        need(lock.setdefault("pool_sha256", audit["sha256"]) == audit["sha256"])
        ident = sha(cid.encode())
        need(lock["cases"].setdefault(ident, case) == case)
        ((found, (files, _, _)),) = mod.prepare(None, lock, {cid})
        need(
            found == cid
            and not re.search(
                rb"weapon|rifle|pistol|explosive|virus|bacteria|pathogen|toxin|plasmid|vaccine",
                files["instruction.md"],
                re.I,
            )
        )
        write(G / "benchmarks" / dataset / "source.json", encoded(lock), replace=True)
        freeze(PRIVATE / "runtime/selection" / (key + ".json"), {dataset: [cid]})
        freeze(
            D / "admission" / (key + ".json"),
            dict(
                dataset=dataset,
                case_sha256=ident,
                pool_sha256=audit["sha256"],
                source_pool_sha256=audit["source_sha256"],
                pool_manifest="data/clean.json",
                checks=checks,
                image=image,
            ),
        )
    print(key, "accepted")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        admit(Path(sys.argv[1]), int(sys.argv[2]))
    except Exception as e:
        print("not admitted", type(e).__name__)
        raise SystemExit(1)
