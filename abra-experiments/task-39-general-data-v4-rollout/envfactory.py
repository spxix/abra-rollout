"""Freeze one turn and its current tools from each selected EnvFactory RL episode."""

from sources import ROOT, RAW, read, sha
from selection import Selection
from rank import files
from isolate import digest
from core.files import sha as hashbytes
from backends.abra import require
from benchmarks.envfactory_rl import material, bridge
from collections import Counter
from functools import lru_cache
import json, sys, re, subprocess, ijson, copy, contextlib, os
from pathlib import Path

sys.path.insert(0, str(Path(bridge.__file__).parent))
from replay import run

UP = ROOT / ".local/t39-EnvFactory"
PIN = "298e4744d329b2f88dc16347cc7734348d40464f"


@lru_cache(None)
def load(name):
    require(re.fullmatch("[a-zA-Z][a-zA-Z0-9_]*", name))
    path = UP / "envs/tools" / (name + ".py")
    text = path.read_text()
    defs = list(bridge.declarations(name, text))
    require(
        defs
        and all(
            re.fullmatch("[a-zA-Z][a-zA-Z0-9_]*", t["name"])
            and t["parameters"]["type"] == "object"
            for t in defs
        )
    )
    return text, defs


def priority(entry):
    _, i, tasks = entry
    reads = [
        t
        for t in tasks
        if re.search(
            r"-(get|search|list|find|query|check|view|read|show|lookup|fetch)",
            t["name"],
            re.I,
        )
    ]
    return (
        len({t["name"].partition("-")[0] for t in reads}),
        len(reads),
        len(tasks),
        digest("39:" + str(i)),
    )


def build(entry):
    e, i, gt = entry
    kw = e["extra_info"]["mcp_factory_kwargs"]
    history = json.loads(e["prompt"])
    if len(history) == 1:
        prompt = history[-1]["content"]
    else:
        prompt = (
            "Previous conversation (context only)\n"
            + json.dumps(history[:-1], ensure_ascii=False)
            + "\n\nCurrent user request\n"
            + history[-1]["content"]
        )
    allowed = json.loads(kw["mcp_servers"])
    initial = json.loads(kw["initial_config"])
    final = json.loads(kw["final_config"])
    tools = []
    servers = {}
    for name in allowed:
        servers[name], defs = load(name)
        tools.extend(defs)
    config = dict(initial={k: initial[k] for k in servers}, servers=servers)
    goals = [
        dict(
            name=t["name"].replace("-", "__", 1),
            args=t["arguments"],
            masked=t["masked_arguments"],
        )
        for t in gt
    ]
    require(all(t["name"] in {u["name"] for u in tools} for t in goals))
    expected, log = run(config, goals)
    require(all(e["ok"] for e in log))
    require(expected == {k: final[k] for k in servers})
    # A pair counts as independent only when it also yields the same results in reverse.
    pairs = 0
    for j in range(len(goals) - 1):
        if goals[j] == goals[j + 1]:
            continue
        swap = goals.copy()
        swap[j], swap[j + 1] = swap[j + 1], swap[j]
        end, other = run(config, swap)
        other[j], other[j + 1] = other[j + 1], other[j]
        if expected == end and other == log:
            pairs += 1
            break
    reference = dict(expected=expected, targets=goals, reference_calls=log)
    return dict(
        prompt=prompt,
        tools=tools,
        scenario=config,
        source_id=f"envfactory_rl:{i}",
        reference=reference,
    ), pairs


def main():
    require(os.environ.get("PYTHONHASHSEED") == "0")
    path, src = files("envfactory", "env_factory_rl.json", 1)
    require(
        subprocess.check_output(["git", "-C", UP, "rev-parse", "HEAD"]).decode().strip()
        == PIN
    )
    require(
        not subprocess.check_output(
            ["git", "-C", UP, "status", "--porcelain", "--", "envs/tools"]
        )
    )
    src.update(tool_commit=PIN, tools_repo="LARK-AI-Lab/EnvFactory")
    with path[0].open("rb") as f:
        import heapq

        # Index by source offset and rank without retaining whole environment states.
        scores = [
            (priority((None, i, json.loads(e["reward_model"]["ground_truth"]))), i)
            for i, e in enumerate(ijson.items(f, "item"))
        ]
    sel = Selection("envfactory")
    stats = Counter(total=len(scores))
    selected = []
    deferred = []
    for offset in range(0, len(scores), 400):
        idx = dict(
            (i, rank) for rank, i in sorted(scores, reverse=True)[offset : offset + 400]
        )
        with path[0].open("rb") as f:
            entries = [
                (e, i, json.loads(e["reward_model"]["ground_truth"]))
                for i, e in enumerate(ijson.items(f, "item"))
                if i in idx
            ]
        with open(os.devnull, "w") as sink:
            for e in sorted(entries, key=priority, reverse=True):
                try:
                    with (
                        contextlib.redirect_stdout(sink),
                        contextlib.redirect_stderr(sink),
                    ):
                        row, pairs = build(e)
                except Exception as ex:
                    stats["replay_" + type(ex).__name__] += 1
                    continue
                if not pairs:
                    deferred.append(e[1])
                    continue
                data = material(row)[0]
                if sel.add(
                    row,
                    materials=[
                        json.dumps(row["scenario"]["initial"]),
                        json.dumps(row["tools"]),
                    ],
                    files={k: hashbytes(v) for k, v in data.items()},
                ):
                    stats["independent"] += 1
                    stats["conversation_prefix"] += len(json.loads(e[0]["prompt"])) > 1
                    selected.append(e[1])
                if len(selected) == 250:
                    break
        print(offset, len(selected), dict(stats), flush=True)
        if len(selected) == 250:
            break
    require(len(selected) == 250)
    image = read(ROOT / "general-rollout/benchmarks/dr_tulu2/source.json")["image"]
    sel.seal(src, dict(stats), dict(image=image))


if __name__ == "__main__":
    main()
