"""Run pinned NeMo Gym verifiers in the Gym interpreter."""

import asyncio, contextlib, io, json, os, subprocess, sys
from pathlib import Path


def score_answer(src, lock, ref, answer):
    from ._closed import TASK, ENV

    official = ENV / "official/verifiable-instructions"
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(
            map(str, [TASK / "upstream/Gym", TASK / "gym-extra", official])
        ),
        NLTK_DATA=str(ENV / "nltk"),
        OPENBLAS_NUM_THREADS="1",
    )
    proc = subprocess.run(
        [TASK / "workplace-env/bin/python", "-B", __file__],
        input=json.dumps([lock["kind"], ref, answer]).encode(),
        capture_output=True,
        env=env,
        timeout=120,
    )
    if proc.returncode:
        raise ValueError("Gym verifier or reference failed")
    return json.loads(proc.stdout)


def response(answer):
    text = dict(type="output_text", text=answer, annotations=[])
    message = dict(
        type="message",
        id="answer",
        role="assistant",
        status="completed",
        content=[text],
    )
    return dict(
        responses_create_params=dict(input=[]),
        response=dict(
            id="rollout",
            created_at=1,
            model="rollout",
            object="response",
            output=[message],
            parallel_tool_calls=False,
            tool_choice="auto",
            tools=[],
        ),
    )


def verify(kind, ref, answer):
    if kind == "structured":
        from resources_servers.structured_outputs import app
        from openapi_schema_validator import OAS31Validator

        config = app.StructuredOutputsResourcesServerConfig.model_construct()
        server = app.StructuredOutputsResourcesServer.model_construct(config=config)
        schema = json.loads(ref["schema_str"])
        server.strictify_schema(schema)
        OAS31Validator.check_schema(schema)
        body = app.StructuredOutputsVerifyRequest.model_validate(
            dict(
                response(answer),
                schema_str=ref["schema_str"],
                schema_type=ref["schema_type"].lower(),
            )
        )
        result = asyncio.run(server.verify(body))
        if result.error_type not in (
            None,
            "empty_response",
            "parse_error",
            "validation_error",
        ) or (
            result.error_type == "validation_error"
            and not result.error_message.startswith("ValidationError:")
        ):
            raise ValueError("schema or verifier error")
        return dict(
            score=int(result.reward),
            label=result.error_type or "pass",
            error_type=result.error_type,
            error_message=result.error_message,
        )
    if kind != "nemotron_if":
        raise ValueError("unknown Gym verifier")
    import nltk
    from langdetect import DetectorFactory
    from resources_servers.instruction_following import app

    DetectorFactory.seed = 0
    nltk.data.find("tokenizers/punkt_tab")
    config = app.InstructionFollowingResourcesServerConfig.model_construct()
    server = app.InstructionFollowingResourcesServer.model_construct(config=config)
    ids = ref["instruction_id_list"]
    if not ids or len(ids) != len(ref["kwargs"]):
        raise ValueError("invalid constraints")
    body = app.InstructionFollowingVerifyRequest.model_validate(
        dict(response(answer), id=0, verifier_metadata=ref)
    )
    result = asyncio.run(server.verify(body))
    if len(result.follow_instruction_list) != len(ids):
        raise ValueError("incomplete verifier evidence")
    return dict(
        score=int(result.reward),
        label="pass" if result.follow_all_instructions else "fail",
        follow_all_instructions=result.follow_all_instructions,
        follow_instruction_list=result.follow_instruction_list,
    )


if __name__ == "__main__":
    with contextlib.redirect_stdout(io.StringIO()):
        result = verify(*json.load(sys.stdin))
    print(json.dumps(result))
