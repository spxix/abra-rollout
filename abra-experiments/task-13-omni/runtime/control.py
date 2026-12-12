"""Run one model-free identity, isolation and disk control per pinned representative."""

import json, os, sys, shlex, tarfile, tomllib, traceback
from pathlib import Path
from registry import D, PRIVATE, RAW, sha

sys.path.insert(0, str(D.parent))
import live
from check import abra, ledger, G, T, freeze, read, encoded, grade
from core.files import write
from core import archive

sys.path.insert(0, str(T.parent / "task-11-general-eval-refactor"))
import calibrate as old

commit = "4cd91b38db1eaabab9f12d7c537ebd99ed0a49e2"
need = abra.require


def declaration(group, ref):
    if group == "terminal":
        for p in sorted(
            (RAW / "harborframework/terminal-bench-2.1").rglob("task.toml")
        ):
            if tomllib.loads(p.read_text())["environment"]["docker_image"] == ref:
                return p.read_bytes()
        raise ValueError("missing declaration")
    if group == "ultra-hard":
        for line in (RAW / "harness-hub/UltraTerminal/data/hard.jsonl").open():
            row = json.loads(line)
            if row["docker_image"] == ref and row["training_admissible"] is True:
                p = PRIVATE / "data/ultra" / (row["task_id"] + ".tar")
                with tarfile.open(p) as archive:
                    return archive.extractfile("task.toml").read()
        raise ValueError("missing declaration")
    return None


PROBE = r"""set -eu
bool(){ if "$@"; then printf true; else printf false; fi; }
printf '{"uid":%s,"cwd_writable":%s,"workspace":%s,"docker_socket":%s,' "$(id -u)" "$(bool test -w .)" "$(bool test -e /workspace)" "$(bool test -S /var/run/dind-service/dind-service.sock)"
printf '"pypi":%s,' "$(bool timeout 6 bash -c 'exec 3<>/dev/tcp/pypi.org/443' 2>/dev/null)"
if command -v setpriv >/dev/null; then
  printf '"unprivileged_cwd_writable":%s,' "$(bool setpriv --reuid=65534 --regid=65534 --clear-groups test -w .)"
fi
printf '"tools":{'
sep=
for tool in bash sh python3 git sha256sum stat timeout; do
  printf '%s"%s":' "$sep" "$tool"
  sep=,
  if p=$(command -v "$tool"); then
    parent=$(dirname "$(realpath "$p")")
    if f=$(mktemp "$parent/.abra-control.XXXXXXXX"); then rm -- "$f"; writable=true; else writable=false; fi
    printf '{"writable":%s,"can_create_sibling":%s}' "$(bool test -w "$p")" "$writable"
  else
    printf null
  fi
done
printf '}}\n'
"""


def run(record, index):
    item = read(record)[index]
    group, ref = read(PRIVATE / "runtime" / record.name.removeprefix("registry-"))[
        index
    ]
    m = "sha256:" + item["dev"]["manifest"]["sha256"]
    source = ref if "." in ref.split("/")[0] else "docker.io/" + ref
    need(group == item["group"] and sha(source.encode()) == item["source_sha256"])
    repo = {"terminal": "terminal-bench-2.1", "ultra-hard": "ultraterminal"}.get(
        group, "swe-smith"
    )
    path = D / "mirror" / repo / ("sha-" + m[7:31])
    need(read(path / "published.json")["digest"] == m)
    raw = declaration(group, ref)
    internet = (
        tomllib.loads(raw.decode())["environment"].get("allow_internet", False)
        if raw
        else False
    )
    need(type(internet) is bool)
    name = "omni-" + group.lower() + "-" + m[7:19]
    root = D / "controls" / name
    old.c = c = dict(
        live.ready(commit), resources=dict(cpuMillis=4000, memoryMiB=16384)
    )
    with ledger.locked(root):
        if (root / "result.json").exists():
            return
        clear = live.gate(c)
        schedule = read(G / "configs/schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", schedule)
        cmd = "bash -c " + shlex.quote(PROBE) + " >/logs/probe.json"
        instruction = b"Run only the offline environment control."
        spec = dict(
            mode="verify",
            execution_env="dind",
            instance_id=name,
            cwd=item["dev"]["cwd"],
            tools=[],
            artifact_mode="final_message",
            timeout_sec=180,
            allow_internet=internet,
            limits=dict(cpu=4, memory_mib=12288),
            image=old.api.REGISTRY + "/spx-sandbox/" + repo + "@" + m,
            prompt_sha256=sha(instruction),
            verification=dict(
                command=cmd,
                files={},
                outputs={"probe.json": dict(path="/logs/probe.json", required=True)},
            ),
        )
        freeze(
            root / "contract.json",
            dict(
                group=group,
                source=item["source_sha256"],
                task_toml=sha(raw) if raw else None,
                network=internet,
                image=spec["image"],
                script=sha(Path(__file__).read_bytes()),
                model_requests=0,
            ),
        )
        # Reuse the existing DinD verification transport. Never feed this synthetic control into benchmark scoring.
        s = ledger.Sample("deepswe", name, 1)
        dest = archive.packet(root, s, "verify") / "inputs"
        files = {"instruction.md": instruction, "task_spec.json": encoded(spec)}
        for k, v in files.items():
            write(dest / k, v)
        hashes = {k: sha(v) for k, v in files.items()}
        meta = {name: dict(sample=vars(s), files=hashes, backend="dind", clear=clear)}
        payload = abra.payload(
            c, schedule, clear, s.dataset, "dind", {name: (dest, hashes)}, True
        )
        rec, task, _ = old.run(root, "verify", meta, payload)
        proof = archive.capture(root, rec, task)
        a, files = grade.original(root, s, proof, "verify")
        r = a["receipt"]
        try:
            archive.validate(root, rec, task, proof)
        except Exception as e:
            freeze(
                root / "audit-failed.json",
                dict(
                    identity=proof["identity"],
                    error=type(e).__name__,
                    probe=json.loads(files["probe.json"]),
                    metrics={
                        k: r.get(k)
                        for k in (
                            "sandbox_id",
                            "kill_ok",
                            "archive_verified",
                            "quiesced",
                            "export_error",
                            "image_cwd",
                            "network",
                            "guest_disk_free_bytes",
                            "memory_peak_bytes",
                            "model_requests",
                        )
                    },
                ),
            )
            raise
        need(
            r["image_cwd"] == spec["cwd"]
            and r["network"] == ("host" if internet else "none")
            and not r.get("oom_observed")
        )
        metrics = {
            k: r.get(k)
            for k in (
                "sandbox_id",
                "kill_ok",
                "model_requests",
                "image_user",
                "network",
                "guest_disk_free_bytes",
                "memory_peak_bytes",
                "sampled_memory_bytes",
                "oom_observed",
            )
        }
        freeze(
            root / "result.json",
            dict(
                identity=proof["identity"],
                metrics=metrics,
                probe=json.loads(files["probe.json"]),
            ),
        )
        print(name, "verified", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        run(Path(sys.argv[1]), int(sys.argv[2]))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
