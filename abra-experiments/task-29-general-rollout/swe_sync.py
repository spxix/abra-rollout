"""Use the existing two remote transfer lanes alongside owned subscription rules."""
from swe_mix import *
from collections import defaultdict


def run(worker):
    image_queue.root_for=sync_queue.root_for=route
    out,jobs=sync_queue.setup(11,"sync")
    groups=defaultdict(list)
    for j in jobs:
        if j["group"]!="swe_gym":
            continue
        loc,item,ref=sync_queue.source_info(out,j)
        pin=item["dev"]["manifest"]["sha256"]
        require(ref.endswith("@sha256:"+pin) and pin not in rejected_pins())
        require(m.digest(m.CACHE/"manifests"/pin)=="sha256:"+pin)
        groups[pin].append((loc,j))
    require(len(groups)==35 and sum(map(len,groups.values()))==37)
    if worker=="aliases":
        for pin,records in groups.items():
            if len(records)==1:continue
            first=records[0][0]/"ready.json"
            while not first.exists():time.sleep(4)
            proof=read(first)
            require(proof["digest"]=="sha256:"+pin)
            for loc,j in records[1:]:
                require(sync_queue.publish_one(out,j) in ("done","ready"))
                require(read(loc/"ready.json")["proof"]==proof["proof"])
        return
    require(worker in ("transfer-a","transfer-b"))
    with ledger.locked(TMP/worker):
        while True:
            available=m.published_layers(m.D/"mirror/swe-gym")
            def bytes_needed(pin):
                return sum(x["size"] for x in read(m.CACHE/"manifests"/pin)["layers"] if x["digest"] not in available)
            with m.locked(TMP/"claim"):
                for pin in sorted(groups,key=bytes_needed):
                    loc,j=groups[pin][0]
                    if (loc/"ready.json").exists():continue
                    mark=TMP/"claim"/(pin+".json")
                    if mark.exists() and read(mark)["slot"]!=worker:continue
                    require(not list(subscription.BASE.glob("slot-*/"+pin+"/receipt.json")))
                    freeze(mark,dict(slot=worker,pin=pin))
                    break
                else:return
            print(abra.now(),worker,pin[:12],bytes_needed(pin),flush=True)
            require(sync_queue.publish_one(out,j) in ("ready","done"))
            print(abra.now(),worker,"verified",pin[:12],flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        configure()
        run(sys.argv[1])
    except Exception as e:
        failure(e)
        sys.exit(1)
