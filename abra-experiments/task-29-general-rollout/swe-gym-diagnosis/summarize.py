"""Read only the sealed arm outputs. Never writes scores or changes Task-29."""
from collections import Counter
import csv,io,json,hashlib,sys,os
from pathlib import Path

D=Path(__file__).resolve().parent
E=D/"evidence"
PRIVATE=D.parents[2]/".data/processed/general-rollout/experiments"
def read(p):return json.loads(p.read_bytes())
def digest(raw):return hashlib.sha256(raw).hexdigest()
arms=("nop","oracle","model")

def persist(name, data):
    f=D/name
    if f.is_file():
        assert f.read_bytes()==data
    else:
        with f.open("xb") as stream:stream.write(data)

def export(rows):
    out=io.StringIO(newline="")
    table=csv.writer(out)
    head=["题目指纹","题源","仓库","原始未决原因","原始模型验证结果完整复现"]
    for title in ["原版","官方答案","已有补丁"]:
        head.extend(title+col for col in ["验证阶段","修复目标通过数","修复目标总数","回归失败数","回归缺失数","回归总数"])
    head.extend(["三组缺失名称相同","三组完整名称集合相同","一对一名称数","一对多名称数","找不到对应名称数",
                 "对应完整测试通过数","对应完整测试预期失败数","涉及非通过状态的短名称数","补丁冲突类型","冲突路径受模型修改且未恢复",
                 "原版 Run ID","官方答案 Run ID","已有补丁 Run ID"])
    table.writerow(head)
    tf=lambda t:"" if t is None else ("是" if t else "否")
    for key,row in sorted(rows.items(),key=lambda pair:(pair[1]["group"],pair[1]["repo"],pair[0])):
        parts=[key,"原十批" if row["group"]=="prior" else "增补批",row["repo"],
               "测试目标不符" if row["issue"]=="test_target_mismatch" else "官方测试补丁应用失败",tf(row["original_result_reproduced"])]
        for name in arms:
            r=row["arms"][name]["result"]
            a,b=r.get("f2p",{}),r.get("p2p",{})
            parts.extend([r.get("error") or "已执行测试",a.get("passed"),a.get("total"),b.get("fail"),b.get("missing"),b.get("total")])
        diag=row["arms"]["model"]["diagnostics"]
        c=diag.get("classes",{})
        h=diag.get("matched_status",{})
        fails=diag.get("conflicts",[])
        parts.extend([tf(row.get("same_missing")),tf(row.get("same_matches")),c.get("unique"),c.get("ambiguous"),c.get("no_token"),
                      h.get("PASSED",0) if c else None,h.get("XFAIL",0) if c else None,c.get("nonpass"),
                      " / ".join(x["reason"] for x in fails),tf(all(x["touched"] and not x["restored"] for x in fails)) if fails else None])
        parts.extend(row["arms"][name]["identity"]["run"] for name in arms)
        assert len(head)==len(parts)
        table.writerow(parts)
    persist("cases.csv",out.getvalue().encode("utf-8-sig"))

def evidence(key,arm):
    r=E/("t29-compare-"+key+"-"+arm)
    if not (r/"settled.json").exists():return
    x=read(r/"settled.json")
    assert x["case"]==key and x["arm"]==arm and x["model_calls"]==0 and x["cleanup"]=="completed"
    rid=x["identity"]["run"]
    run=r/"runs"/rid
    rec=read(run/"receipt.json")
    assert rec["kind"]=="verify" and len(rec["ids"])==1
    proof=run/(rec["ids"][0]+".validated.json")
    assert x["verified"]==digest(proof.read_bytes())
    raw=(PRIVATE/r.name/"swe_gym"/key/"sample_1/verify"/rid/"files/result.json").read_bytes()
    assert digest(raw)==x["digest"]==read(proof)["files"]["result.json"]
    recorded=json.loads(raw)
    assert recorded["result"]==x["result"]
    return x

def compare():
    scope=read(E/"scope.json")
    totals=Counter()
    rows={}
    for key,src in scope.items():
        group="supplement" if src["shard"].startswith("t29-b11") else "prior"
        result={arm:evidence(key,arm) for arm in arms}
        totals["sessions"]+=sum(x is not None for x in result.values())
        if not all(result.values()):continue
        row=rows[key]=dict(group=group,repo=src["repo"],source=src["source"],issue=src["issue"],arms=result)
        model=result["model"]
        totals["complete"]+=1
        row["original_result_reproduced"]=src["original"]==model["result"]
        totals["exact_model_replay"]+=int(row["original_result_reproduced"])
        if src["issue"]=="test_target_mismatch":
            totals["mismatch"]+=1
            row["same_missing"]=len({x["diagnostics"]["missing_set"] for x in result.values()})==1
            row["same_matches"]=len({x["diagnostics"]["matching_sets"] for x in result.values()})==1
            totals["identical_missing"]+=row["same_missing"]
            totals["identical_matches"]+=row["same_matches"]
            for arm,x in result.items():
                diag=x["diagnostics"]
                raw=x["result"]
                totals[arm+"_missing"]+=raw.get("p2p",{}).get("missing",0)
                totals[arm+"_target_fail_cases"]+=int(bool(raw.get("f2p",{}).get("fail")))
                totals[arm+"_regression_fail_cases"]+=int(bool(raw.get("p2p",{}).get("fail")))
                for k,n in diag.get("classes",{}).items():totals[arm+"_"+k]+=n
                for k,n in diag.get("matched_status",{}).items():totals[arm+"_hit_"+k]+=n
            print(group,src["repo"].split("/")[-1],key[:6],row["same_missing"],row["same_matches"],
                  [(x["result"].get("f2p",{}).get("fail"),x["result"].get("p2p",{}).get("fail"),x["result"].get("p2p",{}).get("missing")) for x in result.values()],
                  model["diagnostics"].get("classes",{}).get("ambiguous"),row["original_result_reproduced"])
        else:
            totals["patch"]+=1
            row["model_only_conflict"]=(model["result"].get("error")=="test_patch"
                                          and all("p2p" in result[k]["result"] for k in ("nop","oracle")))
            totals["model_only_conflict"]+=row["model_only_conflict"]
            print(group,src["repo"].split("/")[-1],key[:6],
                  [x['result'].get('error') or x['result'].get('label') for x in result.values()],
                  [{k:v for k,v in val.items() if k!="file"} for val in model["diagnostics"].get("conflicts",[])])
    print(dict(totals))
    if "--seal" in sys.argv:
        assert len(rows)==21 and totals["sessions"]==63
        assert len(list(E.glob("*/runs/*/receipt.json")))==63
        for k in ("run","session","task"):
            assert len({x["identity"][k] for r in rows.values() for x in r["arms"].values()})==63
        stats=dict(total=totals,sample_scope=digest((E/"scope.json").read_bytes()),
                   preflight=[p.name for p in (E/"checks").glob("*.json") if read(p)["submission"]],
                   model_calls=0,cleanup_completed=63,cases=rows)
        data=(json.dumps(stats,indent=2,ensure_ascii=False,sort_keys=True)+"\n").encode()
        persist("comparison.json",data)
        export(rows)

if __name__=="__main__":
    os.umask(0o077)
    compare()
