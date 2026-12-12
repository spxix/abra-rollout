"""Model-free DinD checks on the exact shared guest digests."""

from live import *
import base64, tarfile, shlex
from backends.fc import api

sys.path.insert(0, str(T.parent / "task-11-general-eval-refactor"))
import calibrate as old


def logs_layer():
    # The non-root verification process needs an existing output directory.
    root = D / "images/workplace"
    with ledger.locked(root):
        image = read(root / "image.json")
        repo = image["repo"]
        acr = api.ACR()
        rid = acr.repository(repo)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as t:
            info = tarfile.TarInfo("logs/")
            info.type = tarfile.DIRTYPE
            info.mode = 0o700
            info.uid = info.gid = 1001
            t.addfile(info)
        raw = buf.getvalue()
        tag = "guest-" + sha(encoded([image, sha(raw)]))[:16]
        dest = root / "guest"
        before = api.tags(acr, rid)
        if not (dest / "receipt.json").exists():
            import uuid

            need(tag not in before and before[image["tag"]] == image["digest"])
            freeze(
                dest / "receipt.json",
                dict(
                    uuid=str(uuid.uuid4()),
                    at=abra.now(),
                    repo_id=rid,
                    base=image,
                    tag=tag,
                    layer=sha(raw),
                    before=before,
                ),
            )
            api.registry(
                acr,
                repo,
                image["digest"],
                layer=base64.b64encode(raw).decode(),
                dst=api.REGISTRY + "/" + repo + ":" + tag,
            )
        receipt = read(dest / "receipt.json")
        need(
            receipt["base"] == image
            and receipt["tag"] == tag
            and receipt["repo_id"] == rid
        )
        digest = acr.tag(rid, tag)["digest"]
        base = api.registry(acr, repo, image["digest"])
        current = api.registry(acr, repo, digest)
        need(
            current["layers"][:-1] == base["layers"]
            and current["last"] == "sha256:" + sha(raw)
            and current["config"]["User"] == "1001:1001"
        )
        freeze(dest / "image.json", dict(repo=repo, digest=digest, tag=tag))


