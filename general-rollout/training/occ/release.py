"""Whole-trajectory selection, content-addressed media, flat datasets and readback."""

import base64
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from training.reader import digest
from training.segments import validate_pairing

from . import MODEL, PIN, assets, check, line, private, read, save, sha, upstream
from .measure import ABI, PINS
from .naming import SOURCES, asset_name

S, F = "supervision_tokens", "full_tokens"
MAX_BYTES = 2 * 1024**3


def totals(tracks):
    numbers = Counter()
    for t in tracks:
        numbers.update(tracks=1, segments=len(t["parts"]))
        for z in t["parts"]:
            numbers.update({k: z[k] for k in [S, F, "turns", "images"]})
    return dict(numbers)


def summarize(tracks):
    table = {"totals": totals(tracks)}
    for column, key in [("categories", "category"), ("sources", "item")]:
        groups = defaultdict(list)
        for t in tracks:
            groups[t[key]].append(t)
        table[column] = {k: totals(v) for k, v in sorted(groups.items())}
    return table


def images(row, folder, extract):
    for m in row["messages"]:
        if not isinstance(m["content"], list):
            continue
        for part in m["content"]:
            if part["type"] != "image_url":
                continue
            image = part["image_url"]
            if extract:
                header, encoded = image["url"].split(",", 1)
                kind = header.split("/")[1].split(";")[0]
                raw = base64.b64decode(encoded, validate=True)
                check(kind in ("png", "jpeg", "webp"))
                file = private(folder / "images") / (digest(raw) + "." + kind)
                save(file, raw)
                image["url"] = str(file.relative_to(folder))
            else:
                file = folder / image["url"]
                check(
                    file.parent == folder / "images"
                    and file.resolve() == file
                    and file.is_file()
                )
                raw = file.read_bytes()
                check(file.stem == digest(raw))
                image["url"] = (
                    "data:image/"
                    + file.suffix[1:]
                    + ";base64,"
                    + base64.b64encode(raw).decode()
                )
    return row


def check_pairing(row):
    ms = row["messages"]
    for m in ms:
        for c in m.get("tool_calls", []):
            fn = c["function"]
            fn["arguments"] = json.loads(fn["arguments"])
    validate_pairing(ms, row.get("tools", []))


def query_ids(tracks):
    return ("\n".join(dict.fromkeys(t["question"] for t in tracks)) + "\n").encode()


def verify(folder, tracks):
    validator, checker = upstream()[2:]
    receipt = checker.check_release_dir(folder)
    check(receipt["ok"] and receipt["has_benchmark_query_ids"])
    check((folder / "benchmark_query_ids.txt").read_bytes() == query_ids(tracks))
    checked = []
    ids = set()
    byfile = defaultdict(list)
    for t in tracks:
        byfile[t["file"]].append(t)
    check(set(byfile) == {f.name for f in folder.glob("*.jsonl")})
    for name, group in byfile.items():
        path = folder / name
        verdict = validator.validate_occ_file(path)
        check(verdict["ok"] and verdict["rows"] == sum(len(t["parts"]) for t in group))
        with path.open("rb") as fp:
            for t in group:
                check(fp.tell() == t["offset"])
                payload = fp.read(t["bytes"])
                check(digest(payload) == t["sha256"] and payload.endswith(b"\n"))
                original = bytearray()
                end = 0
                for raw, z in zip(payload.split(b"\n")[:-1], t["parts"], strict=True):
                    row = json.loads(raw)
                    check(row["id"] == z["id"] and row["id"] not in ids)
                    ids.add(row["id"])
                    check(
                        row["trajectory_id"] == t["id"]
                        and row["question_id"] == t["question"]
                    )
                    meta = row["metadata"]
                    check(
                        meta["item"] == t["item"]
                        and meta["batch"] == t["batch"]
                        and meta["target_start"] == end
                    )
                    end = meta["target_end"]
                    masks = [
                        m.get("mask", False)
                        for m in row["messages"]
                        if m["role"] == "assistant"
                    ]
                    check(
                        masks
                        == [True] * (meta["target_start"] - meta["retained_from"])
                        + [False] * z["turns"]
                    )
                    check(end - meta["target_start"] == z["turns"])
                    original.extend(line(images(row, folder, False)))
                    check_pairing(row)
                check(digest(original) == t["normalized"])
            check(not fp.read())
        checked.append(dict(sha256=sha(path), **verdict))
    check(len(ids) == totals(tracks)["segments"])
    return {
        "directory": receipt,
        "files": checked,
        "tracks": len(tracks),
        "segments": len(ids),
        "source_equality": True,
        "paired": True,
        "loss_ranges": True,
    }


