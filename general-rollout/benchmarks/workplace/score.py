"""Use the same NeMo Gym verifier for the live session and archived actions."""

import asyncio, contextlib, io, json, sys
from types import SimpleNamespace


def verify(server, request, ref, actions):
    from resources_servers.workplace_assistant import app as gym

    output = [
        dict(type="function_call", call_id=str(i), **a) for i, a in enumerate(actions)
    ]
    response = dict(
        id="rollout",
        created_at=1,
        model="rollout",
        object="response",
        output=output,
        parallel_tool_calls=False,
        tool_choice="auto",
        tools=[],
    )
    body = gym.WorkbenchVerifyRequest.model_validate(dict(ref, response=response))
    reward = asyncio.run(server.verify(request, body)).reward
    if reward not in (0, 1):
        raise ValueError("invalid Gym reward")
    return int(reward)


def score(ref, evidence):
    from resources_servers.workplace_assistant import app as gym

    server = gym.WorkbenchResourcesServer.model_construct(session_id_to_tool_env={})
    request = SimpleNamespace(session={gym.SESSION_ID_KEY: "replay"})
    return verify(server, request, ref, evidence["actions"])


if __name__ == "__main__":
    with contextlib.redirect_stdout(io.StringIO()):
        reward = score(*json.load(sys.stdin))
    print(reward)