def run(commit, b, script):
    root = D / "g1" / commit[:12] / ("omni-check-" + b)
    with ledger.locked(root):
        old.c = c = ready(commit)
        clear = gate(c)
        schedule = read(G / "configs/schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        from images import image_root

        image = read(
            image_root(b) / ("guest/image.json" if b == "workplace" else "image.json")
        )
        prompt = b"Run the isolated guest control."
        cmd = "python3 -c " + shlex.quote(script) + " >/logs/control.json"
        spec = dict(
            mode="verify",
            execution_env="dind",
            allow_internet=False,
            instance_id=root.name,
            cwd="/app",
            tools=[],
            artifact_mode="final_message",
            timeout_sec=600,
            limits=dict(cpu=2, memory_mib=8192),
            image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
            prompt_sha256=sha(prompt),
            verification=dict(
                command=cmd,
                files={},
                outputs={
                    "control.json": dict(path="/logs/control.json", required=True)
                },
            ),
        )
        s = ledger.Sample(b, root.name, 1)
        dest = archive.packet(root, s, "verify") / "inputs"
        files = {"instruction.md": prompt, "task_spec.json": encoded(spec)}
        for k, v in files.items():
            write(dest / k, v)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {
            root.name: dict(sample=vars(s), files=hashes, backend="dind", clear=clear)
        }
        payload = abra.payload(
            c, schedule, clear, b, "dind", {root.name: (dest, hashes)}, True
        )
        rec, task, _ = old.run(root, "verify", meta, payload)
        proof = archive.capture(root, rec, task)
        archive.validate(root, rec, task, proof)
        a, raw = grade.original(root, s, proof, "verify")
        r = a["receipt"]
        result = json.loads(raw["control.json"])
        need(result["passed"] is True and not r.get("oom_observed"))
        freeze(
            root / "result.json",
            dict(
                identity=proof["identity"],
                image=image,
                result=result,
                metrics={
                    k: r.get(k)
                    for k in (
                        "kill_ok",
                        "model_requests",
                        "network",
                        "guest_disk_free_bytes",
                        "memory_peak_bytes",
                        "oom_observed",
                    )
                },
            ),
        )


workplace = r"""
import json,os,subprocess,pathlib
assert os.getuid()==1001 and not os.access('/app',os.W_OK)
p=pathlib.Path('/tmp/abra-guest')
p.mkdir()
(p/'allow.json').write_text(json.dumps(['company_directory_find_email_address']))
def call(name):return subprocess.run(['python3','/app/bridge.py',name],input=b'{}',capture_output=True,timeout=90)
assert call('init').returncode==0 and call('bash').returncode!=0 and call('email_send_email').returncode!=0
assert call('company_directory_find_email_address').returncode==0
x=json.loads((p/'state.json').read_bytes())
assert len(x['actions'])==1 and len(x['state'])==6
print(json.dumps(dict(passed=True,containers=len(x['state']),denied=2)))
"""


def control(commit, b, name, spec, files, check, *, expansion=False, round_name="round4"):
    name = (round_name + "-" if expansion else "round3-") + name
    root = D / "g1" / commit[:12] / name
    with ledger.locked(root):
        old.c = c = ready(commit)
        if expansion:
            select_service(c, "ds41_metagross_tmp_router")
        if round_name == "round5":
            profile = read(D / "checks/round5/profile.json")
            need(profile["owner"] == c["owner"] and profile["commit"] == c["commit"]
                 and profile["image"] == c["image"] and profile["startup_env_count"] == 0)
            c["revision"] = profile["revision"]
        # Overlapping inventory pages can transiently duplicate a Run during
        # concurrent dispatch. Retry the complete read, preserving identity gates.
        for attempt in range(4):
            try:
                clear = gate(c)
                break
            except ValueError as exc:
                transient = str(exc) == "incomplete inventory" or getattr(
                    exc, "http_status", None
                ) in (429, 500, 502, 503, 504)
                if not expansion or not transient or attempt == 3:
                    raise
                import time

                time.sleep(5 * (attempt + 1))
        schedule = read(G / "configs/schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        prompt = b"Run the isolated publisher control."
        spec.update(
            mode="verify",
            instance_id=name,
            execution_env="dind",
            tools=[],
            artifact_mode="final_message",
            prompt_sha256=sha(prompt),
        )
        sample = ledger.Sample(b, name, 1)
        dest = archive.inputs(root, sample, "verify", "dind")
        files = files | {"instruction.md": prompt, "task_spec.json": encoded(spec)}
        for k, v in files.items():
            write(dest / k, v)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {
            name: dict(sample=vars(sample), files=hashes, backend="dind", clear=clear)
        }
        data = abra.payload(c, schedule, clear, b, "dind", {name: (dest, hashes)}, True)
        validated = list(root.glob("runs/*/" + name + ".validated.json"))
        if validated:
            (marker,) = validated
            rec = read(marker.parent / "receipt.json")
            need(rec["payload_sha256"] == sha(data))
            proof = read(marker.parent / (name + ".archive.json"))
        else:
            # A worker can lose its output pipe just after reserving the UUID.
            # Reconcile the original identity before sending the identical payload.
            existing = list(root.glob("runs/*/receipt.json"))
            if expansion and existing:
                (path,) = existing
                if not any(path.parent.glob("submit-*.json")):
                    rid = path.parent.name
                    try:
                        abra.cli("status", rid, "--json")
                    except ValueError as exc:
                        if getattr(exc, "http_status", None) != 404:
                            raise
                        rec = abra.reconcile_absent(root, c, rid)
                        need(
                            rec["kind"] == "verify"
                            and rec["payload_sha256"] == sha(data)
                        )
                        need(abra.send(root, rec, data, grade.quota(c)))
            rec, task, _ = old.run(root, "verify", meta, data)
            proof = archive.capture(root, rec, task)
            archive.validate(root, rec, task, proof)
        a, raw = grade.original(root, sample, proof, "verify")
        if expansion:
            # A completed task can still hold its sandbox while cleanup runs.
            import time

            for _ in range(120):
                status = abra.cli("status", rec["run_id"], "--json")
                need(
                    status["runId"] == rec["run_id"] and status["status"] == "COMPLETED"
                )
                state = (status.get("cleanup") or {}).get("state")
                if state == "completed":
                    break
                time.sleep(10)
            else:
                raise RuntimeError("control cleanup pending")
            if not (root / "cleanup.json").exists():
                freeze(
                    root / "cleanup.json",
                    dict(at=abra.now(), run=rec["run_id"], state=state),
                )
            need(read(root / "cleanup.json")["run"] == rec["run_id"])
        if expansion:
            need(a["receipt"].get("model_requests") == 0)
        result = check(a, raw)
        freeze(
            root / "result.json",
            dict(
                identity=proof["identity"],
                image=spec["image"],
                result=result,
                metrics={
                    k: a["receipt"].get(k)
                    for k in (
                        "memory_peak_bytes",
                        "oom_observed",
                        "model_requests",
                        "network",
                    )
                },
                timing=proof["timing"],
            ),
        )


def browse_replay(commit):
    from core import trajectories

    root = D / "alignment-eval"
    (sample,) = [
        s
        for s in ledger.manifest(root, G, historical=True)
        if s.dataset == "browsecomp"
    ]
    row = trajectories.scored(root, sample)
    spec = read(archive.material(root, sample) / "inputs/task_spec.json")
    for ctx in row["contexts"]:
        need([t.get("function", t)["name"] for t in ctx["tools"]] == ["search"])
    calls = {
        c["id"]: c["arguments"]
        for m in row["messages"]
        if m["role"] == "assistant"
        for c in m["content"]
        if c["type"] == "toolCall"
    }
    queries = []
    expected = []
    for m in row["messages"]:
        if m["role"] == "toolResult" and not m["isError"]:
            queries.append(calls[m["toolCallId"]])
            expected.append(json.loads(m["content"][0]["text"]))
    need(queries)
    program = b"""import json,bridge,hashlib
r=bridge.load()
all_hits=[]
long=short=0
for args in json.load(open('/tests/queries.json')):
    hits=[]
    for doc in r.searcher.search(args['query'],5):
        tokens=r.tokenizer.encode(doc['text'],add_special_tokens=False)
        if len(tokens)>512:
            long+=1
            snippet=r.tokenizer.decode(tokens[:512],skip_special_tokens=True)
        else:
            short+=1
            snippet=doc['text']
        hits.append(dict(docid=doc['docid'],score=doc['score'],snippet=snippet))
    all_hits.append(hits)
h=hashlib.sha256(json.dumps(all_hits,sort_keys=True).encode()).hexdigest()
json.dump(dict(long=long,short=short,sha256=h),open('/logs/check','w'))
"""
    data = {"queries.json": encoded(queries), "check.py": program}
    v = dict(
        command="PYTHONPATH=/app:/app/lib python3 /tests/check.py",
        files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
        outputs={"check": dict(path="/logs/check", required=True)},
    )

    def check(a, raw):
        proof = json.loads(raw["check"])
        need(
            proof["long"]
            and proof["sha256"] == sha(json.dumps(expected, sort_keys=True).encode())
        )
        return dict(**proof, queries=len(queries), source=row["identity"])

    control(
        commit,
        "browsecomp",
        "browse-replay-lucene",
        dict(
            image=spec["image"],
            cwd="/app",
            allow_internet=False,
            timeout_sec=1200,
            limits=spec["limits"],
            verify_user="root",
            verification=v,
        ),
        data,
        check,
    )


def science_python(commit):
    _, lock, _ = adapter("science_python")
    image = lock["image"]
    bridge = (G / "benchmarks/science_python/bridge.py").read_bytes()
    test = b"""import importlib.util,json,os,pathlib,shutil,subprocess,sys,tempfile
def call(path,code):
    return subprocess.check_output([sys.executable,path,"stateful_python_code_exec"],input=json.dumps(dict(code=code)).encode(),timeout=80).decode()
paths=[]
for _ in range(2):
    path=pathlib.Path(tempfile.mkdtemp())/"bridge.py"
    shutil.copyfile("/logs/bridge.py",path)
    subprocess.run([sys.executable,path,"init"],check=True)
    paths.append(path)
a,b=paths
assert call(a,"x=41; open('/tmp/once','a').write('a')").strip()=="1"
assert "ZeroDivisionError" in call(a,"x+=1; 1/0")
assert call(a,"print(x,open('/tmp/once').read())").strip()=="42 a"
assert "NameError" in call(b,"x")
print(json.dumps(dict(version=sys.version.split()[0],uid=os.getuid(),libraries={k:bool(importlib.util.find_spec(k)) for k in ('numpy','scipy','sympy','pandas')},persistent=True,isolated_namespaces=True)))
"""
    files = {"probe.py": test, "bridge.py": bridge}
    verify = dict(
        command="python3 /logs/probe.py >/logs/result",
        files={k: dict(path="/logs/" + k, sha256=sha(v)) for k, v in files.items()},
        outputs={"result": dict(path="/logs/result", required=True)},
    )
    spec = dict(
        image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
        cwd="/app",
        allow_internet=False,
        timeout_sec=240,
        limits=dict(cpu=2, memory_mib=8192),
        verification=verify,
    )

    def check(a, raw):
        need(a["receipt"]["network"] == "none" and a["receipt"]["command_exit"] == 0)
        return json.loads(raw["result"])

    control(commit, "science_python", "science-python-user", spec, files, check)


def coder(commit):
    import deepcoder as fixtures

    mod, lock, _ = adapter("deepcoder")
    program = (
        fixtures.runner.replace(b'if __name__ == "__main__":', b"if False:")
        + fixtures.probe.encode()
        + b"""
assert verdict([-1],1)['score']==0
check("primeintellect",[dict(input=[2],output=[2])],"def f(x):\\n while True: pass",0,"f")
"""
    )
    spec = mod.verification_env(None, None, None)
    command = """set -eu
python3 /tests/control.py >/logs/controls
grep '^CHECK=' /logs/controls >/logs/results
python3 -c 'import subprocess,sys; p=subprocess.run([sys.executable, "-c", "x=bytearray(2200*1024*1024)"]); print(p.returncode)' >/logs/memory
"""
    spec.update(
        timeout_sec=600,
        verification=dict(
            command=command,
            files={"control.py": dict(path="/tests/control.py", sha256=sha(program))},
            outputs={
                "results": dict(path="/logs/results", required=True),
                "memory": dict(path="/logs/memory", required=True),
            },
        ),
    )

    def check(a, raw):
        rows = [json.loads(x[6:]) for x in raw["results"].splitlines()]
        need(
            [r["score"] for r in rows] == [1, 1, 1, 0, 0, 0, 0]
            and rows[3]["passed"] == 15
            # The pinned TACO function path catches SIGALRM with runtime exceptions.
            and rows[-1]["results"] == [-3]
        )
        r = a["receipt"]
        need(
            r["network"] == "none"
            and r["memory_bytes"] == r["cgroup_limit_bytes"] == 2147483648
        )
        need(r["oom_observed"] and int(raw["memory"]) == -9)
        return dict(checks=rows, limit=r["cgroup_limit_bytes"], allocation_exit=-9)

    control(commit, "deepcoder", "rllm-cgroup", spec, {"control.py": program}, check)


def swe(commit, *languages, wanted=None, kinds=(True, False)):
    b = "swe_rebench"
    mod, lock, _ = adapter(b)
    publisher = mod.publisher(lock)
    for row in mod.selected(lock, wanted):
        if languages and row["split"] not in languages:
            continue
        cid = row["id"]
        image = mod.image(lock, cid)
        _, (files, base, ref) = next(mod.prepare(None, lock, {cid}))
        files.pop("instruction.md")
        post = base.pop("post_verify")
        source = mod.source(row, lock)
        for oracle in kinds:
            v = dict(post, files=dict(post["files"]))
            data = dict(files)
            if oracle:
                for path, text in publisher.solution_files(source).items():
                    key = Path(path).name
                    data[key] = text.encode()
                    v["files"][key] = dict(path="/tests/" + key, sha256=sha(data[key]))
                v["command"] = (
                    "mkdir -p /solution && cp /tests/gold.patch /solution/ && bash /tests/solve.sh && "
                    + v["command"]
                )
            spec = dict(
                base,
                timeout_sec=v.pop("timeout_sec"),
                verification=v,
                limits=dict(cpu=2, memory_mib=8192),
                image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
            )

            def check(a, raw):
                result = mod.grade(json.loads(ref), a, raw, src=None, lock=lock)
                need(result["score"] == int(oracle))
                return result

            name = (
                "swe-"
                + row["split"]
                + "-"
                + sha(cid.encode())[:12]
                + ("-oracle" if oracle else "-nop")
            )
            try:
                control(
                    commit, b, name, spec, data, check, expansion=wanted is not None
                )
            except Exception as exc:
                if wanted is not None:
                    raise
                print(
                    name,
                    type(exc).__name__,
                    [
                        (Path(x.filename).name, x.lineno)
                        for x in traceback.extract_tb(exc.__traceback__)[-4:]
                    ],
                    flush=True,
                )


def retry_oracle(index, reason):
    """Replay a diagnosed infrastructure failure once, preserving the first Run."""
    from round4 import COMMIT, harbor_rows

    h, b, row = list(harbor_rows())[index]
    need(
        b == "swe_rebench"
        and reason
        in {
            "toolchain_download_timeout",
            "loopback_shutdown_timeout",
            "publisher_network_test_timeout",
        }
    )
    sys.path.append(
        str(
            private
            / "data/venv/lib"
            / f"python{sys.version_info.major}.{sys.version_info.minor}"
            / "site-packages"
        )
    )
    cid = row["id"]
    key = sha(cid.encode())
    name = "swe-" + row["split"] + "-" + key[:12]
    root = D / "g1" / COMMIT[:12] / ("round4-" + name + "-oracle")
    sample = ledger.Sample(b, root.name, 1)
    (receipt,) = root.glob("runs/*/receipt.json")
    proof = read(receipt.parent / (root.name + ".archive.json"))
    cleanup = read(root / "cleanup.json")
    need(
        cleanup["state"] == "completed"
        and cleanup["run"] == proof["identity"]["run"] == receipt.parent.name
    )
    doc, raw = grade.original(root, sample, proof, "verify")
    need(doc["receipt"]["model_requests"] == 0)
    mod, lock, _ = adapter(b)
    _, (_, _, ref) = next(mod.prepare(None, lock, {cid}))

    def check(a, files):
        try:
            return mod.grade(json.loads(ref), a, files, src=None, lock=lock)
        except ValueError:
            return dict(score=None, label="insufficient_evidence")

    original = check(doc, raw)
    need(original["score"] != 1)
    folder = archive.inputs(root, sample, "verify", "dind")
    hashes = read(receipt)["inputs"][root.name]["files"]
    inputs = {k: (folder / k).read_bytes() for k in hashes}
    need({k: sha(v) for k, v in inputs.items()} == hashes)
    spec = json.loads(inputs.pop("task_spec.json"))
    need(inputs.pop("instruction.md") == b"Run the isolated publisher control.")
    retry = name + "-retry-oracle"
    dest = root.parent / ("round4-" + retry)
    freeze(
        dest / "recovery.json",
        dict(
            manifest_sha256=h,
            index=index,
            case_sha256=key,
            original=proof["identity"],
            archive_sha256=proof["archive_sha256"],
            original_result=original,
            reason=reason,
            only_spec_change="instance_id",
        ),
    )
    control(COMMIT, b, retry, spec, inputs, check, expansion=True)
    if read(dest / "result.json")["result"]["score"] == 1:
        swe(COMMIT, wanted={cid}, kinds=(False,))


def expansion_control(index):
    from round4 import COMMIT, harbor_rows

    _, b, row = list(harbor_rows())[index]
    cid = row["id"]
    mod, lock, _ = adapter(b)
    need(list(mod.selected(lock, {cid})) == [row])
    if b == "swe_rebench":
        # The cloud interpreter supplies the registry SDK. Reuse the pinned
        # data environment for the publisher parquet reader.
        sys.path.append(
            str(
                private
                / "data/venv/lib"
                / f"python{sys.version_info.major}.{sys.version_info.minor}"
                / "site-packages"
            )
        )
        return swe(COMMIT, wanted={cid})

    # Most TMax tasks lack a published solution. Keep unexpected baseline passes.
    image = mod.image(lock, cid)
    _, (files, base, _) = next(mod.prepare(None, lock, {cid}))
    files.pop("instruction.md")
    post = base.pop("post_verify")
    spec = dict(
        base,
        timeout_sec=post.pop("timeout_sec"),
        verification=post,
        limits=dict(cpu=2, memory_mib=8192),
        image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
    )

    def check(a, raw):
        return mod.grade({}, a, raw, src=None, lock=lock)

    control(
        COMMIT,
        b,
        "tmax-" + sha(cid.encode())[:12] + "-nop",
        spec,
        files,
        check,
        expansion=True,
    )


ISOLATION = r"""set -euo pipefail
export GIT_OPTIONAL_LOCKS=0 GIT_TERMINAL_PROMPT=0 GIT_NO_REPLACE_OBJECTS=1
umask 077
d=$(mktemp -d)
base=$(cat /logs/isolation-base)
git rev-parse --verify HEAD >"$d/head"
git cat-file -e "$base^{commit}"
git cat-file --batch-all-objects --batch-check='%(objectname) %(objecttype)' >"$d/all"
awk '$2=="blob"{print $1}' "$d/all" | LC_ALL=C sort -u >"$d/blobs"
git rev-list --objects --all --reflog | cut -d' ' -f1 | LC_ALL=C sort -u >"$d/reachable"
git rev-list --all --reflog --ancestry-path "^$base" >"$d/descendants"
git rev-list --all --reflog >"$d/commits"
all_commits=$(awk '$2=="commit"{n++}END{print n+0}' "$d/all")
orphan=$((all_commits - $(wc -l <"$d/commits")))
export LC_ALL=C GIT_LITERAL_PATHSPECS=1
awk '$2=="commit"{print $1}' "$d/all" | sort -u >"$d/allcommits"
sort -u "$d/commits" >"$d/refs"
comm -23 "$d/allcommits" "$d/refs" >"$d/extra"
lines() {
 awk '/^\+/ && !/^\+\+\+ / {sub(/^\+[[:space:]]*/, "");sub(/[[:space:]]+$/, "");if(length>=12 && /[a-zA-Z0-9_]/)print}' | sort -u
}
original=$(realpath "$(git rev-parse --git-path objects)")
mkdir "$d/objects"
export GIT_ALTERNATE_OBJECT_DIRECTORIES="$original" GIT_OBJECT_DIRECTORY="$d/objects" GIT_INDEX_FILE="$d/index"
printf 'head %s\ndescendants %s\norphan %s\nblobs %s\n' "$(cat "$d/head")" "$(wc -l <"$d/descendants")" "$orphan" "$(wc -l <"$d/blobs")" >"$d/result"
for kind in solution tests; do
 git read-tree "$base"
 if ! git apply --cached --whitespace=nowarn "/logs/isolation-$kind" 2>"$d/diagnostic"; then
   printf '%s_apply 0\n' "$kind" >>"$d/result"
   continue
 fi
 git diff --cached --raw --no-abbrev --no-renames "$base" >"$d/diff"
 awk '$5!="D" && $2!="160000" && $3!=$4{print $4}' "$d/diff" | LC_ALL=C sort -u >"$d/targets"
 LC_ALL=C comm -12 "$d/targets" "$d/blobs" >"$d/hits"
 LC_ALL=C comm -12 "$d/hits" "$d/reachable" >"$d/visible"
 mapfile -d '' -t paths < <(git diff --cached --name-only --no-renames -z "$base")
 test "${#paths[@]}" -gt 0
 git diff --cached --no-renames --no-ext-diff --no-textconv -U0 "$base" >"$d/gold"
 git log --stdin --all --reflog --full-history -m --no-renames --no-ext-diff --no-textconv --format='commit %H' -p -U0 -- "${paths[@]}" <"$d/extra" >"$d/history"
 git patch-id --stable <"$d/gold" | cut -d' ' -f1 >"$d/gold-id"
 git patch-id --stable <"$d/history" | cut -d' ' -f1 | sort -u >"$d/ids"
 # Discount lines already present on the same paths at the frozen baseline.
 git ls-tree -rz "$base" -- "${paths[@]}" >"$d/tree"
 while IFS= read -r -d '' entry; do
   read -r mode type oid path <<<"$entry"
   if [ "$type" = blob ]; then git cat-file blob "$oid"; printf '\n'; fi
 done <"$d/tree" >"$d/baseline"
 sed 's/^/+/' "$d/baseline" | lines >"$d/existing"
 lines <"$d/gold" >"$d/total"
 comm -23 "$d/total" "$d/existing" >"$d/added"
 lines <"$d/history" >"$d/other"
 comm -12 "$d/added" "$d/other" >"$d/overlap"
 printf '%s_patches %s\n%s_identical %s\n%s_added %s\n%s_overlap %s\n' "$kind" "$(wc -l <"$d/ids")" "$kind" "$(comm -12 "$d/gold-id" "$d/ids" | wc -l)" "$kind" "$(wc -l <"$d/added")" "$kind" "$(wc -l <"$d/overlap")" >>"$d/result"
 printf '%s_apply 1\n%s_targets %s\n%s_hits %s\n%s_visible %s\n' "$kind" "$kind" "$(wc -l <"$d/targets")" "$kind" "$(wc -l <"$d/hits")" "$kind" "$(wc -l <"$d/visible")" >>"$d/result"
done
present=0
for file in /solution/gold.patch /tests/test.patch; do
 if [ -s "$file" ];then present=$((present+1));fi
done
printf 'publisher_paths %s\n' "$present" >>"$d/result"
cp "$d/result" /logs/isolation-result
"""


# Refine ambiguous line overlap without collecting publisher text. A line
# already present elsewhere on the baseline contributes no new material.
DETAIL = r"""
 git ls-tree -r "$base" | awk '$2=="blob"{print $3}' | sort -u >"$d/base-objects"
 comm -12 "$d/base-objects" "$d/hits" >"$d/base-hits"
 git cat-file --batch-check='%(objectsize)' <"$d/hits" >"$d/sizes"
 printf '%s_baseline_hits %s\n%s_hit_bytes %s\n' "$kind" "$(wc -l <"$d/base-hits")" "$kind" "$(awk '{n+=$1}END{print n+0}' "$d/sizes")" >>"$d/result"
 : >"$d/same"
 : >"$d/identical-files"
 for path in "${paths[@]}"; do
   git diff --cached --no-renames --no-ext-diff --no-textconv -U0 "$base" -- "$path" >"$d/file"
   git log --stdin --all --reflog --full-history -m --no-renames --no-ext-diff --no-textconv --format='commit %H' -p -U0 -- "$path" <"$d/extra" >"$d/old"
   lines <"$d/file" >"$d/new-lines"
   lines <"$d/old" >"$d/old-lines"
   comm -12 "$d/new-lines" "$d/old-lines" >>"$d/same"
   git patch-id --stable <"$d/file" | cut -d' ' -f1 >"$d/new-id"
   git patch-id --stable <"$d/old" | cut -d' ' -f1 | sort -u >"$d/old-ids"
   comm -12 "$d/new-id" "$d/old-ids" >>"$d/identical-files"
 done
 sort -u "$d/same" >"$d/same-lines"
 comm -12 "$d/overlap" "$d/same-lines" >"$d/same-new"
 : >"$d/common"
 if [ -s "$d/overlap" ]; then
   git grep -I -h -F -f "$d/overlap" "$base" -- >"$d/base-lines" || test "$?" = 1
   sed 's/^/+/' "$d/base-lines" | lines >"$d/common"
 fi
 comm -23 "$d/overlap" "$d/common" >"$d/novel"
 printf '%s_file_matches %s\n%s_same_path %s\n%s_novel %s\n' "$kind" "$(wc -l <"$d/identical-files")" "$kind" "$(wc -l <"$d/same-new")" "$kind" "$(wc -l <"$d/novel")" >>"$d/result"
"""
ISOLATION_DETAIL = ISOLATION.replace("done\npresent=0", DETAIL + "done\npresent=0")


def isolation_rows():
    from round4 import harbor_rows
    from round4_sample import DEST

    rows = [(h, r) for h, b, r in harbor_rows() if b == "swe_rebench"]
    h = rows[0][0]
    wanted = {
        r["id"]
        for r in read(DEST)["rows"]
        if r["dataset"] == "swe_rebench" and r["reuse"]
    }
    mod, lock, _ = adapter("swe_rebench")
    rows.extend((h, r) for r in mod.selected(lock, wanted))
    need(len(rows) == 50 and len({r["id"] for _, r in rows}) == 50)
    return rows


def isolation_result(a, raw, base):
    need(a["receipt"]["network"] == "none" and a["receipt"]["command_exit"] == 0)
    result = dict(line.split() for line in raw["evidence"].decode().splitlines())
    base_matches = result.pop("head") == base
    counts = {k: int(v) for k, v in result.items()}
    full = any(
        counts.get(k + "_identical", 0) > 0
        or (
            counts.get(k + "_targets", 0) > 0
            and counts[k + "_targets"] == counts[k + "_hits"]
        )
        for k in ("solution", "tests")
    )
    clear = (
        base_matches
        and counts["blobs"] > 0
        and not counts["publisher_paths"]
        and all(
            counts[k + "_apply"]
            and counts[k + "_targets"] > 0
            and (not counts[k + "_hits"] or counts.get(k + "_hit_bytes") == 0)
            and (
                not counts[k + "_patches"]
                or (
                    counts[k + "_added"]
                    and not counts.get(k + "_novel", counts[k + "_overlap"])
                    and not counts.get(k + "_file_matches", 0)
                )
            )
            for k in ("solution", "tests")
        )
    )
    return dict(
        verdict="leak" if full else "pass" if clear else "unresolved",
        base_matches=base_matches,
        **counts,
    )


def isolation(index, *, detail=False, round_name="round4"):
    from round4 import COMMIT, harbor_rows

    sys.path.append(
        str(
            private
            / "data/venv/lib"
            / f"python{sys.version_info.major}.{sys.version_info.minor}"
            / "site-packages"
        )
    )
    if round_name == "round4":
        h, row = isolation_rows()[index]
    elif round_name == "round5" and 0 <= index < 50:
        h, group, row = list(harbor_rows(round_name))[index]
        need(group == "swe_rebench")
    else:
        raise ValueError("unknown isolation sample")
    b = "swe_rebench"
    cid = row["id"]
    key = sha(cid.encode())
    mod, lock, _ = adapter(b)
    image = mod.image(lock, cid)
    src = mod.source(row, lock)
    path = D / "checks" / round_name / "isolation" / (key + ".json")
    if round_name == "round5":
        binding = read(D / "runtime/mirror" / round_name / key / "bound.json")
        need(binding["manifest_sha256"] == h and binding["image"] == image and binding["case_sha256"] == key)
    probe = ISOLATION_DETAIL if detail else ISOLATION
    if detail and any(read(path).get(k + "_added") == 0 for k in ("solution", "tests")):
        # Short changes need comparison without the first pass length filter.
        probe = probe.replace("length>=12", "length>=1")
    files = {
        "probe.sh": probe.encode(),
        "base": src["base_commit"].encode(),
        "solution": src["patch"].encode(),
        "tests": src["test_patch"].encode(),
    }
    verification = dict(
        command="bash /logs/isolation-probe.sh",
        files={
            k: dict(path="/logs/isolation-" + k, sha256=sha(v))
            for k, v in files.items()
        },
        outputs={"evidence": dict(path="/logs/isolation-result", required=True)},
    )
    _, (_, task, _) = next(mod.prepare(None, lock, {cid}))
    spec = dict(
        image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
        cwd=task["cwd"],
        allow_internet=False,
        timeout_sec=600,
        limits=dict(cpu=2, memory_mib=8192),
        verification=verification,
    )

    def check(a, raw):
        return isolation_result(a, raw, src["base_commit"])

    if detail:
        previous = read(path)
        need(
            previous["verdict"] == "unresolved"
            and previous["case_sha256"] == key
            and previous["image_digest"] == image["digest"]
            and previous["manifest_sha256"] == h
        )
    name = "isolation-" + key[:12] + ("-detail" if detail else "-history")
    control(COMMIT, b, name, spec, files, check, expansion=True, round_name=round_name)
    root = D / "g1" / COMMIT[:12] / (round_name + "-" + name)
    result = read(root / "result.json")
    evidence = dict(
        index=index,
        case_sha256=key,
        image_digest=image["digest"],
        run=result["identity"]["run"],
        identity=result["identity"],
        manifest_sha256=h,
        commit=COMMIT,
        probe_sha256=sha(files["probe.sh"]),
        result_sha256=sha((root / "result.json").read_bytes()),
        **result["result"],
    )
    if detail:
        historical = D / "checks" / round_name / "isolation-history" / (key + ".json")
        freeze(historical, previous)
        evidence["previous_run"] = previous["run"]
        evidence["previous_sha256"] = sha(historical.read_bytes())
        write(path, encoded(evidence), replace=True)
    else:
        freeze(path, evidence)
    print(index, evidence["verdict"], flush=True)


def isolation_queue(slots=5):
    import time
    from round4 import COMMIT

    need(1 <= slots <= 6)
    rows = isolation_rows()
    order = [22, *range(45, 50), *(i for i in range(45) if i != 22)]
    root = D / "g1" / COMMIT[:12]
    dest = D / "checks/round4/isolation"
    children = {}
    attempted = set()
    with ledger.locked(dest):
        while True:
            for key, p in list(children.items()):
                if p.poll() is not None:
                    print(key, "exit", p.returncode, flush=True)
                    del children[key]
            held = {
                p.parents[2].name.split("-")[-2]
                for p in root.glob("round4-isolation-*/runs/*/receipt.json")
                if not (p.parents[2] / "cleanup.json").exists()
            }
            busy = set(children) | held
            pending = False
            cases = adapter("swe_rebench")[1]["cases"]
            for i in order:
                key = sha(rows[i][1]["id"].encode())
                if i in attempted or (dest / (key + ".json")).exists():
                    continue
                pending = True
                if key not in cases or (key[:12] not in busy and len(busy) >= slots):
                    continue
                children[key[:12]] = subprocess.Popen(
                    [sys.executable, "-B", __file__, "round4-isolation", str(i)]
                )
                attempted.add(i)
                busy.add(key[:12])
            if not pending and not children:
                return
            time.sleep(12)


def isolation_findings(e):
    findings = []
    if not e["base_matches"]:
        findings.append("base_mismatch")
    if e["publisher_paths"]:
        findings.append("publisher_file_present")
    for kind in ("solution", "tests"):
        values = {
            k.removeprefix(kind + "_"): v
            for k, v in e.items()
            if k.startswith(kind + "_")
        }

        def mark(reason):
            findings.append(kind + "_" + reason)

        if not values["apply"]:
            mark("cannot_reconstruct")
            continue
        if not values["targets"]:
            mark("no_changed_blob")
        elif values["targets"] == values["hits"]:
            mark("all_changed_blobs_present")
        elif values["hits"]:
            mark(
                "partial_baseline_blob_match"
                if values.get("baseline_hits") == values["hits"]
                else "partial_blob_match"
            )
        if values.get("identical"):
            mark("identical_patch")
        if values.get("file_matches"):
            mark("identical_file_patch")
        if values.get("patches") and not values.get("added"):
            mark("no_distinctive_added_lines")
        if values.get("novel", values.get("overlap")):
            mark(
                "same_path_line_overlap"
                if values.get("same_path")
                else "cross_path_line_overlap"
                if "same_path" in values
                else "historical_line_overlap"
            )
    return findings or ["no_match_in_checked_material"]


def isolation_summary():
    from collections import Counter
    from round4 import COMMIT

    base = D / "g1" / COMMIT[:12]
    dest = D / "checks/round4"
    rows = isolation_rows()
    mod, lock, _ = adapter("swe_rebench")
    records, totals, runs = [], {"new": Counter(), "reuse": Counter()}, set()
    for index, (h, row) in enumerate(rows):
        key = sha(row["id"].encode())
        evidence = read(dest / "isolation" / (key + ".json"))
        digest = mod.image(lock, row["id"])["digest"]
        need(
            evidence["index"] == index
            and evidence["case_sha256"] == key
            and evidence["image_digest"] == digest
            and evidence["manifest_sha256"] == h
            and evidence["commit"] == COMMIT
        )
        attempts = []
        for root in sorted(base.glob("round4-isolation-" + key[:12] + "-*")):
            result = read(root / "result.json")
            run = result["identity"]["run"]
            cleanup = read(root / "cleanup.json")
            need(
                run not in runs
                and cleanup["run"] == run
                and cleanup["state"] == "completed"
                and result["metrics"]["model_requests"] == 0
                and result["image"].endswith("@" + digest)
            )
            receipt = read(root / "runs" / run / "receipt.json")
            archive_doc = read(root / "runs" / run / (root.name + ".archive.json"))
            need(
                receipt["run_id"] == run
                and archive_doc["identity"] == result["identity"]
            )
            sample = ledger.Sample("swe_rebench", root.name, 1)
            doc, _ = grade.original(root, sample, archive_doc, "verify")
            need(
                doc["receipt"]["network"] == "none"
                and doc["receipt"]["command_exit"] == 0
                and doc["receipt"]["model_requests"] == 0
            )
            runs.add(run)
            if run == evidence["run"]:
                need(
                    receipt["inputs"][root.name]["files"]["probe.sh"]
                    == evidence["probe_sha256"]
                )
                need(
                    evidence["result_sha256"]
                    == sha((root / "result.json").read_bytes())
                )
                need(all(evidence[k] == v for k, v in result["result"].items()))
            attempts.append(
                dict(
                    run=run,
                    path=str(root.relative_to(D)),
                    released=True,
                    model_requests=0,
                )
            )
        need(evidence["run"] in {x["run"] for x in attempts})
        group = "new" if index < 45 else "reuse"
        totals[group][evidence["verdict"]] += 1
        records.append(
            dict(
                group=group,
                attempts=attempts,
                findings=isolation_findings(evidence),
                **evidence,
            )
        )
    at = abra.now()
    path = dest / ("isolation-" + at.replace(":", "-") + ".json")
    freeze(
        path,
        dict(
            at=at,
            manifest_sha256=h,
            commit=COMMIT,
            totals=totals,
            scope="Offline image only. Git objects, history on publisher paths, known patch locations. No claim about network access or use by an agent.",
            runs=len(runs),
            rows=records,
        ),
    )
    print(path.name, totals, len(runs))


def control_summary():
    """Join the frozen cases, image receipts and immutable no-model controls."""
    from collections import Counter
    from round4 import COMMIT, calibrated, harbor_rows

    records = []
    totals = {b: Counter() for b in ("swe_rebench", "tmax")}
    base = D / "g1" / COMMIT[:12]
    runs = set()
    for i, (h, b, r) in enumerate(harbor_rows()):
        key = sha(r["id"].encode())
        image = adapter(b)[1]["cases"].get(key, {}).get("image")
        passed = calibrated(b, r["id"], r["split"], require_isolation=False)
        row = dict(
            index=i, dataset=b, case_sha256=key, image=image, passed=passed, controls=[]
        )
        records.append(row)
        t = totals[b]
        t["planned"] += 1
        t["bound"] += int(bool(image))
        t["passed"] += int(passed)
        if image:
            folder = D / "runtime/mirror" / image["repo"].split("/")[-1]
            (published,) = folder.glob(
                ("*/" if b == "tmax" else "") + image["tag"] + "/published.json"
            )
            need(read(published)["digest"] == image["digest"])
            row["published"] = str(published.relative_to(D))
            folder = D / "runtime/mirror/round4" / key
            bound = read(folder / "bound.json")
            pin = read(folder / "source.json")
            upstream = read(D / "runtime" / pin["record"])[pin["offset"]]
            for obj in (pin, bound, upstream):
                need(obj["manifest_sha256"] == h and obj["case_sha256"] == key)
            need(bound["image"] == image and bound["index"] == pin["index"] == i)
            source = "sha256:" + pin["manifest"]
            need(upstream["dev"]["manifest"]["sha256"] == pin["manifest"])
            if b == "tmax":
                need(read(published.parent / "receipt.json")["base"] == source)
                need(
                    read(published.parent.parent / "published.json")["digest"] == source
                )
            else:
                need(source == image["digest"])
            row["source_digest"] = source
            row["binding"] = str((folder / "bound.json").relative_to(D))
        for root in sorted(base.glob("round4-*-" + key[:12] + "-*")):
            if root.name.startswith("round4-isolation-"):
                continue
            for p in root.glob("runs/*/receipt.json"):
                rid = read(p)["run_id"]
                need(rid not in runs and rid == p.parent.name)
                runs.add(rid)
                t["runs"] += 1
                cleaned = root / "cleanup.json"
                released = (
                    cleaned.exists()
                    and read(cleaned)["run"] == rid
                    and read(cleaned)["state"] == "completed"
                )
                t["cleanup_confirmed"] += int(released)
                control = dict(
                    path=str(root.relative_to(D)), run=rid, released=released
                )
                row["controls"].append(control)
                proof = p.parent / (root.name + ".archive.json")
                if proof.exists():
                    a = read(proof)
                    need(a["identity"]["run"] == rid)
                    control.update(
                        identity=a["identity"],
                        timing=a["timing"],
                        archive_sha256=a["archive_sha256"],
                    )
                    sample = ledger.Sample(b, root.name, 1)
                    doc, raw = grade.original(root, sample, a, "verify")
                    if b == "swe_rebench" and "report.json" in raw:
                        report = json.loads(raw["report.json"])
                        log = raw.get("test_output.log", b"").lower()
                        tests = json.loads(raw.get("test_results.json", b"{}"))
                        control["publisher"] = dict(
                            resolved=report.get("resolved"),
                            parsed_counts=report.get("parsed_counts"),
                            targets={
                                k: dict(
                                    total=len(report[k]),
                                    passed=sum(v is True for v in report[k].values()),
                                    explicitly_failed=len(
                                        set(report[k]).intersection(
                                            tests.get("FAILED", [])
                                        )
                                    ),
                                )
                                for k in ("fail_to_pass", "pass_to_pass")
                                if k in report
                            },
                            diagnostic_counts={
                                term: log.count(term.encode())
                                for term in (
                                    "socket hang up",
                                    "timedout",
                                    "timeout!",
                                    "could not download",
                                    "panic:",
                                    "timed out",
                                )
                                if term.encode() in log
                            },
                        )
                    need(doc["receipt"].get("model_requests") == 0)
                    if (
                        b == "swe_rebench"
                        and "report.json" in raw
                        and report.get("log_parser") == "parse_log_cargo"
                        and not sum(report.get("parsed_counts", {}).values())
                    ):
                        import re

                        inputs = archive.inputs(root, sample, "verify", "dind")
                        limits = []
                        for name, expected in read(p)["inputs"][root.name][
                            "files"
                        ].items():
                            if not name.startswith("test-"):
                                continue
                            script = (inputs / name).read_bytes()
                            need(sha(script) == expected)
                            limits.extend(
                                int(x)
                                for x in re.findall(rb"timeout -k \d+ (\d+)", script)
                            )
                        control["cargo_diagnostics"] = dict(
                            publisher_timeout_seconds=limits,
                            outer_timeout_seconds=doc["receipt"]["timeout_sec"],
                            command_exit=doc["receipt"]["command_exit"],
                            oom_observed=doc["receipt"]["oom_observed"],
                            downloaded=len(re.findall(rb"(?m)^ +downloaded ", log)),
                            compiling=len(re.findall(rb"(?m)^ +compiling ", log)),
                            test_starts=len(re.findall(rb"running [0-9]+ tests", log)),
                            compile_errors=len(
                                re.findall(rb"(?m)^error(?:\[e\d+\])?:", log)
                            ),
                            network_errors=len(
                                re.findall(
                                    rb"network error|timed out|retries remaining", log
                                )
                            ),
                        )
                    control["model_requests"] = 0
                    t["verified_zero_requests"] += 1
                if (root / "result.json").exists():
                    result = read(root / "result.json")
                    need(
                        result["identity"]["run"] == rid
                        and result["image"].endswith("@" + image["digest"])
                    )
                    control["result"] = result["result"]
                if (root / "recovery.json").exists():
                    control["recovery"] = read(root / "recovery.json")
    need(len(records) == 94)
    at = abra.now()
    path = D / "checks/round4" / ("controls-" + at.replace(":", "-") + ".json")
    freeze(
        path, dict(at=at, manifest_sha256=h, commit=COMMIT, totals=totals, rows=records)
    )
    print(path.name, totals)


def expansion_queue(slots=4):
    """Run independent controls, counting unconfirmed or unreleased runs."""
    import time
    from round4 import COMMIT, calibrated, harbor_rows

    need(1 <= slots <= 10)
    rows = list(harbor_rows())
    root = D / "g1" / COMMIT[:12]
    evidence = D / "runtime/mirror/round4"
    children = {}
    attempted = set()
    with ledger.locked(evidence / "controls"):
        while True:
            for i, proc in list(children.items()):
                code = proc.poll()
                if code is None:
                    continue
                h, b, r = rows[i]
                key = sha(r["id"].encode())
                passed = calibrated(b, r["id"], r["split"], require_isolation=False)
                at = abra.now()
                freeze(
                    evidence / key / ("control-" + at.replace(":", "-") + ".json"),
                    dict(
                        at=at,
                        index=i,
                        manifest_sha256=h,
                        case_sha256=key,
                        exit=code,
                        passed=passed,
                    ),
                )
                print(i, "ready" if passed else "audit", flush=True)
                del children[i]

            held = set()
            for p in root.glob("round4-*/runs/*/receipt.json"):
                if not (p.parents[2] / "cleanup.json").exists():
                    held.add(p.parents[2].name.split("-")[-2])
            busy = held | {sha(rows[i][2]["id"].encode())[:12] for i in children}
            pending = False
            for i, (_, b, r) in enumerate(rows):
                key = sha(r["id"].encode())
                if i in attempted or calibrated(
                    b, r["id"], r["split"], require_isolation=False
                ):
                    continue
                pending = True
                if key[:12] not in busy and len(busy) >= slots:
                    continue
                if key not in adapter(b)[1]["cases"]:
                    continue
                children[i] = subprocess.Popen(
                    [sys.executable, "-B", __file__, "round4", str(i)]
                )
                attempted.add(i)
                busy.add(key[:12])
            if not pending and not children:
                return
            time.sleep(15)


def tmax(commit):
    b = "tmax"
    mod, lock, _ = adapter(b)
    lock.pop("accepted_sha256", None)
    for case in lock["cases"].values():
        case.pop("control_only", None)
    (row,) = [
        r
        for r in mod.selected(lock, None)
        if sha(r["id"].encode()).startswith("61ab8f04")
    ]
    image = mod.image(lock, row["id"])
    _, (files, base, ref) = next(mod.prepare(None, lock, {row["id"]}))
    files.pop("instruction.md")
    post = base.pop("post_verify")
    for oracle in (True, False):
        v = dict(post)
        if oracle:
            # Only the isolated positive fixture receives the executable reference.
            v["command"] = (
                "install -m 755 /tests/oracle.sh /home/user/process_node.sh && "
                + v["command"]
            )
        spec = dict(
            base,
            timeout_sec=v.pop("timeout_sec"),
            verification=v,
            limits=dict(cpu=1, memory_mib=2048),
            image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
        )

        def check(a, raw):
            result = mod.grade(json.loads(ref), a, raw, src=None, lock=lock)
            need(result["score"] == int(oracle))
            return result

        control(
            commit,
            b,
            "tmax-61ab8f04-" + ("oracle" if oracle else "nop"),
            spec,
            files,
            check,
        )


def lifecycle(commit, timed):
    name = "round3-near-timeout" if timed else "round3-minimal-shell"
    root = D / "g1" / commit[:12] / name
    with ledger.locked(root):
        old.c = c = dict(
            ready(commit),
            service="deepseek-v41-flash-v6-four",
            quota="deepseek-v41-flash-v6-four",
        )
        clear = gate(c)
        schedule = read(G / "configs/schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        image = read(D / "runtime/controls/omni-terminal-985bed39e844/contract.json")[
            "image"
        ]
        kind = "answer" if timed else "verify"
        prompt = (
            b"Use bash exactly once to run: date +%s >/tmp/start; sleep 45; echo ready >/tmp/marker. Then reply OK."
            if timed
            else b"Check shell-only archive."
        )
        spec = dict(
            mode="solve" if timed else "verify",
            execution_env="dind",
            allow_internet=False,
            instance_id=name,
            cwd="/tmp",
            tools=["bash"] if timed else [],
            artifact_mode="final_message",
            timeout_sec=65,
            limits=dict(cpu=2, memory_mib=8192),
            image=image,
            prompt_sha256=sha(prompt),
            verify_user="root",
        )
        command = "! command -v python3 && printf 1 >/logs/control"
        verify = dict(
            files={}, outputs={"control": dict(path="/logs/control", required=True)}
        )
        if timed:
            command = 'test "$(cat /tmp/marker)" = ready && sleep 35 && echo $(( $(date +%s) - $(cat /tmp/start) )) >/logs/control'
            spec["post_verify"] = dict(verify, command=command, timeout_sec=90)
        else:
            spec["verification"] = dict(verify, command=command)
        sample = ledger.Sample("deepswe", name, 1)
        dest = archive.inputs(root, sample, kind, "dind")
        files = {"instruction.md": prompt, "task_spec.json": encoded(spec)}
        for k, v in files.items():
            write(dest / k, v)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {
            name: dict(sample=vars(sample), files=hashes, backend="dind", clear=clear)
        }
        data = abra.payload(
            c,
            schedule,
            clear,
            sample.dataset,
            "dind",
            {name: (dest, hashes)},
            not timed,
        )
        rec, task, _ = old.run(root, kind, meta, data)
        proof = archive.capture(root, rec, task)
        archive.validate(root, rec, task, proof)
        a, raw = grade.original(root, sample, proof, kind)
        value = int(raw["control"])
        need(value > spec["timeout_sec"] if timed else value == 1)
        freeze(
            root / "result.json",
            dict(
                identity=proof["identity"],
                image=image,
                control=value,
                episode=json.loads(data)["episodeTimeoutS"],
                passed=True,
            ),
        )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] == "layer":
            logs_layer()
        elif sys.argv[1] == "browse-replay":
            browse_replay(sys.argv[2])
        elif sys.argv[1] == "science-python":
            science_python(sys.argv[2])
        elif sys.argv[1] == "coder":
            coder(sys.argv[2])
        elif sys.argv[1] == "round4-isolation-queue":
            isolation_queue(*map(int, sys.argv[2:]))
        elif sys.argv[1] == "round4-isolation-detail":
            isolation(int(sys.argv[2]), detail=True)
        elif sys.argv[1] in ("round4-isolation", "round5-isolation"):
            isolation(int(sys.argv[2]), round_name=sys.argv[1].split("-")[0])
        elif sys.argv[1] == "round4-retry-oracle":
            retry_oracle(int(sys.argv[2]), sys.argv[3])
        elif sys.argv[1] == "round4-isolation-summary":
            isolation_summary()
        elif sys.argv[1] == "round4-summary":
            control_summary()
        elif sys.argv[1] == "round4-queue":
            expansion_queue(*map(int, sys.argv[2:]))
        elif sys.argv[1] == "round4":
            expansion_control(int(sys.argv[2]))
        elif sys.argv[1] == "tmax":
            tmax(sys.argv[2])
        elif sys.argv[1] == "swe":
            swe(*sys.argv[2:])
        elif sys.argv[1] == "lifecycle":
            for timed in (False, True):
                lifecycle(sys.argv[2], timed)
        else:
            commit, b = sys.argv[1:]
            run(
                commit,
                b,
                workplace
                if b == "workplace"
                else __import__("dr_search" if b == "dr_tulu2" else "search").probe,
            )
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-7:]
            ],
        )
        sys.exit(1)
