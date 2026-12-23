"""Cross-check finished cohorts and assemble a private, read-back collection."""
from settlement import (HERE, PRIVATE, FRAMEWORK, FIRST, DISPLAY, NEW, d, publish,
                        root_for, read, sha, encoded, require, freeze, write, identities)
from forecast import DOMAIN, CATEGORIES, LEGACY, OLD
from rolling import roots
from core import decisions, grade
from backends import analysis_host
from batch import campaign, ledger
from subscription import failure
from collections import Counter, defaultdict
from statistics import median
import json, os, sys, math, subprocess


def inspect(count):
    require(1 <= count <= 10)
    sources = {k: Counter() for k in FIRST}
    ages, stages, counts = Counter(), Counter(), Counter()
    groups, batches, evidence, examples = {}, [], {}, {}
    keys = defaultdict(set)
    classes = {k: Counter() for k in CATEGORIES}
    lengths = []
    retrieval = defaultdict(Counter)
    budgets = Counter()
    screened = Counter()
    reviews = Counter()
    fingerprints = identities(count)
    for n in range(1, count+1):
        root = root_for(n)
        name = root.name + "-interim"
        check = root / "checks"
        def proof(p):
            evidence[str(p.relative_to(HERE))] = sha(p.read_bytes())
            return read(p)
        c = proof(check / "cohort.json")
        m = proof(check / "interim.json")
        a = proof(check / "formal-dispatch.json")
        coverage = proof(check / "interim-coverage.json")
        v = proof(HERE / "checks" / (name + ".json"))
        screen = proof(root/"post-rollout/whole-v1.1/interim/report.json")
        require(sha(encoded(screen)) == m["screening"])
        screened.update(screen["reasons"])
        active = root/"post-rollout/whole-v1.1"
        frozen = proof(active/"interim/decisions.json")
        require(sha(encoded(frozen)) == screen["decisions_sha256"])
        decisions_by_id = {x["sample_sha256"]:x for x in frozen}
        require(len(frozen) == len(decisions_by_id) == screen["eligible"])
        sealed = set()
        for path in active.glob("sealed/*/decisions.json"):
            prior = proof(path)
            require(sha(encoded([x["sample_sha256"] for x in prior])) == path.parent.name)
            for x in prior:
                key = x["sample_sha256"]
                require(key not in sealed and decisions_by_id[key] == x)
                sealed.add(key)
        reviews["early_candidates"] += len(sealed)
        stats = Counter()
        for end in active.glob("**/attempts/*.end"):
            value = read(end)
            require(end.with_suffix(".start").is_file())
            stats[str(value["status"])] += 1
            for key in ("prompt_tokens","completion_tokens"):
                stats[key] += value.get(key,0)
        require(stats["ok"] == len(list((active/"interim/cache").glob("*.json"))))
        reviews.update(stats)
        for value in c["budgets"].values():
            budgets.update(value)
        for phase in roots(n):
            for name_, spec in campaign.experiment(phase)["shards"].items():
                if not any(DOMAIN[u["dataset"]]=="检索" for u in spec["units"].values()):
                    continue
                b = phase/name_
                manifest = ledger.manifest(b,campaign.BASE,archived=True)
                for sample,row in decisions.effective(b,manifest).items():
                    k = row["item"]
                    if DOMAIN[k]!="检索":
                        continue
                    z = retrieval[k]
                    outcome = row.get("result") or {}
                    label = outcome.get("label")
                    z["rows"] += 1
                    calls = (row.get("trace") or {}).get("calls")
                    if calls is None:
                        # A projection with no tool calls can omit the counter.
                        # Check the archived record before counting a zero.
                        artifact = read(b/sample.path/"answer.json")["artifacts"]
                        raw,_ = grade.original(b,sample,artifact,"answer")
                        require(artifact["identity"]==row["identity"])
                        require(artifact["archive_sha256"]==row["archive_sha256"])
                        calls = len(raw["calls"])
                        require(calls or not raw["tools"])
                        z["archive_counts"] += 1
                    z["tools"] += int(calls>0)
                    z["pending" if row["score"] is None else "full" if row["score"]==1 else
                      label if label in ("format","answer","evidence","content_filter") else "other"] += 1
                    for field in ("em","sp_em","scale_em","answer_correct","citations"):
                        if field in outcome:
                            z[field] += int(outcome[field])
                    if label=="format":
                        examples.setdefault(k+"_format",dict(batch=n,dataset=k,case_sha256=row["case_sha256"],
                                            sample=row["sample"],identity=row["identity"],score=row["score"]))
        t = Counter(c["totals"])
        require(t["reserved"] == a["count"] == 1000 and a.get("new_pilots", 0) == 0)
        require(t["dispatched"] == t["reserved"] and t["pending"] + t["scored"] == t["reserved"])
        require(n == 1 or Counter(a["sources"]) == Counter({k: x["reserved"] for k,x in c["sources"].items()}))
        require(c["identities"] == m["identities"] and c["screening"] == m["screening"])
        require(c["readback"] == sha(encoded(v)) and v["reader"] == d.version())
        if n == count:
            require(fingerprints == m["identities"])
        cov = Counter()
        for k, q in coverage["sources"].items():
            require(set(q).isdisjoint(c["sources"][k]) and q["tracks"] == c["sources"][k]["retained"])
            cov.update(q)
            sources[k].update(q)
        for k, q in c["sources"].items():
            sources[k].update(q)
        loss = sum(map(Counter,c["retention"].values()),Counter())
        stages.update(loss)
        ages.update(c["unresolved"])
        counts.update(t)
        counts.update(cov)
        for field in ("long_final","deep_final","retest","continued","terminal_cut","retained",
                      "pending","loss","screen_excluded","base_excluded","corrected_retest"):
            for k, ex in (coverage["examples"] | c["examples"]).items():
                if k.endswith("/"+field):
                    examples.setdefault(field,dict(batch=n,dataset=k.split("/")[0],**ex))
                    break
        time = {k:x for k,x in c["archive_timing"].items() if k != "phase_evidence"}
        if n > 1:
            time.update(first_accepted=a["first"][0],last_first_accepted=a["last_first_submission"][0])
        require(sum(map(Counter,c["categories"].values()),Counter())==t)
        batches.append(dict(batch=n, totals=t, categories=c["categories"], coverage=cov, stages=loss, timing=time,
                            unresolved=c["unresolved"], usage=m["usage"], costs=m["expenses"]))
        summary = m["training"]
        idx = FRAMEWORK/"experiments"/root.name/"exports"/("training-"+summary["sha256"]+".jsonl")
        d.protected(idx, 0o600)
        require(sha(idx.read_bytes()) == summary["sha256"])
        rows = list(map(json.loads,idx.read_bytes().splitlines()))
        require(len(rows) == t["retained"] == t["full_score"]-t["base_excluded"]-t["screen_excluded"])
        require(t["retained"] == cov["tracks"] == v["totals"]["tracks"] == loss["retained_rows"])
        require(t["supervision_tokens"] == v["totals"]["supervision_tokens"] == loss["retained_supervision"])
        for row in rows:
            refs = d.source(row)
            for k in ("id","session_id","task_id","agenticfs_path","sample_sha256","token_sha256"):
                value = row[k] if k in ("sample_sha256","token_sha256") else refs[k]
                require(value and value not in keys[k])
                keys[k].add(value)
            lengths.append(row["k3"]["supervision_tokens"])
        part = f"part-{n-1:05}.parquet"
        groups[part] = rows
        stage = PRIVATE/name
        d.protected(stage,0o700)
        for k, h in v["hashes"].items():
            d.protected(stage/k,0o600)
            require(d.verify.file_hash(stage/k) == h)
    for k, values in sources.items():
        classes[DOMAIN[k]].update(values)
    for k, values in retrieval.items():
        require(values["rows"] == sources[k]["reserved"] and values["full"] == sources[k]["full_score"])
        require(values["pending"] == sources[k]["pending"])
    require(sum(x["rows"] for x in retrieval.values()) == classes["检索"]["reserved"])
    require(budgets["requests"] == budgets["remaining_verified"]+budgets["no_prior_usage"])
    require(sum(sources.values(),Counter()) == sum(classes.values(),Counter()) == counts)
    require(len(lengths) == counts["retained"] and sum(lengths) == counts["supervision_tokens"])
    require(sum(ages.values()) == counts["pending"] and stages["total_rows"] == count*1000)
    lengths.sort()
    long = dict(median=median(lengths), p95=lengths[math.ceil(.95*len(lengths))-1],
                top_decile=sum(lengths[-math.ceil(.1*len(lengths)):]))
    prior = proof(HERE/"checks"/(OLD+".json"))
    old = {k:prior["sources"][k] for k in LEGACY}
    require(sum(x["tracks"] for x in old.values())==6785)
    require(sum(x["supervision_tokens"] for x in old.values())==51981836)
    return dict(batches=batches, totals=counts, stages=stages, sources=sources, classes=classes,
                budgets=budgets, screening_reasons=screened, review_usage=reviews, retrieval=retrieval,
                unresolved=ages, old=old, supervision_distribution=long, examples=examples,
                identities=fingerprints, evidence=evidence, state="interim"), groups


