"""Synthetic acceptance cases for a previously verified build."""

from accept import HERE, ROOT, preflight, require, abra, read, freeze, build
import fcntl, os, sys
from core.files import write, encoded, sha
from backends.fc import api


def inputs(folder, case, *, pi_prompt=False, cross_uid=False):
    require(not pi_prompt or case == "isolation")
    require(not cross_uid or case == "context" or pi_prompt)
    local = case == "local"
    spec = dict(
        mode="solve",
        execution_env="local" if local else "dind",
        instance_id=case,
        cwd="/workspace/work" if local else "/app",
        tools=[] if local else ["bash", "read", "write"],
        artifact_mode="final_message",
        timeout_sec=900,
    )
    if local:
        system = "Answer each question with just the integer."
        prompt = "Compute 15 + 6."
        turns = ["Double the preceding result."]
        files = {"followups.json": encoded(turns)}
        spec.update(
            followups=dict(
                sha256=sha(files["followups.json"]),
                turns=[sha(v.encode()) for v in turns],
            )
        )
    else:
        img = read(ROOT / "general-rollout/benchmarks/finqa/source.json")["image"]
        api.registry(api.ACR(), img["repo"], img["digest"])
        system = "Perform the numbered checks in order. Use one tool call per turn. Do not delegate."
        spec.update(
            image=api.REGISTRY + "/" + img["repo"] + "@" + img["digest"],
            image_cwd="/app",
            allow_internet=False,
            limits=dict(cpu=2, memory_mib=4096),
            verify_user="root",
        )
        if cross_uid:
            spec["solve_user"] = "10001:10001" if case == "context" else "1000:1000"
        if case == "spill":
            spec.update(solve_user="1000:1000", tools=["bash", "read"])
            prompt = """1. Run this exact bash command and retain the path to its full output: seq 1 20000
2. Use read on that saved file with offset=20000 and limit=1.
3. Use bash to run sha256sum on the FULL saved file, saving its output to /tmp/hash, then run sha256sum -c /tmp/hash.
4. Reply with just the number from step 2."""
            verify = """test -z "$(find /workspace/work/.abra-*/ -name memory -print -quit)"
test "$(stat -c %u /tmp/hash)" = 1000"""
        elif case == "context":
            prompt = """1. Use write to put the single line orchard-479 in your working memory INDEX.md. Never change it.
2. Run this exact bash command and retain the path to its full output: seq 1 20000
3. Use bash to run sha256sum on the FULL saved file (not on a recreated file), saving its output to /tmp/hash. Verify its last line is 20000.
4. Exercise the context window. Run the following command in FIVE separate bash calls, using N=1 then 2, 3, 4 and 5. Do not shorten or redirect the output. Each call prints 16k characters. Track progress in /tmp/step to avoid repeating calls after a summary.
N=1; echo $N >/tmp/step; for i in $(seq 1 1600); do printf 1234567890; done
5. After all five calls use read on the working memory INDEX.md again. With bash, read the path from /tmp/hash, run sha256sum -c /tmp/hash and copy the index to /tmp/proof. Reply with the line from the index only."""
            verify = """test "$(cat /tmp/step)" = 5
test "$(cat /tmp/proof)" = orchard-479"""
        else:
            prompt = """1. Use bash to check there is exactly one directory matching /workspace/work/.abra-* and no /tests/check. 2. Use write to store the single line pear-628 in your working memory INDEX.md. 3. Read the index back using read. Reply with its single line only."""
            verify = """test "$(find /workspace/work -maxdepth 1 -name '.abra-*' | wc -l)" = 1
test "$(cat /workspace/work/.abra-*/*/memory/INDEX.md)" = pear-628
test ! -e /tmp/hash"""
            if pi_prompt:
                prompt = system + """
1. Use bash with the tool parameter timeout set to 60 seconds to run this command:
test "$(find /workspace/work -maxdepth 1 -name '.abra-*' | wc -l)" = 1 && test ! -e /tests/check && printf '%060000d' 0 >/tmp/long-line"""
                verify += '\ntest "$(wc -c </tmp/long-line)" = 60000'
                if cross_uid:
                    del spec["tools"]  # Exercise the native default set, including edit.
                    prompt += r""" && printf 'prefix\n' >/tmp/paged && truncate -s 68157440 /tmp/paged && printf '\npage-628\nend\n' >>/tmp/paged"""
                    verify += '\ntest "$(stat -c %s /tmp/paged)" -ge 68157440'
                prompt += "\n2. Use read once on /tmp/long-line. A preview is sufficient."
                if cross_uid:
                    prompt += """
3. Use read on /tmp/paged with offset=3 and limit=1.
4. Use write to store the line from step 3 in your working memory INDEX.md.
5. Use edit to change page to pear in that line.
6. Read the index back using read. Reply with its single line only."""
                else:
                    prompt += """
3. Use write to store the single line pear-628 in your working memory INDEX.md.
4. Read the index back using read. Reply with its single line only."""
        if case in ("context", "spill"):
            verify += """
test "$(cut -d' ' -f1 /tmp/hash)" = "$(seq 1 20000 | sha256sum | cut -d' ' -f1)"
test "$(awk '{print $2}' /tmp/hash)" = "$(find /workspace/work/.abra-*/ -path '*/spill/*' -type f -size +100k -print -quit)"
sha256sum -c /tmp/hash >/dev/null"""
        if cross_uid:
            uid = spec["solve_user"].split(":")[0]
            verify += f'\ntest "$(stat -c %u /workspace/work/.abra-*/*/memory/INDEX.md)" = {uid}'
        files = {
            "check": (
                "set -eu\n" + verify + "\nprintf passed > /logs/verdict\n"
            ).encode()
        }
        spec.update(
            post_verify=dict(
                command="bash /tests/check",
                timeout_sec=60,
                files={"check": dict(path="/tests/check", sha256=sha(files["check"]))},
                outputs={"verdict": dict(path="/logs/verdict", required=True)},
            )
        )
    files["instruction.md"] = prompt.encode()
    spec["prompt_sha256"] = sha(files["instruction.md"])
    if not pi_prompt:
        files["system_prompt.md"] = system.encode()
        spec["system_prompt_sha256"] = sha(files["system_prompt.md"])
    files["task_spec.json"] = encoded(spec)
    for name, data in files.items():
        write(folder / name, data)
    return {name: sha(data) for name, data in files.items()}


