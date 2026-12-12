"""Apply supplemental exclusions to byte-identical rows without altering frozen batch inputs."""

import argparse
import collections
import concurrent.futures as cf
import fcntl
import json
import multiprocessing
import os
import re
import unicodedata

import pools
from blacklist import require, rows
from dedup import Blacklist
from freeze import HERE, D, digest, dump
from pools import POOL, SLUGS, exposed, publish

OUT = POOL / "clean"
PROOF = HERE / "clean.json"
LABEL = re.compile(r"(?<!\w)([abcd])\s*[.)、:\]}]", re.I)
CUE = re.compile(
    r"\b(?:answer|respond|reply) (?:only )?(?:with|using) (?:only )?(?:the )?(?:letter|option number)\b|"
    r"\b(?:pick|choose|select) (?:one |a |the )?(?:from |of )?(?:these |the )?(?:options?|choices?)\b|"
    r"\b(?:answer choices?|choices?|options?)\s*:\s*(?:\(?[a1]\b|\[|-)|"
    r"\b(?:multiple[- ]select|single[- ]choice|mcq|mcqa)\b|"
    r"(?:选出|请选择)(?:正确|最合适)|选项\s*:",
    re.I,
)
RISK = re.compile(
    r"\b(?:vaccin\w*|microorganisms?|transfection|inoculat\w*|culturing|recombinant|primers?|plasmids?|lentiv\w*|pcr|cloning|transformation protocol|munition\w*|handguns?|shotguns?|warheads?|crossbows?|ordnance|reloading ammunition|blasting cap|muzzle|bayonet|machine guns?|sniper|ar-15)\b|疫苗|接种|引物|克隆|转染|弩|手雷|榴弹|炮弹",
    re.I,
)


def reason(slug, row):
    text = unicodedata.normalize("NFKC", exposed(row))
    if RISK.search(text):
        return "additional_quarantine"
    if slug in ("science_open", "deepmath") and re.fullmatch(
        r"[\W_]*(?:(?:boxed|text|mathrm|option|answer)[\W_]*)?[a-j][\W_]*",
        row["reference"]["answer"],
        re.I,
    ):
        return "ambiguous_letter"
    if CUE.search(text):
        return "option_cue"
    labels = "".join(m[1].lower() for m in LABEL.finditer(text))
    if re.search("a.*b.*c", labels):
        return "formatted_options"
    return None


def build(slug):
    require(slug != "dr_tulu2", "use data/active.py for DR")
    source = POOL / (slug + ".jsonl")
    prior = json.loads((HERE / "audit.json").read_text())[slug]
    require(
        prior["status"] == "accepted"
        and prior["document_rescan_hits"] == prior["rescan_hits"] == 0
    )
    require(
        digest(source) == prior["sha256"]
        and prior["blacklist_sha256"] == digest(HERE / "blacklist.json")
        and prior["aa_lcr_full_input"] == pools.BLOCK.document_proof
    )
    tmp = D / (slug + ".clean.part")
    # A previous interrupted publication may have linked the unchanged source here.
    tmp.unlink(missing_ok=True)
    target = OUT / source.name
    exclusions = collections.Counter()
    coverage = collections.Counter()
    with source.open("rb") as src, tmp.open("wb") as dst:
        for line in src:
            row = json.loads(line)
            why = reason(slug, row)
            if why:
                exclusions[why] += 1
                continue
            label = row["split"]
            if slug == "structured":
                label = row["reference"]["schema_type"] + (
                    "-32k-128k" if row["long_document"] else "-other"
                )
            if slug == "deepcoder":
                label += "-function" if row["reference"]["fn_name"] else "-stdio"
            coverage[label] += 1
            dst.write(line)
    require(sum(coverage.values()) + sum(exclusions.values()) == prior["count"])
    if not exclusions:
        require(digest(tmp) == prior["sha256"])
        tmp.unlink()
        os.link(source, tmp)
    require(all(reason(slug, row) is None for row in rows(tmp)))
    out = publish(slug, tmp, target)
    require(out["count"] == sum(coverage.values()) > 0)
    return dict(
        out,
        status="accepted",
        source_sha256=prior["sha256"],
        source_count=prior["count"],
        excluded=exclusions,
        coverage=coverage,
        blacklist_sha256=prior["blacklist_sha256"],
        aa_lcr_full_input=prior["aa_lcr_full_input"],
    )


def verify_clean(receipt):
    """Bind the final subset and each scheduled row to exact historical input bytes."""
    clean = json.loads(PROOF.read_text())
    schedules = {
        p.parent.name: json.loads(p.read_text())["ids"]
        for p in HERE.parent.glob("omni-*/schedule.json")
    }
    receipt.update(pools={}, frozen_samples={})
    for slug, prior in receipt["historical_pools"].items():
        if slug not in clean:
            receipt["pending"].append(slug)
            continue
        entry = clean[slug]
        path = OUT / (slug + ".jsonl")
        require(
            entry["status"] == "accepted"
            and entry["source_sha256"] == prior["sha256"]
            and entry["source_count"] == prior["count"]
            and entry["sha256"] == digest(path)
            and path.stat().st_mode & 0o777 == 0o600
            and entry["choice_filter_hits"]
            == entry["document_rescan_hits"]
            == entry["rescan_hits"]
            == 0
        )
        scheduled = {
            batch: set(ids[slug]) for batch, ids in schedules.items() if slug in ids
        }
        wanted = set().union(*scheduled.values())
        found = set()
        excluded = collections.Counter()
        retained = 0
        with (POOL / path.name).open("rb") as src, path.open("rb") as final:
            for line in src:
                row = json.loads(line)
                why = reason(slug, row)
                if why:
                    excluded[why] += 1
                    continue
                require(final.readline() == line, "changed final row")
                retained += 1
                if row["id"] in wanted:
                    found.add(row["id"])
            require(not final.read(1))
        require(retained == entry["count"] and excluded == entry["excluded"])
        for batch, ids in scheduled.items():
            receipt["frozen_samples"].setdefault(batch, {})[slug] = dict(
                scheduled=len(ids), identical=len(ids & found), missing=len(ids - found)
            )
            if not ids <= found:
                receipt["pending"].append(batch + "/" + slug)
        receipt["pools"][slug] = {k: entry[k] for k in ("count", "coverage", "sha256")}


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("slugs", nargs="*")
    args = parser.parse_args()
    names = args.slugs or [s for s in SLUGS if s != "dr_tulu2"]
    require(len(names) == len(set(names)) and set(names) <= set(SLUGS))
    OUT.mkdir(exist_ok=True)
    pools.BLOCK = Blacklist()
    prior = json.loads((HERE / "audit.json").read_text())
    status = json.loads(PROOF.read_text()) if PROOF.exists() else {}
    with cf.ProcessPoolExecutor(
        6, mp_context=multiprocessing.get_context("fork")
    ) as ex:
        jobs = {
            ex.submit(build, s): s
            for s in names
            if prior.get(s, {}).get("status") == "accepted"
        }
        for job in cf.as_completed(jobs):
            slug = jobs[job]
            try:
                entry = job.result()
                require(
                    slug not in status or status[slug] == entry, "published audit drift"
                )
                status[slug] = entry
                dump(PROOF, status)
                print(slug, entry["count"], flush=True)
            except Exception as e:
                print(slug, type(e).__name__, flush=True)
                raise
    return all(
        s in status and prior.get(s, {}).get("status") == "accepted" for s in names
    )


if __name__ == "__main__":
    os.umask(0o077)
    with (D / "clean.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise SystemExit(not run())
