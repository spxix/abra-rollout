"""Reuse Task-10 extraction against the new checkout. Redirect only evidence writes."""

import json, sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "task-10-dind"))
sys.argv.append("--official")
import automation_audit as audit

work = here.parents[2] / ".codex/worktrees" / here.name / "AbraNext"


def save(path, data):
    target = here / "history" / path.name
    with target.open("x") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


audit.save = save
for name, fn in [("fixtures", audit.fixtures), ("pi", audit.validate_pi)]:
    target = here / "history" / ("automation-" + name + ".json")
    if not target.exists():
        try:
            fn(work)
        except Exception as exc:
            sys.exit(name + " " + type(exc).__name__)
