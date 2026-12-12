import json, sys, yaml
from pathlib import Path
from _gym import response
from resources_servers.equivalence_llm_judge import app


def run(op, ref, text):
    root = Path(app.__file__).parent
    name = "equivalence_llm_judge"
    cfg = yaml.safe_load((root / "configs" / (name + ".yaml")).read_text())[name][
        "resources_servers"
    ][name]
    config = app.LLMJudgeResourcesServerConfig.model_construct(**cfg)
    if op == "verdict":
        label, issues = app._parse_judge_verdict(
            text,
            config.judge_equal_label,
            config.judge_not_equal_label,
            case_insensitive=config.judge_labels_case_insensitive,
        )
        if label is None or "conflicting_verdicts" in issues:
            raise ValueError("ambiguous verdict")
        return dict(
            score=int(label == config.judge_equal_label), label=label, issues=issues
        )
    server = app.LLMJudgeResourcesServer.model_construct(config=config)
    data = response(text)
    data["responses_create_params"]["input"] = ref["input"]
    body = app.LLMJudgeVerifyRequest.model_validate(
        dict(
            data,
            expected_answer=ref["answer"],
            template_metadata=ref["template_metadata"],
        )
    )
    expected = app._extract_expected_answer(body)
    if not expected:
        raise ValueError("missing expected answer")
    question = app._extract_question_text(
        body.responses_create_params, config.question_extract_regex
    )
    pattern = server._get_extraction_regex(body, expected)
    generated = app._extract_last_assistant_text(
        body, pattern, extraction_failure_message=config.msg_extraction_failure
    )
    template = (root / config.judge_prompt_template_fpath).read_text()
    return [
        dict(
            role="user",
            content=template.format(
                question=question, expected_answer=expected, generated_answer=generated
            ),
        )
    ]


if __name__ == "__main__":
    print(json.dumps(run(*json.load(sys.stdin))))
