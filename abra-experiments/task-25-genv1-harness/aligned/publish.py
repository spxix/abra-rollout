"""Render the offline report from verified projections only, without contacting services."""

import re
import sys

from jinja2 import Environment, FileSystemLoader, StrictUndefined

import compact_impact as comp
import effects as fx
import patterns as pt
from study import LABELS, OUT, read, require

DOC = OUT.parents[2] / "abra-tasks" / OUT.parent.name
N = 113
H = {"pi": "Pi", "dsh": "DSH", "mini": "mini", "agy": "AGY"}
M = {"kd": "原版 1214", "bio": "新模型"}
PI = {
    "pi-kd": "原版 1214",
    "gen": "原 GenV1",
    "t23": "Task-23 首轮",
    "pi-bio": "本轮新模型",
}
TERMS = {
    "correct": "通过",
    "fix": "修复未全通过",
    "both": "修复与回归均失败",
    "regress": "引入回归",
    "empty_patch": "空补丁",
    "length": "生成截断",
    "timeout": "作答超时",
    "tests_timeout": "测试超时",
    "tests_failed": "测试未过",
    "apply_failed": "补丁应用失败",
    "unclassified_tests": "测试未过",
}
FIELDS = {
    "goal": "任务目标",
    "state": "实现状态",
    "verification": "验证结果",
    "next": "后续步骤",
    "commit": "提交状态",
    "error": "矛盾程度 ↓",
}
GROUPS = {
    "all": "全部 50 题",
    "complete": "三份均完整",
    "first": "首次压缩",
    "update": "更新摘要",
}
ROUTES = {
    f"{h}-{m}": f"{title}　{model}" for h, title in H.items() for m, model in M.items()
}
ROUTES.update({"gen": "Pi　原 GenV1", "t23": "Pi　Task-23 首轮"})


def pct(x, n=N):
    return f"{100 * x / n:.2f}%" if n else "—"


def ratio(v):
    return f"{v[0]}/{v[1]}" if v and v[1] else "—"


def interval(v):
    return f"[{v[0]:+.2f}, {v[1]:+.2f}]" if v else "—"


def compact_rows(a):
    return [
        ["可用摘要", *[ratio((v["usable"], v["n"])) for v in a]],
        ["正文长度中位数", *[f"{v['length']:,.1f}" for v in a]],
        ["已修改文件名", *[ratio(v["named"]) for v in a]],
        ["明确提交要求", *[ratio((v["explicit"], v["n"])) for v in a]],
        ["可见测试计数", *[ratio(v["counts"]) for v in a]],
        ["可见异常类型", *[ratio(v["errors"]) for v in a]],
    ]


def ident(v):
    if not v:
        return None
    out = [v[x] for x in ("run", "session", "task")]
    require(all(isinstance(x, str) and re.fullmatch("[a-zA-Z0-9_-]+", x) for x in out))
    return out


def example(v, event):
    p = v["patch"]
    last = event["cuts"][-1] if event and event["cuts"] else None
    return {
        "s": int(v["score"]),
        "label": TERMS[fx.split(v)],
        "n": v["compact"],
        "m": round(v["solve_ms"] / 60000, 1),
        "t": v["turns"],
        "b": p["patch_bytes"],
        "f": ratio(p.get("f2p")),
        "p": ratio(p.get("p2p")),
        "a": ident(v["identity"]),
        "v": ident(p.get("verify")),
        "state": pt.handoff(event) if event else None,
        "last": [
            last["at"],
            last["before"],
            last["named"],
            last["edits"],
            last["needs_commit"],
            last.get("in_context"),
            last.get("post_commit"),
            last.get("next"),
        ]
        if last
        else None,
        "read": pt.change(event) if event else None,
    }


def cases(scores, events):
    entries = []
    for key, r in scores["pi-kd"].items():
        case = r["case"][:10]
        require(re.fullmatch("[a-f0-9]{10}", case))
        row = {
            k: example(scores[k][key], events.get(k, {}).get(key))
            for k in ROUTES
            if key in scores[k]
        }
        entries.append({"id": case, "rows": row})
    require(len({d["id"] for d in entries}) == N)
    return entries


def build(preview):
    src = pt.snapshot() if preview else fx.load()
    scores, events = pt.projections(src, preview)
    transitions = pt.compare(scores, events)
    details = cases(scores, events)
    stats = {k: fx.describe(rows) for k, rows in src.items()}
    totals = sum(stats[k]["n"] for k in LABELS)
    p = stats["pi-bio"]
    complete = N - p["n"]
    low = p["score"]
    high = low + complete
    pairs = comp.pairs()
    groups = {
        k: compact_rows([pairs[k][t] for t in ("kd", "gen", "bio")]) for k in GROUPS
    }
    active = {k: comp.natural(list(events[k].values())) for k in PI}
    if preview:
        analysis = None
        judge = None
        date = "2026-12-20 13:08 UTC"
    else:
        require(totals == 791 and len(read(fx.DATA / "closure.json")) > 0)
        analysis = fx.analyze(src)
        require(transitions == read(fx.DATA / "pi-transitions.json"))
        import json

        require(json.loads(json.dumps(analysis)) == read(fx.DATA / "effects.json"))
        doc = read(fx.DATA / "compact-impact.json")
        judge = doc["judge"]
        require(doc["same_history"] == pairs and judge["tasks"] == 50)
        date = read(fx.DATA / "occupancy.json")["end"][:16].replace("T", " ") + " UTC"
    env = Environment(
        loader=FileSystemLoader(OUT),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.policies["json.dumps_kwargs"] = {"sort_keys": False, "separators": (",", ":")}
    env.filters.update(pct=pct, ratio=ratio, ci=interval)
    body = env.get_template("study.html.j2").render(
        preview=preview,
        H=H,
        M=M,
        PI=PI,
        G=GROUPS,
        F=FIELDS,
        R=ROUTES,
        terms=TERMS,
        stats=stats,
        confirmed=totals,
        p=p,
        date=date,
        low=low,
        high=high,
        analysis=analysis,
        trans=transitions,
        compact=active,
        groups=groups,
        judge=judge,
        cases=details,
    )
    require("https://" not in body and "<script src" not in body and "NaN" not in body)
    target = DOC / "aligned.html"
    if preview and target.exists():
        require('data-phase="preview"' in target.read_text())
    target.write_text(body)
    print(target.name, totals, len(body))


if __name__ == "__main__":
    build("--preview" in sys.argv)
