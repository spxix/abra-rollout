"""Read completed score transitions while the controller keeps its own exclusive lock."""

import collections, json, os, shlex, sys, time, traceback
from execute import D, T, G, ledger, read, sha, freeze, encoded, archive
from verify_export import host, REMOTE, conversation, check, trajectories


def compare():
    root = D / "task12-formal"
    previous = T / "task11-formal"
    a = read(previous / "manifest.json")
    b = read(root / "manifest.json")
    check(
        a["schedule"] == b["schedule"]
        and all(
            a["config"][k] == b["config"][k]
            for k in ("model", "service", "quota", "owner", "tenant")
        ),
        "schedule",
    )
    old = {ledger.Sample(**x["sample"]): x["inputs"] for x in a["rows"]}
    rows = ledger.manifest(root, G)
    check(old.keys() == rows.keys() and len(rows) == 2309, "denominator")
    for s, m in rows.items():
        before = old[s]
        check(
            s.index == 1
            and before["reference"] == m["reference"]
            and before["backend"] == m["backend"]
            and before.get("image") == m.get("image"),
            "reference",
        )
        diff = {
            k
            for k in before["files"].keys() | m["files"].keys()
            if before["files"].get(k) != m["files"].get(k)
        }
        if s.dataset != "automation":
            check(not diff, "inputs")
            continue
        check(diff == {"task_spec.json", "bridge.py", "tools.json"}, "bridge")
        specs = []
        for r, h in ((previous, before), (root, m)):
            raw = (archive.material(r, s) / "inputs/task_spec.json").read_bytes()
            check(sha(raw) == h["files"]["task_spec.json"], "spec")
            specs.append(json.loads(raw))
        x, y = specs
        check(
            {k for k in x.keys() | y.keys() if x.get(k) != y.get(k)}
            == {"initial_state_sha256", "tool_profile", "guest"},
            "mapping",
        )
    freeze(
        root / "checks/paired-inputs.json",
        dict(
            old=read(previous / "manifest.sha256"),
            new=read(root / "manifest.sha256"),
            schedule=sha(encoded(a["schedule"])),
            counts=dict(collections.Counter(s.dataset for s in rows)),
            same_references=len(rows),
            same_instruction_files=len(rows),
            guest_declaration_changes=600,
        ),
    )


def audit(root, chunk, c):
    expected = []
    ids = []
    counts = collections.Counter()
    for item in chunk:
        s = ledger.Sample(**item["sample"])
        row = trajectories.scored(root, s)
        check(row["score_sha256"] == item["digest"], "score")
        prompt, images = conversation(row, counts)
        spec = read(archive.material(root, s) / "inputs/task_spec.json")
        check(
            prompt == spec["prompt_sha256"]
            and images
            == [(x["mime_type"], x["sha256"]) for x in spec.get("images", [])],
            "rebuild",
        )
        ids.append(row["identity"])
        t = row["trajectory"]
        expected.append([{x["id"]: x["sha256"] for x in t["sessions"]}, t["events"]])
    actual = json.loads(
        host.ssh("python3 -c " + shlex.quote(REMOTE), encoded([host.sessions(c), ids]))
    )
    check(actual == expected, "journals")
    return dict(
        scores=[x["digest"] for x in chunk],
        source=sha(encoded(expected)),
        counts=dict(counts),
    )


def watch(root):
    c = read(root / "config.json")
    host.configure(c)
    folder = root / "checks/stream"
    done = {h for p in folder.glob("*.json") for h in read(p)["scores"]}
    pending = {}
    offset = 0
    attempts = collections.Counter()
    while True:
        path = root / "progress.jsonl"
        if path.exists():
            with path.open("rb") as f:
                f.seek(offset)
                while (line := f.readline()).endswith(b"\n"):
                    item = json.loads(line)
                    offset = f.tell()
                    if item["digest"] not in done:
                        pending[item["digest"]] = item
        keys = list(pending)
        for i in range(0, len(keys), 16):
            chunk = keys[i : i + 16]
            try:
                result = audit(root, [pending[h] for h in chunk], c)
                freeze(folder / (sha(encoded(chunk)) + ".json"), result)
                for h in chunk:
                    del pending[h]
            except Exception as e:
                attempts[tuple(chunk)] += 1
                print(
                    "retry",
                    root.name,
                    len(chunk),
                    type(e).__name__,
                    [
                        (f.name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-3:]
                    ],
                    flush=True,
                )
        if (root / "retirement.json").exists():
            check(not pending, "pending")
            return
        time.sleep(45)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "compare":
        compare()
    else:
        watch(D / ("task12-" + sys.argv[1]))
