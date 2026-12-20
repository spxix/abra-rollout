"""Use exactly the same Pi event projection for historical and new answers."""

import sys
from study import OUT, PEER, campaign, ledger, read, freeze, require, sha
from backends import analysis_host
import after
from verify import finish, gates


def replay(model):
    require(model in ("kd", "genv1", "t23"))
    analysis_host.configure(read(PEER / "config.json"))
    cases = ledger.manifest(PEER, campaign.BASE, archived=True)
    lookup = {sha(s.case.encode()): s for s in cases if s.dataset == "deepswe"}
    folders = (
        finish.ev.folder(model)
        if model != "t23"
        else dict.fromkeys(lookup.values(), PEER)
    )
    rows = read(OUT / "results" / f"baseline-{model}.json")
    require(len(rows) == len(lookup) == 113)
    target = OUT / "checks" / ("prior-" + model)
    out = []
    for i in range(0, len(rows), 5):
        part = []
        for entry in rows[i : i + 5]:
            s = lookup[entry["case"]]
            p = target / (entry["archive"] + ".json")
            if p.is_file():
                continue
            a, x = gates.packet(folders[s], s)
            require(
                a["identity"] == entry["identity"]
                and a["artifacts"]["archive_sha256"] == entry["archive"]
            )
            require(
                x["source"]["compactions"] == entry["compact"]
                and len(x["assistants"]) == entry["turns"]
            )
            part.append(
                dict(
                    unit=s.dataset,
                    identity=a["identity"],
                    archive=entry["archive"],
                    sample=s.index,
                    case=entry["case"],
                    key=entry["key"],
                    score=entry["score"],
                    term=entry["term"],
                    label=entry["label"],
                    turns=len(x["assistants"]),
                    model=x["assistants"][0]["model"],
                    answer_hash=x["answer_sha256"],
                    calls=len(x["calls"]),
                    sources=x["source"]["sources"],
                    compact=entry["compact"],
                )
            )
        if part:
            for r, v in zip(part, after.inspect(part), strict=True):
                require(r["archive"] == v["archive"] and r["compact"] == len(v["cuts"]))
                freeze(target / (r["archive"] + ".json"), dict(r, **v))
        for e in rows[i : i + 5]:
            x = read(target / (e["archive"] + ".json"))
            require(
                x["archive"] == e["archive"]
                and x["case"] == e["case"]
                and x["identity"] == e["identity"]
            )
            out.append(x)
        if len(out) % 25 == 0:
            print(model, len(out), flush=True)
    freeze(OUT / "results" / ("checkpoints-" + model + ".json"), out)
    print(model, len(out), sum(len(r["cuts"]) for r in out), flush=True)


if __name__ == "__main__":
    for model in sys.argv[1:]:
        replay(model)
