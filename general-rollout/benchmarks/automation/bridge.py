"""Run inside the isolated evaluation guest, with the pinned AutomationBench installation."""

import json
import os
import sys
from pathlib import Path

from automationbench.schema.world import WorldState
from automationbench.tools.api import API_TOOLS

directory = Path(__file__).parent
state_path = directory / "world_state.json"


def save(world):
    temp = state_path.with_suffix(".tmp")
    temp.write_text(world.model_dump_json())
    os.replace(temp, state_path)


def main():
    operation = sys.argv[1]
    if operation == "init":
        source = json.loads((directory / "initial_state.json").read_bytes())
        world = WorldState.model_validate(source["initial_state"])
        allowed = source["allowed_services"]
        if not set(allowed) <= WorldState.model_fields.keys() - {"meta"}:
            raise ValueError("Unknown service")
        world.meta.allowed_services = allowed
        save(world)
        return
    tools = {tool.__name__: tool for tool in API_TOOLS}
    tool = tools[operation]
    args = {k: v for k, v in json.loads(sys.stdin.read()).items() if v != {}}
    if operation == "api_fetch":
        world = WorldState.model_validate_json(state_path.read_bytes())
        args["world"] = world
    try:
        result = tool(**args)
    except Exception as error:
        # StatefulToolEnv returns error_formatter(error) as ordinary tool content.
        # Loading and saving the world remain infrastructure operations.
        result = str(error)
        print("ABRA_AUTOMATION_TOOL_EXCEPTION", file=sys.stderr)
    finally:
        if operation == "api_fetch":
            save(world)
    print(result, end="")


if __name__ == "__main__":
    main()
