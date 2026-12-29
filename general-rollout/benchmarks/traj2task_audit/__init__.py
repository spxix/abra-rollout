"""Lightweight `local` (`tools=[]`) 0/k fairness judge adapter (`benchmarks/traj2task_audit`).

Evaluates `0/k` Harbor 0.25 tasks via `general-rollout` without local LLM HTTP clients:
  - `FAIR_HARD` (`score=1`): contract in `instruction.md` + `S0` is complete and non-contradictory; kept in main corpus.
  - `UNDERSPECIFIED_INSTRUCTION` (`score=0`): hidden tests check undocumented signatures/formats/edge cases; quarantined.
  - `CONTRADICTORY_ENVIRONMENT` (`score=0`): environment/visible tests/hidden tests contradict; quarantined.
"""

from __future__ import annotations

import collections
import json
import re
import zipfile
from pathlib import Path
from core.files import encoded, sha

backend = "local"
dependencies = ("_closed.py",)

_SOURCES_ROOT = Path(__file__).resolve().parents[3] / ".data/raw/general-rollout"
_LOCK_CACHE: dict[str, tuple[tuple[int, int, int], dict]] = {}


def _resolve_lock(lock: dict, src: Path | None = None) -> dict:
    if "cases" in lock:
        return lock
    rel = lock["dynamic_source_rel"]
    fp = (src if src is not None else _SOURCES_ROOT) / rel
    st = fp.stat()
    sig = (st.st_ino, st.st_mtime_ns, st.st_size)
    cached = _LOCK_CACHE.get(str(fp))
    if cached and cached[0] == sig:
        return cached[1]
    data = json.loads(fp.read_text(encoding="utf-8"))
    _LOCK_CACHE[str(fp)] = (sig, data)
    return data

_VERDICT_RE = re.compile(
    r"\b(FAIR_HARD|UNDERSPECIFIED_INSTRUCTION|CONTRADICTORY_ENVIRONMENT)\b"
)
_BLOCK_VERDICT_RE = re.compile(
    r'<block\s+name="verdict"\s*>\s*(FAIR_HARD|UNDERSPECIFIED_INSTRUCTION|CONTRADICTORY_ENVIRONMENT)\s*</block>',
    re.IGNORECASE,
)


def prepare(src, lock, wanted=None):
    from .._closed import digest

    resolved = _resolve_lock(src=src, lock=lock)
    all_cases = resolved["cases"]
    archives_map = resolved.get("archives") or {}
    default_arc = resolved.get("archive_rel", "")
    default_sha = resolved.get("archive_sha256", "")

    if wanted is not None:
        cids = sorted(set(wanted) & all_cases.keys())
    else:
        cids = sorted(all_cases.keys())

    by_archive: dict[str, list[str]] = collections.defaultdict(list)
    for cid in cids:
        arc = all_cases[cid].get("archive_rel") or default_arc
        by_archive[arc].append(cid)

    opened_zips: dict[str, zipfile.ZipFile] = {}
    try:
        for arc in sorted(by_archive):
            exp_sha = all_cases[by_archive[arc][0]].get("archive_sha256") or archives_map.get(arc) or default_sha
            zpath = src / arc
            if digest(zpath) != exp_sha:
                raise ValueError(f"traj2task_audit archive mismatch: {arc}")
            opened_zips[arc] = zipfile.ZipFile(zpath)

        for cid in cids:
            meta = all_cases[cid]
            arc = meta.get("archive_rel") or default_arc
            z = opened_zips[arc]
            prompt_b = z.read(meta["folder"] + "instruction.md")
            files = {"instruction.md": prompt_b}
            spec = dict(
                mode="solve",
                execution_env="local",
                instance_id=cid,
                cwd="/workspace/work",
                tools=[],
                enable_subagent=False,
                artifact_mode="final_message",
                prompt_sha256=sha(prompt_b),
                timeout_sec=int(meta.get("timeout_sec", 1800)),
            )
            yield cid, (files, spec, encoded({"id": cid}))
    finally:
        for z in opened_zips.values():
            z.close()


def score_answer(src, lock, ref, answer):
    txt = (answer or "").strip()
    if not txt:
        return {"score": 0, "label": "empty"}

    m_blk = _BLOCK_VERDICT_RE.search(txt)
    if m_blk:
        verdict = m_blk.group(1).upper()
        return {"score": 1 if verdict == "FAIR_HARD" else 0, "label": verdict}

    # Try JSON object fallback
    try:
        start = txt.find("{")
        end = txt.rfind("}")
        if 0 <= start < end:
            obj = json.loads(txt[start : end + 1])
            v = str(obj.get("verdict") or "").strip().upper()
            if v in ("FAIR_HARD", "UNDERSPECIFIED_INSTRUCTION", "CONTRADICTORY_ENVIRONMENT"):
                return {"score": 1 if v == "FAIR_HARD" else 0, "label": v}
    except Exception:
        pass

    m_any = _VERDICT_RE.search(txt)
    if m_any:
        verdict = m_any.group(1).upper()
        return {"score": 1 if verdict == "FAIR_HARD" else 0, "label": verdict}

    return {"score": 0, "label": "parse_failed"}
