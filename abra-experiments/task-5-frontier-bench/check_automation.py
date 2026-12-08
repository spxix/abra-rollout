"""Check the FC bridge against the pinned publisher's API in an offline fixture."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from automationbench.domains.hr.tasks import get_hr_zoom_new_hire_orientation_task
from automationbench.runner import compute_allowed_services, strip_none_values
from automationbench.schema.world import WorldState
from automationbench.tools.api import api_fetch

GENERAL = Path(__file__).resolve().parents[3] / "AbraNext/packages/pi/abra-core/general"
row = get_hr_zoom_new_hire_orientation_task()
assert row["example_id"] == 5059
info = row["info"]
if isinstance(info, str):
    info = json.loads(info)
info = strip_none_values(info)
initial = info["initial_state"]
assert "slack" not in compute_allowed_services(initial, [], info["zapier_tools"])
allowed = compute_allowed_services(initial, info["assertions"], info["zapier_tools"])
assert "slack" in allowed
with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    bridge = work / "automation.py"
    shutil.copyfile(GENERAL / bridge.name, bridge)

    def invoke(name, args):
        result = subprocess.run([sys.executable, str(bridge), name], input=json.dumps(args),
                                text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"Fixture bridge failed in {name}")
        return result.stdout

    query = {"method": "GET", "url": "https://slack.com/api/users.list"}
    for services, permitted in [(allowed, True), ([], False)]:
        (work / "initial_state.json").write_text(json.dumps({"initial_state": initial, "allowed_services": services}))
        invoke("init", {})
        expected = WorldState.model_validate_json((work / "world_state.json").read_bytes())
        assert expected.meta.allowed_services == services
        actual = json.loads(invoke("api_fetch", query))
        assert actual == json.loads(api_fetch(expected, **query))
        assert (actual.get("error", {}).get("code") == 401) == (not permitted)
        if permitted:
            assert actual.get("ok") is True
        assert WorldState.model_validate_json((work / "world_state.json").read_bytes()) == expected
    assert invoke("base64_encode", {"text":"Hello!"}) == "SGVsbG8h"
    assert json.loads(invoke("api_search", {"query":"slack users list","top_k":1}))
print("HR 5059 assertion-derived service, native allow/deny, state round trip and all three API tools passed")
