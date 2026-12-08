"""Resume publication after an acknowledged push becomes visible in ACR."""
import json,os
from deep_replay import HERE,api,replay,save

def main():
    rows={r["id"]:r for r in json.loads((HERE.parent/"task-5-frontier-bench/g2/results.json").read_bytes())}
    acr=api.ACR()
    for audit in HERE.glob("deep/*/audit.json"):
        folder=audit.parent
        ledger=folder/"templates.json"
        if not ledger.exists():continue
        m=json.loads(ledger.read_bytes())
        row=m["items"].get(folder.name,{})
        if not row.get("tag") or row.get("requested") or row["tag"] in m["before_tags"]:continue
        digest=acr.tag(m["repo_id"],row["tag"]).get("digest")
        if not digest:continue
        proof=folder/"publication-readback.json"
        if proof.exists():continue
        save(proof,dict(at=api.now(),digest=digest))
        try:
            replay(rows[folder.name])
            audit.rename(folder/"resolved-publication.json")
        except Exception as exc:
            save(folder/"resume-error.json",dict(at=api.now(),error=type(exc).__name__))
if __name__=="__main__":
    os.umask(0o077)
    main()
