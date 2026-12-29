"""Structural strata breakdown for AutomationBench, HLE-Diamond, MMMU-Pro, AA-LCR, AA-OmniScience.

Reads ONLY structural category/subject/domain columns (never question text or reference answers)
and aggregates 5-model scores and failure counts per stratum.
"""

import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pyarrow.parquet as pq
from pyarrow import csv

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "abra-experiments"
sys.path[:0] = [
    str(ROOT / "general-rollout"),
    str(EXP / "task-37-general-data-v3-review"),
]
from benchmarks import adapter
from benchmarks._closed import source
from core import ledger, prepare
from core.prepare import SOURCES
import analyze_evals as ae


def main():
    b_ref = EXP / "task-34-deepseek-1214-11source1226/t34-deepseek-1214-11source1226/t34-main"
    rows = list(ledger.manifest(b_ref, prepare.BASE, archived=True).keys())

    loaders = {
        "kd": ae.load_kd(rows),
        "genv1_genbiov1": ae.load_t23(rows),
        "alldata1221": ae.load_simple_batch(
            EXP / "task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/t30-main", rows
        ),
        "9source1224": ae.load_simple_batch(
            EXP / "task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/t31-main", rows
        ),
        "11source1226": ae.load_t34(rows),
    }

    t34_items = [
        (loaders["11source1226"][s][0], s, loaders["11source1226"][s][1])
        for s in rows
        if s.dataset in ("hle_diamond", "mmmu_pro", "aa_lcr", "aa")
    ]
    with ThreadPoolExecutor(16) as pool:
        t34_parsed = dict(zip([x[1] for x in t34_items], pool.map(ae.parse_archive, t34_items)))

    def get_rec(lane, s):
        if lane in ("11source1226_256k", "11source1226_128k"):
            _, r, src = loaders["11source1226"][s]
            sc, lbl, term = r["score"], r["result"]["label"], r.get("termination")
            out = t34_parsed[s]["output"] if s in t34_parsed else None
            cap = ae.CAP_256K if lane.endswith("256k") else ae.CAP_128K
            if s.dataset in ae.SINGLE_TURN and out is not None and out > cap:
                if lane.endswith("128k") or src == "main":
                    return 0, "length", "length"
            return sc, lbl, term
        _, r, _ = loaders[lane][s]
        return r["score"], r["result"]["label"], r.get("termination")

    def load_meta(u):
        cases = {s.case: s for s in rows if s.dataset == u}
        lock = adapter(u)[1]
        result = {}
        if u == "hle_diamond":
            path = SOURCES / "test-00000-of-00001.parquet"
            recs = pq.ParquetFile(path).read(columns=["category", "partition", "answer_type"]).to_pylist()
            for i, x in enumerate(recs, 1):
                result[cases[f"hle-diamond-{i:04}"]] = x
        elif u == "mmmu_pro":
            for name in sorted(lock["files"]):
                data = pq.ParquetFile(source(lock, name))
                for batch in data.iter_batches(columns=["id", "subject"], use_threads=False):
                    for x in batch.to_pylist():
                        cid = str(x["id"])
                        if cid in cases:
                            result[cases[cid]] = {"subject": x["subject"]}
        elif u in ("aa_lcr", "aa"):
            (name,) = [f for f in lock.get("files", lock) if f.endswith(".csv")]
            path = source(lock, name) if u == "aa_lcr" else (SOURCES / name)
            fields = ["document_category"] if u == "aa_lcr" else ["domain"]
            recs = csv.read_csv(
                path,
                parse_options=csv.ParseOptions(newlines_in_values=True),
                convert_options=csv.ConvertOptions(include_columns=fields),
            ).to_pylist()
            for i, x in enumerate(recs, 1):
                key = f"lcr-{i:03}" if u == "aa_lcr" else f"aa-{i:04}"
                result[cases[key]] = x
        return result

    lanes = ["kd", "genv1_genbiov1", "alldata1221", "9source1224", "11source1226_128k", "11source1226_256k"]
    out_strata = {}

    # Automation by domain (split on '-')
    auto_by_dom = defaultdict(list)
    for s in rows:
        if s.dataset == "automation":
            auto_by_dom[s.case.split("-")[0]].append(s)
    print("=== AUTOMATION BY DOMAIN ===")
    out_strata["automation_domain"] = {}
    for dom, lst in sorted(auto_by_dom.items()):
        scs = {ln: sum(get_rec(ln, s)[0] for s in lst) for ln in lanes}
        out_strata["automation_domain"][dom] = dict(n=len(lst), lanes=scs)
        print(
            f"  {dom:12s} (n={len(lst):2d}): KD={scs['kd']:2d} Gv1={scs['genv1_genbiov1']:2d} "
            f"All={scs['alldata1221']:2d} 9s={scs['9source1224']:2d} 11s={scs['11source1226_256k']:2d} "
            f"(Δ11-9={scs['11source1226_256k']-scs['9source1224']:+d})"
        )

    # HLE-Diamond
    meta = load_meta("hle_diamond")
    group = [s for s in rows if s.dataset == "hle_diamond"]
    for field in ("partition", "category"):
        by_f = defaultdict(list)
        for s in group:
            by_f[meta[s][field]].append(s)
        print(f"\n=== HLE-DIAMOND BY {field.upper()} ===")
        out_strata[f"hle_{field}"] = {}
        for k, lst in sorted(by_f.items(), key=lambda kv: -len(kv[1])):
            row_s = {}
            parts = []
            for ln in lanes:
                recs = [get_rec(ln, s) for s in lst]
                sc = sum(x[0] for x in recs)
                ln_cut = sum(1 for x in recs if x[1] == "length")
                emp = sum(1 for x in recs if x[1] == "empty")
                row_s[ln] = dict(score=sc, pct=round(100 * sc / len(lst), 1), length=ln_cut, empty=emp)
                parts.append(f"{sc:3d}({100*sc/len(lst):4.1f}%,L{ln_cut})")
            out_strata[f"hle_{field}"][k] = dict(n=len(lst), lanes=row_s)
            print(f"  {k:28s} (n={len(lst):3d}): " + " | ".join(parts))

    # MMMU-Pro
    meta = load_meta("mmmu_pro")
    group = [s for s in rows if s.dataset == "mmmu_pro"]
    by_sub = defaultdict(list)
    for s in group:
        by_sub[meta[s]["subject"]].append(s)
    print("\n=== MMMU-PRO: Math+Physics (V3带图对口) vs Other 28 subjects ===")
    groups_def = [
        ("Math+Physics (V3带图对口)", lambda sub: sub in {"Math", "Physics"}),
        ("其余 28 学科 (V3无对口图)", lambda sub: sub not in {"Math", "Physics"}),
        (
            "Engineering/Tech/CS",
            lambda sub: sub
            in {
                "Computer_Science",
                "Electronics",
                "Energy_and_Power",
                "Materials",
                "Mechanical_Engineering",
                "Architecture_and_Engineering",
            },
        ),
        (
            "Business/Fin/Econ/Acct",
            lambda sub: sub in {"Accounting", "Economics", "Finance", "Manage", "Marketing"},
        ),
        (
            "Chem/Bio/Med/Health",
            lambda sub: sub
            in {
                "Basic_Medical_Science",
                "Biology",
                "Chemistry",
                "Clinical_Medicine",
                "Diagnostics_and_Laboratory_Medicine",
                "Pharmacy",
                "Public_Health",
            },
        ),
        (
            "Humanities/Art/Design/Soc",
            lambda sub: sub
            in {
                "Agriculture",
                "Art",
                "Art_Theory",
                "Design",
                "Geography",
                "History",
                "Literature",
                "Music",
                "Psychology",
                "Sociology",
            },
        ),
    ]
    for grp_name, pred in groups_def:
        lst = [s for sub, ss in by_sub.items() if pred(sub) for s in ss]
        parts = []
        row_s = {}
        for ln in lanes:
            sc = sum(get_rec(ln, s)[0] for s in lst)
            row_s[ln] = dict(score=sc, pct=round(100 * sc / len(lst), 1))
            parts.append(f"{sc:3d}({100*sc/len(lst):4.1f}%)")
        out_strata[f"mmmu_{grp_name}"] = dict(n=len(lst), lanes=row_s)
        print(f"  {grp_name:28s} (n={len(lst):3d}): " + " | ".join(parts))

    print("\n=== MMMU-PRO PER SUBJECT (sorted by 11source256k - KD) ===")
    out_strata["mmmu_subjects"] = {}
    for sub, lst in sorted(
        by_sub.items(),
        key=lambda kv: sum(get_rec("11source1226_256k", s)[0] - get_rec("kd", s)[0] for s in kv[1]),
    ):
        scs = {ln: sum(get_rec(ln, s)[0] for s in lst) for ln in lanes}
        out_strata["mmmu_subjects"][sub] = dict(n=len(lst), lanes=scs)
        if scs["11source1226_256k"] != scs["kd"] or sub in ("Math", "Physics"):
            print(
                f"  {sub:35s} (n={len(lst):2d}): KD={scs['kd']:2d} All={scs['alldata1221']:2d} "
                f"9s={scs['9source1224']:2d} 11s={scs['11source1226_256k']:2d} "
                f"(ΔvsKD={scs['11source1226_256k']-scs['kd']:+d})"
            )

    # AA-LCR
    meta = load_meta("aa_lcr")
    group = [s for s in rows if s.dataset == "aa_lcr"]
    by_c = defaultdict(list)
    for s in group:
        by_c[meta[s]["document_category"]].append(s)
    print("\n=== AA-LCR BY DOCUMENT CATEGORY ===")
    out_strata["aa_lcr_category"] = {}
    for k, lst in sorted(by_c.items(), key=lambda kv: -len(kv[1])):
        scs = {ln: sum(get_rec(ln, s)[0] for s in lst) for ln in lanes}
        out_strata["aa_lcr_category"][k] = dict(n=len(lst), lanes=scs)
        print(
            f"  {k:28s} (n={len(lst):2d}): KD={scs['kd']:2d} All={scs['alldata1221']:2d} "
            f"9s={scs['9source1224']:2d} 11s={scs['11source1226_256k']:2d} "
            f"(Δ11-9={scs['11source1226_256k']-scs['9source1224']:+d})"
        )

    # AA-OmniScience
    meta = load_meta("aa")
    group = [s for s in rows if s.dataset == "aa"]
    by_d = defaultdict(list)
    for s in group:
        by_d[meta[s]["domain"]].append(s)
    print("\n=== AA-OMNISCIENCE BY DOMAIN ===")
    out_strata["aa_domain"] = {}
    for k, lst in sorted(by_d.items(), key=lambda kv: -len(kv[1])):
        scs = {ln: sum(get_rec(ln, s)[0] for s in lst) for ln in lanes}
        out_strata["aa_domain"][k] = dict(n=len(lst), lanes=scs)
        print(
            f"  {k:36s} (n={len(lst):3d}): KD={scs['kd']:+3d} All={scs['alldata1221']:+3d} "
            f"9s={scs['9source1224']:+3d} 11s={scs['11source1226_256k']:+3d}"
        )

    (EXP / "task-37-general-data-v3-review/strata_analysis.json").write_text(
        json.dumps(out_strata, indent=2, ensure_ascii=False)
    )
    print("\nSaved strata_analysis.json!")


if __name__ == "__main__":
    main()
