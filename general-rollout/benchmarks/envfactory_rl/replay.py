"""Check observed calls in order and compare their effects to the publisher's target."""

import hashlib, json, sys
from bridge import invoke, encode


def run(config, actions):
    states = json.loads(encode(config["initial"]))
    log = []
    for event in actions:
        name, short = event["name"].split("__", 1)
        out, states[name], passed = invoke(
            config["servers"][name], states[name], short, event["args"]
        )
        # bridge.main persists the entire state between calls. Integer keys
        # returned by the server have become strings and now sort lexically.
        states = json.loads(encode(states))
        if (
            "result" in event
            and not event["error"]
            and hashlib.sha256(out.strip().encode()).hexdigest() != event["result"]
        ):
            raise ValueError("replay drift")
        log.append(
            dict(
                name=event["name"],
                args=event["args"],
                result=json.loads(out),
                ok=passed,
            )
        )
    return states, log


def check(ref, events):
    scenario = ref["scenario"]
    actual, log = run(scenario, [e for e in events if not e["error"]])
    used = set()
    for t in ref["targets"]:
        for i, a in enumerate(log):
            if i in used or not a["ok"] or a["name"] != t["name"]:
                continue
            if all(
                k in t["masked"] or a["args"].get(k) == v for k, v in t["args"].items()
            ):
                used.add(i)
                break
    return dict(
        state_ok=actual == ref["expected"],
        calls_ok=len(used) == len(ref["targets"]),
        required=ref["reference_calls"],
        observed=log,
    )


if __name__ == "__main__":
    print(encode(check(*json.load(sys.stdin))))
