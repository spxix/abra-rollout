"""Task-12 stage inputs and controls. Use the framework CLI for run/report/export/retire."""

import io, json, os, subprocess, sys, zipfile, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
T = D.parent / "task-11-general-eval-refactor"
G = ROOT / "general-rollout"
W = ROOT.parent / ".codex/worktrees" / D.name / "AbraNext"
sys.path.insert(0,str(G))
from core import ledger, archive, grade
from core.files import read, freeze, encoded, sha, write
from core.prepare import prepare, dependencies
from core.inventory import scan
from backends import abra
from backends.abra import require


def git(*args):
    return subprocess.check_output(["git", *args], cwd=W, text=True).strip()


def version():
    commit = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")
    require(
        not git("status", "--porcelain")
        and read(D / "g0" / ("outer-" + tree[:12] + ".json"))["tree"] == tree
    )
    from core.build import version as pinned
    return pinned(W,"origin/wndai/task-12-scalable-rollout",commit)


def config():
    c = read(G / "configs/config.json")
    commit = version()
    build = read(D / "g1" / commit[:12] / "build.json")
    require(build["commit"] == commit and build["answer_verified"])
    return dict(c, commit=commit, image=build["image"])


def control_inputs(variant):
    from backends.fc import api
    from benchmarks import adapter
    from core.prepare import SOURCES
    import shlex
    pilot = D.parent / "task-5-frontier-bench/g2/formal/pilot"
    cid = read(pilot / "templates.json")["items"][0]["instance_id"]
    mod,lock,_=adapter("deepswe")
    image=mod.image(lock,cid)
    backend="dind"
    proof = read(pilot / "controls/oracle.json")
    patch = (
        ROOT
        / ".private/task-5-frontier-bench/verification/g2/formal/pilot/controls/after.patch"
    ).read_bytes()
    require(sha(patch) == proof["after"])
    if variant == "nop":
        patch = b""
    if variant == "broken":
        patch = b"diff --git a/missing b/missing\ninvalid patch\n"
    data, v = mod.verification(
        SOURCES, cid, lock["cases"][cid], patch, proof["base_sha"]
    )
    probe = """import socket
for host in ('1.1.1.1','8.8.8.8'):
    try:
        socket.create_connection((host,443),2).close()
    except OSError:
        continue
    raise SystemExit(1)
print('blocked')"""
    v["outputs"]["network.txt"] = dict(path="/logs/verifier/network.txt", required=True)
    v["command"] = (
        "python3 -c "
        + shlex.quote(probe)
        + " >/logs/verifier/network.txt || exit 97; "
        + v["command"]
    )
    if (backend, variant) != ("dind", "oracle"):
        # The official script reorganizes the verifier directory. Write the
        # diagnostic after it returns, keeping the pre-test network guard.
        v["command"] = (
            v["command"].replace(
                " >/logs/verifier/network.txt || exit 97;", " >/dev/null || exit 97;"
            )
            + " && echo blocked >/logs/verifier/network.txt"
        )
    if variant in ("oversize", "missing"):
        v["command"] += (
            " && "
            + ("truncate -s 67108865" if variant == "oversize" else "rm -f")
            + " /logs/verifier/test-stdout.txt"
        )
    prompt = b"Verify the frozen patch locally."
    spec = dict(
        mode="verify",
        execution_env=backend,
        instance_id=cid,
        cwd="/app",
        artifact_mode="git_patch",
        patch_source="committed",
        tools=[],
        enable_subagent=False,
        timeout_sec=1820,
        prompt_sha256=sha(prompt),
        verification=v,
    )
    if backend == "dind":
        spec.update(
            image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
            limits=dict(cpu=2, memory_mib=8192),
        )
    data.update({"instruction.md": prompt, "task_spec.json": encoded(spec)})
    return cid,data,patch


def controls(name):
    from core import build
    from benchmarks import adapter
    schedule=read(G/"configs/schedule.json")

    commit = version()
    out = D / "g1" / commit[:12]
    c = dict(read(G / "configs/config.json"), commit=commit, image=None)
    with ledger.locked(out):
        prior = out / "default/config.json"
        if name == "build" and prior.exists():
            c = read(prior)
            require(c["commit"] == commit)
        clear = abra.preflight(c)
        active = scan()
        if name == "build":
            root = out / "default"
            require(
                all(
                    (root / "runs" / r["runId"] / "receipt.json").exists()
                    for r in active
                )
            )
            freeze(root / "config.json", c)
            build.default(out,c)
            return
        require(name in ("oracle", "nop"))
        c = config()
        root = out / ("task12-" + commit[:12] + "-" + name)
        require(
            all((root / "runs" / r["runId"] / "receipt.json").exists() for r in active)
        )
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        cid, files, patch = control_inputs(name)
        spec = json.loads(files["task_spec.json"])
        if name == "oracle":
            v = spec["verification"]
            v["command"] = (
                v["command"].replace(
                    " >/logs/verifier/network.txt || exit 97;",
                    " >/dev/null || exit 97;",
                )
                + " && echo blocked >/logs/verifier/network.txt"
            )
            files["task_spec.json"] = encoded(spec)
        sample = ledger.Sample("deepswe", cid, 1)
        dest = archive.packet(root, sample, "verify") / "inputs"
        for k, data in files.items():
            write(dest / k, data)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {
            name: dict(sample=vars(sample), files=hashes, backend="dind", clear=clear)
        }
        payload = abra.payload(
            c, schedule, clear, sample.dataset, "dind", {name: (dest, hashes)}, True
        )
        rec, item, _ = build.run(root,c, "verify", meta, payload)
        proof = archive.capture(root, rec, item)
        archive.validate(root, rec, item, proof)
        a, raw = grade.original(root, sample, proof, "verify")
        result = adapter("deepswe")[0].verified(
            raw, {"model.patch": patch}, a["receipt"]["verifier_issues"]
        )
        require(
            raw["network.txt"].strip() == b"blocked"
            and result["score"] == int(name == "oracle")
            and not result.get("audit")
        )
        freeze(
            root / "result.json",
            dict(result=result, identity=proof["identity"], patch=sha(patch)),
        )


