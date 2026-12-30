"""Freeze one turn and its current tools from each selected EnvFactory RL episode."""

from sources import ROOT, OUT, HERE, read
from selection import Selection
from rank import files
import random
from core.files import sha as hashbytes
from backends.abra import require
from benchmarks.envfactory_rl import material, bridge
from collections import Counter
from functools import lru_cache
import json, sys, re, subprocess, ijson, contextlib, os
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


class Unavailable(ValueError):
    pass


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
    if any(t["name"] not in {u["name"] for u in tools} for t in goals):
        raise Unavailable("missing_target_tool")
    expected, log = run(config, goals)
    if not all(t["ok"] for t in log):
        raise Unavailable("reference_call_failed")
    if expected != {k: final[k] for k in servers}:
        raise Unavailable("reference_state_mismatch")
    reference = dict(expected=expected, targets=goals, reference_calls=log)
    return dict(
        prompt=prompt,
        tools=tools,
        scenario=config,
        source_id=f"envfactory_rl:{i}",
        reference=reference,
    )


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

    def records():
        with path[0].open("rb") as f:
            for i, e in enumerate(ijson.items(f, "item")):
                yield i, e

    def render(e, i):
        with (
            open(os.devnull, "w") as sink,
            contextlib.redirect_stdout(sink),
            contextlib.redirect_stderr(sink),
        ):
            row = build((e, i, json.loads(e["reward_model"]["ground_truth"])))
        data = material(row)[0]
        return row, dict(
            materials=[
                json.dumps(row["scenario"]["initial"]),
                json.dumps(row["tools"]),
            ],
            files={k: hashbytes(v) for k, v in data.items()},
        )

    sel = Selection("envfactory")
    stats = Counter()
    eligible = []
    for i, e in records():
        stats["raw"] += 1
        try:
            row, args = render(e, i)
        except Unavailable as exc:
            stats[str(exc)] += 1
            continue
        except bridge.pydantic.ValidationError:
            stats["invalid_scenario"] += 1
            continue
        matched = sel.screen(row, **args)
        if matched:
            eligible.append((i, matched))
        if i % 500 == 0:
            print(i, len(eligible), flush=True)
    require(
        stats["raw"] == 3092
        and sum(stats.values()) - stats["raw"] + sum(sel.c.values()) + len(eligible)
        == stats["raw"]
    )
    draw = random.Random(39).sample(eligible, 250)
    by_id = dict(draw)
    selected = {}
    for i, e in records():
        if i in by_id:
            selected[i] = render(e, i)
            stats["conversation_prefix"] += len(json.loads(e["prompt"])) > 1
    for i, (_, key) in draw:
        sel.seen.remove(key)
        row, args = selected.pop(i)
        require(sel.add(row, **args) and sel.meta[-1]["input_key"] == key)
    prior = (
        OUT / "superseded-uniform" / ".data/pools" / HERE.name / (sel.run + ".index")
    )
    before = {tuple(x["input_key"]) for x in read(prior)["rows"]}
    from core.files import encoded

    stats.update(
        dict(
            eligible=len(eligible),
            seed=39,
            overlap=sum(key in before for _, (_, key) in draw),
        )
    )
    stats["eligible_sha256"] = hashbytes(encoded(eligible))
    stats["order_sha256"] = hashbytes(encoded(draw))
    print({**stats, "exclusions": dict(sel.c)}, flush=True)
    require(len(sel.rows) == 250)
    image = read(ROOT / "general-rollout/benchmarks/dr_tulu2/source.json")["image"]
    sel.seal(src, dict(stats), dict(image=image))


if __name__ == "__main__":
    main()