def combine(summary, groups):
    require(len(groups) == 10 and len(summary["batches"]) == 10 and summary["totals"]["reserved"] == 10000)
    analysis_host.configure(read(root_for(10)/"runtime.json"))
    name = NEW+"-interim"
    lock = d.protect()
    try:
        prior = read(HERE/"checks"/(OLD+"-published.json"))
        require(prior["original"] == d.original() and prior["release"] == OLD)
        require(len(prior["verified"]) == 13 and prior["shared"])
        for base in (d.old.BASE, publish.SHARED):
            publish.check(base/OLD, prior["verified"])
        folder = PRIVATE/name
        folder.mkdir(mode=0o700,exist_ok=True)
        d.protected(folder,0o700)
        for n, part in enumerate(groups,1):
            src = PRIVATE/(root_for(n).name+"-interim")
            refs = PRIVATE/(src.name+"-proofs")/(part+".json")
            d.protected(refs,0o600)
            if not os.path.lexists(folder/part):
                os.link(src/part,folder/part)
            require((folder/part).samefile(src/part))
            write(PRIVATE/(name+"-proofs")/refs.name,refs.read_bytes())
        proof = d.run(groups,name)
        for key in ("tracks","segments","turns","full_tokens","supervision_tokens","images","original_tokens"):
            require(proof["totals"].get(key,0) == summary["totals"][key])
        for k, src in summary["sources"].items():
            for key in ("tracks","segments","turns","full_tokens","supervision_tokens","images"):
                require(proof["sources"].get(k,{}).get(key,0) == src[key])
        document = publish.doc(proof,DOMAIN,DISPLAY,
                "此版本仅供受限区核对，尚未正式发布。2026 年 12 月 22 至 23 日，Gemini 4 Carbon 在高思考档、服务默认采样下完成十批采集，每批 1,000 题。"
                "每题只计首次有效作答。数学和科学含图文推理，检索含财报计算和多源证据定位，指令与对话含多轮交互，编程、软件工程、终端与办公按任务验证代码、环境或文件。"
                "按来源进行规则判分、独立测试或模型裁判。只保留满分、完整、可回放且通过整轨筛选的示范。评分或审阅未决的轨迹均未入选。")
        write(folder/"README.md",document)
        expected = dict(proof["hashes"],**{"README.md":sha(document)})
        require(len(expected) == 13)
        publish.check(folder,expected)
        count = subprocess.check_output(
            [sys.executable, "-B", "-c", publish.EXAMPLE], cwd=folder, stderr=subprocess.DEVNULL
        ).decode().strip()
        require(count == str(proof["totals"]["segments"])+" 段")
        require(d.original() == prior["original"])
        checks = dict(files=len(expected), bytes=sum(p.stat().st_size for p in folder.iterdir()),
                      example_segments=proof["totals"]["segments"],
                      legacy_copies=2, legacy_receipt=sha(encoded(prior)))
        freeze(HERE/"checks/collection.json",dict(summary,readback=sha(encoded(proof)),
               instructions=sha(document),checks=checks))
    finally:
        lock.close()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        result, rows = inspect(int(sys.argv[1]))
        if sys.argv[2:]==["combine"]:
            combine(result,rows)
        print(result["totals"],result["unresolved"],result["supervision_distribution"])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
