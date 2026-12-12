"""Run the locked upstream parser in its own dependency environment."""

import json, sys, tempfile
from swebench.harness.constants import KEY_PREDICTION
from swesmith.harness.grading import get_eval_report, read_test_output
from swesmith.profiles import registry


def score(instance, log):
    with tempfile.NamedTemporaryFile("w", encoding="utf8") as f:
        f.write(log)
        f.flush()
        output, found = read_test_output(f.name)
        if not found:
            raise ValueError("missing test boundaries")
        parsed = registry.get_from_inst(instance).log_parser(output)
        if not set(instance["FAIL_TO_PASS"]).intersection(parsed):
            raise ValueError("no observed target tests")
        report = get_eval_report(
            {KEY_PREDICTION: "applied"}, instance, f.name, f2p_only=False
        )
    tests = report["tests_status"]
    counts = {
        k: {status: len(rows) for status, rows in tests[k].items()}
        for k in ("FAIL_TO_PASS", "PASS_TO_PASS")
    }
    if not instance["FAIL_TO_PASS"] or any(
        sum(counts[k].values()) != len(instance[k]) for k in counts
    ):
        raise ValueError("incomplete official report")
    return dict(score=int(report["resolved"]), counts=counts)


if __name__ == "__main__":
    print(json.dumps(score(*json.load(sys.stdin))))