def unique(tracks, repeat=False):
    check(len({x["id"] for x in tracks}) == len(tracks))
    if repeat:
        unique([t for t in tracks if not t["repeat"]])
    else:
        check(len({x["normalized"] for x in tracks}) == len(tracks))
    segments = [p for t in tracks for p in t["parts"]]
    check(len({p["id"] for p in segments}) == len(segments))
    if not repeat:
        check(len({p["digest"] for p in segments}) == len(segments))


def load_catalog(root):
    from .verdict import binding

    cfg = read(root / "release.json")
    check(all(cfg[k] == v for k, v in binding(root).items()))
    findings = read(root / "findings.json")
    check(cfg["review"].strip())
    check(
        cfg["finding_sha256"] == sha(root / "findings.json")
        and findings["upstream"] == PIN
    )
    check(
        findings["audit"] == sha(root / "audit.json")
        and findings["review"] == sha(root / "review.json")
    )
    review = read(root / "review.json")
    pending = set(cfg.get("unresolved", []))
    check(
        pending <= review.keys()
        and not pending.intersection(cfg["confirmed_exclusions"])
    )
    check(set(cfg["confirmed_exclusions"]) <= review.keys())
    decisions = defaultdict(list)
    originals = set()
    exclusions = defaultdict(dict)
    for entry in read(root / "inputs/manifest.json")["parts"]:
        f = entry["file"]
        check(
            sha(root / "inputs" / f) == entry["sha256"]
            and sha(root / "stage" / f) == cfg["staging"][f]
        )
        inp = read(root / "inputs" / f)
        stage = read(root / "stage" / f)
        source = (root / "stage" / f).with_suffix(".jsonl")
        measures = read(root / "measured" / f)
        check(
            sha(source) == measures["data"] == stage["output"]
            and entry["sha256"] == stage["input"]
        )
        check(
            measures["pins"] == PINS
            and measures["abi"] == ABI
            and measures["model"] == MODEL
        )
        version = inp["version"]
        check(re.fullmatch(r"[a-zA-Z0-9_.-]+", version) and version not in (".", ".."))
        for r, t, m in zip(
            inp["records"], stage["tracks"], measures["rows"], strict=True
        ):
            h = t["id"]
            originals.add(h)
            check(m["id"] == r["source"]["id"] == h and r["item"] == t["item"])
            check(t["errors"] == cfg["source_errors"].get(version, {}).get(h, {}))
            if t["errors"]:
                exclusions[version][h] = t["errors"]
            check(
                len(m["parts"]) == t["segments"]
                and [z["id"] for z in m["parts"]] == [z["id"] for z in r["segments"]]
            )
            reasons = list(t["errors"])
            if h in cfg["confirmed_exclusions"]:
                reasons.append(cfg["confirmed_exclusions"][h])
            decisions[version].append(
                {
                    "version": version,
                    "id": h,
                    "question": r["question"],
                    "name": r["name"],
                    "item": r["item"],
                    "category": r["category"],
                    "batch": r["batch"],
                    "policy": r["policy"],
                    "parts": m["parts"],
                    "normalized": t["digest"],
                    "flagged": h in review,
                    "excluded": reasons,
                    "pending": h in pending,
                    "stage": str(source),
                    "start": t["start"],
                    "size": t["size"],
                }
            )
    check(
        originals == read(root / "audit.json").keys()
        and dict(exclusions) == cfg["source_errors"]
    )
    return cfg, decisions


