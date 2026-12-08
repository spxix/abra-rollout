"""Defer Infron AutomationBench without changing frozen inputs or dropping pending slots."""
import os
import sys
from datetime import datetime,timezone
import retry
import dispatch
from attempts import OUT,ROOT,read,require,digest

allocate=dispatch.allocate
release=OUT/"resume-automation.json"


def allowed():
    if not release.exists():return False
    evidence=ROOT/"supplement-k31-highspeed"/"reconciliation.json"
    try:
        return (read(release)==dict(highspeed=digest(evidence),resume=True,quota_reviewed=True)
                and read(evidence)["attempts"]==278 and read(evidence)["drained"] is True)
    except (OSError,ValueError,KeyError,TypeError):
        return False


def staged(groups,free):
    active=allowed()
    selected=groups if active else [g for g in groups if g[0]!="automation"]
    waves=allocate(selected,free)
    require(active or all(b!="automation" for b,_ in waves))
    tmp=OUT/"dispatch-stage.tmp"
    tmp.write_bytes(retry.encoded(dict(at=datetime.now(timezone.utc).isoformat(),pid=os.getpid(),
        automation_enabled=active,held_ready=sum(len(g[1]) for g in groups if not active and g[0]=="automation"),
        selected={b:len(ids) for b,ids in waves})))
    tmp.replace(OUT/"dispatch-stage.json")
    return waves


if __name__=="__main__":
    require(sys.argv[1:]==["run"])
    require("from dispatch import TERMINAL, allocate," in retry.ENTRY.read_text())
    dispatch.allocate=staged
    retry.run()