def selection(name):
    c = config()
    schedule = read(G / "configs/schedule.json")
    old = read(T / "task11-formal/manifest.json")
    ids = {b: [] for b in schedule["order"]}
    for row in old["rows"]:
        s = row["sample"]
        ids[s["dataset"]].append(s["case"])
    require(sum(map(len, ids.values())) == 2309)
    image = old["schedule"]["pilot_first"]["hle_diamond"]
    if name == "formal":
        schedule["pilot_first"] = {"hle_diamond": image}
        return c, schedule
    c.update(slots=1, verification_slots=1, sandbox_slots=1)
    if name == "local":
        selected = dict(
            hle_diamond=[image], aa=ids["aa"][:1], arxivmath=ids["arxivmath"][:1]
        )
    elif name == "dind":
        selected = dict(deepswe=ids["deepswe"][:1], automation=ids["automation"][:2])
    elif name == "fc":
        selected = {b: ids[b][:1] for b in ("deepswe", "office", "automation")}
        c["backends"] = dict.fromkeys(selected, "fc")
    elif name in ("off", "medium", "max"):
        c.update(slots=4, sandbox_slots=4, service_slots=4)
        selected = dict(apex=ids["apex"][:2], automation=ids["automation"][:2])
        c.update(thinking_level=name, thinking_map={"off": "none", "medium": "medium"})
        if name == "medium":
            c.update(
                resources=dict(cpuMillis=6000, memoryMiB=16384),
                limits=dict(cpu=4, memory_mib=12288),
            )
    elif name == "external":
        selected = dict(automation=ids["automation"][2:4])
        c.update(isolation_mode="sample", service_slots=2, slots=2, sandbox_slots=2)
    elif name == "mixed":
        selected = dict(
            aa=ids["aa"][1:7], apex=ids["apex"][:8], arxivmath=ids["arxivmath"][1:7]
        )
        c.update(slots=20, sandbox_slots=20, service_slots=20, judge_workers=6)
    elif name == "multi":
        selected = dict(
            apex=ids["apex"],
            aa=ids["aa"][:4],
            automation=ids["automation"][:4],
            office=ids["office"][:2],
        )
        schedule.update(samples_per_case=4, samples_per_case_by_dataset={"apex": 8})
        c.update(slots=128, sandbox_slots=None, verification_slots=16)
    else:
        raise ValueError("stage")
    schedule.update(order=list(selected), ids=selected)
    return c, schedule


def setup(name):
    import experiments

    root = (D / "g3" if name == "external" else D) / ("task12-" + name)
    with ledger.locked(root):
        c, schedule = selection(name)
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        if not (root / "manifest.json").exists():
            ledger.check(
                root,
                G,
                dependencies(schedule["order"], c.get("backends")),
                prepare(root),
            )
        rows = ledger.manifest(root, G)
        versions = read(root / "manifest.json")["versions"]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for path, digest in sorted(versions.items()):
                raw = (G / path).read_bytes()
                require(sha(raw) == digest)
                z.writestr(
                    zipfile.ZipInfo(path), raw, compress_type=zipfile.ZIP_DEFLATED
                )
        target = root.parent / "runtime" / (sha(buf.getvalue()) + ".zip")
        write(target, buf.getvalue())
        paths = sorted(
            {
                str(archive.material(root, s) / "inputs")
                for s, m in rows.items()
                if m["backend"] != "fc"
            }
        )
        if paths:
            experiments.parse_inputs(W, paths)
        freeze(
            root / "runtime.json",
            dict(
                snapshot=str(target.relative_to(root.parent)),
                sha256=sha(buf.getvalue()),
                parsed_inputs=len(paths),
                manifest=read(root / "manifest.sha256"),
                planned=len(rows),
            ),
        )
        print(name, len(rows))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] in ("build", "oracle", "nop"):
            controls(sys.argv[1])
        else:
            setup(sys.argv[1])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-5:]
            ],
        )
        sys.exit(1)