def write_files(folder, tracks, get_bytes, single=True):
    """Partition on complete trajectory boundaries. Never split a trajectory across files."""
    paths = []
    fp = None
    try:
        for t in tracks:
            data = get_bytes(t)
            check(len(data) < 5 * 1024**3)
            if not fp or fp.tell() + len(data) > MAX_BYTES:
                if fp:
                    fp.close()
                path = folder / f"part-{len(paths):05d}.jsonl"
                paths.append(path)
                fp = path.open("xb")
            t.update(
                file=paths[-1].name,
                offset=fp.tell(),
                bytes=len(data),
                sha256=digest(data),
            )
            fp.write(data)
    finally:
        if fp:
            fp.close()
    if len(paths) == 1 and single:
        target = folder / (folder.name + ".jsonl")
        paths[0].rename(target)
        for t in tracks:
            t["file"] = target.name


def readme(cfg, version, tracks, data):
    item = tracks[0]["item"]
    info = SOURCES[item]
    title = info["name"]
    policies = "、".join(sorted({t["policy"] for t in tracks}))
    historical = version in cfg.get("history_only", [])
    detail = (
        "本版保留原始未分段上下文，已知 Compact 后的可见历史存在偏差，仅用于历史回溯。混合数据使用修复版。\n\n"
        if historical
        else ""
    )
    doc = f"""# {title} · {version}

{detail}数据 ID 为 `{asset_name(version, item)}`。[来源与锁定版本]({info["source"]})使用{info["scope"]}benchmark_query_ids.txt 逐行记录使用的题库 case ID，与 OCC 的 question_id 一致。切分训练和验证集时按题分组。原件位于 {cfg["raw"]}。

教师为 {cfg["model"]["model"]}，思考档为 {cfg["model"].get("thinking_level", "服务默认")}。复用独立判分和整轨筛选（{policies}）。按完整原轨使用 traj-filter 审计。已充分核实的告警复用证据，其余合并后使用 DeepSeek Judge 审阅，仅因确认的质量问题淘汰。对所有段执行上游 OCC 校验，任一段不合格即排除整轨。上游提交为 {PIN}。

共 {len(tracks):,} 条原轨、{data["segments"]:,} 段，含 {data["images"]:,} 次图像引用。按 {MODEL} 计量，整轨 {data[F]:,} tokens，有效监督 {data[S]:,} tokens。仅未标 mask 的助手轮参与监督。按 LF 逐行读取，图片路径相对本目录。整卡使用，不拆分原轨。
"""
    return doc.encode()


def materialize(job):
    out, version, group, cfg, verify_only = job
    asset = asset_name(version, group[0]["item"])
    folder = out / "datasets" / asset
    check(folder.resolve() == folder)
    data = totals(group)
    doc = readme(cfg, version, group, data)
    if not folder.exists() and not verify_only:
        import tempfile

        with tempfile.TemporaryDirectory(dir=folder.parent) as jobdir:
            tmp = private(Path(jobdir) / asset)

            def payload(t):
                with Path(t["stage"]).open("rb") as stream:
                    stream.seek(t["start"])
                    raw = stream.read(t["size"])
                check(digest(raw) == t["normalized"])
                return b"".join(
                    line(images(json.loads(x), tmp, True))
                    for x in raw.split(b"\n")[:-1]
                )

            write_files(tmp, group, payload)
            save(tmp / "README.md", doc)
            save(tmp / "benchmark_query_ids.txt", query_ids(group))
            check(upstream()[3].check_release_dir(tmp)["ok"])
            tmp.rename(folder)
    else:
        it = iter(group)
        for file in sorted(folder.glob("*.jsonl")):
            with file.open("rb") as stream:
                while stream.peek(1):
                    t = next(it)
                    off = stream.tell()
                    payload = b"".join(stream.readline() for z in t["parts"])
                    t.update(
                        file=file.name,
                        offset=off,
                        bytes=len(payload),
                        sha256=digest(payload),
                    )
        check(next(it, None) is None)
    check((folder / "README.md").read_bytes() == doc)
    proof = verify(folder, group)
    for t in group:
        t["asset"] = asset
        for key in ["stage", "start", "size"]:
            del t[key]
    return asset, dict(
        **proof,
        totals=data,
        readme=sha(folder / "README.md"),
        queries=sha(folder / "benchmark_query_ids.txt"),
    )


