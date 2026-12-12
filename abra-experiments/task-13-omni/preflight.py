"""Materialize selected inputs in isolation, audit tool and attachment boundaries, retain hashes only."""

from live import *
import tempfile
from core.prepare import prepare_one, SOURCES, PRIVATE


def inspect_inputs(
    ids, expected=None, *, solve_timeout_sec=SOLVE_TIMEOUT_SEC, canonical=False, input_check=None
):
    result = {}
    for b, wanted in ids.items():
        mod, lock, backend = adapter(b)
        with tempfile.TemporaryDirectory(dir=private) as tmp:
            folder = Path(tmp)
            args = [b, tmp, wanted, backend, guest_limits(b), None, solve_timeout_sec]
            if getattr(mod, "interpreter", None):
                p = subprocess.run(
                    [PRIVATE / mod.interpreter, "-B", "-m", "core.prepare"],
                    input=encoded(args),
                    cwd=G,
                    capture_output=True,
                )
                need(p.returncode == 0)
                rows = json.loads(p.stdout)
            else:
                rows = prepare_one(b, folder, *args[2:])
            need(set(rows) == set(wanted))
            if expected is not None:
                need(rows == expected[b])
            for cid in wanted:
                src = folder / b / cid / "inputs"
                spec = read(src / "task_spec.json")
                if input_check:
                    input_check(b, cid, src, spec)
                if solve_timeout_sec is not None:
                    need(spec["timeout_sec"] == solve_timeout_sec)
                need(len(rows[cid]["files"]) <= 10)
                hidden = spec.get("post_verify", {}).get("files", {})
                mounts = spec.get("guest", {}).get("mounts", {})
                need(not (hidden.keys() & mounts.keys()))
                for filename, descriptor in hidden.items():
                    need(sha((src / filename).read_bytes()) == descriptor["sha256"])
                if (src / "reference.json").exists():
                    need("reference.json" in hidden and backend == "dind")
                if "system_prompt_sha256" in spec:
                    raw = (src / "system_prompt.md").read_bytes()
                    need(sha(raw) == spec["system_prompt_sha256"])
                    need(not raw if b == "science_python" else bool(raw))
                if backend == "local":
                    need(
                        spec["tools"] == []
                        and not spec.get("guest")
                        and not spec.get("enable_subagent")
                    )
                else:
                    need(
                        type(spec["allow_internet"]) is bool
                        and "@sha256:" in spec["image"]
                    )
                    if b == "swe_rebench":
                        need(spec["allow_internet"] is False and hidden)
                for x in spec.get("images", []):
                    need(sha((src / x["filename"]).read_bytes()) == x["sha256"])
                need(
                    sha((src / "instruction.md").read_bytes()) == spec["prompt_sha256"]
                )
            result[b] = dict(
                count=len(rows),
                backend=backend,
                inputs=sha(encoded(dict(sorted(rows.items())) if canonical else rows)),
            )
            print(b, len(rows), flush=True)
    return result


def inspect(name):
    result = inspect_inputs(read(private / (name + ".json")))
    freeze(D / "checks" / ("inputs-" + name + ".json"), result)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        inspect(sys.argv[1])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-7:]
            ],
        )
        sys.exit(1)