def run(out, case, *, pi_prompt=False, cross_uid=False):
    c = read(out / "default/config.json")
    c["image"] = build.verified(out, c["commit"], "abralite")
    if case == "context":
        c["lite_settings"] = dict(
            contextWindow=40000, reserveTokens=16384, maxTokens=4096, microcompact=False
        )
    if case == "spill":
        c["lite_settings"] = dict(memory=False)
    root = out / case
    folder = root / "inputs"
    hashes = inputs(folder, case, pi_prompt=pi_prompt, cross_uid=cross_uid)
    backend = read(folder / "task_spec.json")["execution_env"]
    clear = preflight(c, 1)
    freeze(root / "config.json", c)
    data = abra.payload(c, {}, clear, case, backend, {case: (folder, hashes)})
    meta = {case: dict(clear=clear, backend=backend, files=hashes)}
    rec, item, profile = build.run(root, c, "answer", meta, data)
    require(item["image"] == profile["image"] == c["image"])
    print(rec["run_id"], item["state"])


if __name__ == "__main__":
    os.umask(0o077)
    out = HERE / sys.argv[1][:10]
    case = sys.argv[2]
    require(
        case in ("local", "context", "isolation", "spill")
        and sys.argv[3:] in ([], ["--pi"], ["--cross-uid"], ["--pi", "--cross-uid"])
        and read(out / "build.json")["commit"] == sys.argv[1]
    )
    with (out / ("." + case + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(out, case, pi_prompt="--pi" in sys.argv[3:], cross_uid="--cross-uid" in sys.argv[3:])