def run(root, action, workers):
    upstream()
    cfg, versions = load_catalog(root)
    out = assets.delivery(cfg, create=action == "release")
    if action == "verify":
        recorded = read(root / "catalog/versions.json")["versions"]
        check(recorded.keys() == versions.keys())
        for version, summary in recorded.items():
            parent = root / "catalog" / version
            check(
                read(parent / "summary.json") == summary
                and summary["root"] == str(out / "datasets")
            )
            check(all(sha(parent / k) == v for k, v in summary["hashes"].items()))
    check(not any((out / v).exists() for v in versions if v not in assets.DIRECTORIES))
    catalog = {}
    ids = [
        asset_name(version, item)
        for version, rows in versions.items()
        for item in {t["item"] for t in rows}
    ]
    check(len(set(ids)) == len(ids))
    check(not any((out / "mixtures" / name).exists() for name in ids))
    results = {}
    for version, rows in versions.items():
        groups = defaultdict(list)
        for t in rows:
            if not t["excluded"] and not t["pending"]:
                groups[t["item"]].append(t)
        items = [t for group in groups.values() for t in group]
        for t in items:
            t.pop("pending")
        unique(items)
        check(len({t["id"] for t in rows}) == len(rows))
        check(len({asset_name(version, k) for k in groups}) == len(groups))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            proofs = dict(
                pool.map(
                    materialize,
                    [
                        (out, version, g, cfg, action == "verify")
                        for g in groups.values()
                    ],
                )
            )
        for key, group in groups.items():
            asset = asset_name(version, key)
            catalog[asset] = assets.record(
                cfg, version, asset, group, proofs[asset]["totals"]
            )
        folder = private(root / "catalog" / version)
        save(folder / "tracks.jsonl", b"".join(line(x) for x in items))
        save(
            folder / "excluded.json",
            [
                {"id": x["id"], "item": x["item"], "reasons": x["excluded"]}
                for x in rows
                if x["excluded"]
            ],
        )
        if "unresolved" in cfg:
            save(
                folder / "unresolved.json",
                [{"id": x["id"], "item": x["item"]} for x in rows if x.get("pending")],
            )
        save(folder / "validation.json", proofs)
        summary = {
            "version": version,
            "model": MODEL,
            "root": str(out / "datasets"),
            "before": summarize(rows),
            "after": summarize(items),
            "assets": len(groups),
            "flagged": sum(x["flagged"] for x in rows),
            "hashes": {
                k: sha(folder / k)
                for k in ["tracks.jsonl", "excluded.json", "validation.json"]
            },
        }
        if "unresolved" in cfg:
            summary["unresolved"] = sum(bool(x.get("pending")) for x in rows)
            summary["hashes"]["unresolved.json"] = sha(folder / "unresolved.json")
        save(folder / "summary.json", summary)
        results[version] = summary
        print(version, len(groups), summary["after"]["totals"], flush=True)
    assets.reconcile(out, catalog, versions, verify_only=action == "verify")
    save(
        root / "catalog" / "versions.json",
        {"versions": results, "upstream": PIN, "model": MODEL},
    )
