"""Apply the approved Task-18 judge replacement to grading and offline replay only."""

import os
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
FRAMEWORK = HERE.parents[1] / "general-rollout"
sys.path.insert(0, str(FRAMEWORK))
from backends import abra
from core import controller, decisions, grade, replay
from core.files import read, sha

ROOT = HERE / "t18-deepseek-1017-kd"
MAIN = ROOT / "t18-deepseek-1017-kd-main"
SCHEDULE = MAIN / "schedule.json"
MANIFEST = "d68cdbaebc6372de55c6aca0124724d2b80039e5c54f0c51494726d20a38548e"
PREVIOUS = dict(service="ds41_metagross_tmp_router", model="deepseek-v4.1-flash-1017",
                quota="suwen-metagross")
JUDGE = dict(service="ds_flash_1214_kd", model="deepseek-v4.1-flash-1214",
             quota=PREVIOUS["quota"])


def grading_input(path):
    data = read(path)
    if path == SCHEDULE:
        abra.require(data["judge"] == PREVIOUS)
        return dict(data, judge=JUDGE)
    return data


def install():
    change = read(ROOT / "checks/judge.json")
    abra.require(
        change["manifest"] == MANIFEST == sha((MAIN / "manifest.json").read_bytes())
        and change["previous"] == PREVIOUS
        and change["judge"] == JUDGE
        and change["entry_sha256"] == sha(Path(__file__).read_bytes())
        and change["endpoint_sha256"] == sha(abra.provider(JUDGE)["baseUrl"].encode())
        and read(SCHEDULE)["judge"] == PREVIOUS
        and read(MAIN / "config.json")["quota"] == JUDGE["quota"]
    )
    # Keep the original campaign and submission manifest intact. The judge
    # request, HTTP service check and replayed model ID use one override.
    grade.read = decisions.read = replay.read = grading_input
    controller.quota = lambda cfg: grade.quota(JUDGE if cfg == PREVIOUS else cfg)


if __name__ == "__main__":
    os.umask(0o077)
    abra.require(len(sys.argv) == 2 and sys.argv[1] in ("run", "certify", "report"))
    install()
    sys.argv.append(str(MAIN))
    runpy.run_path(str(FRAMEWORK / "rollout"), run_name="__main__")
