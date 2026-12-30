"""Only reviewed identifiers and bounded numeric metadata may reach a public error."""

import re, traceback, uuid
from pathlib import Path


class InconclusiveVerifier(ValueError):
    """An archived publisher test lacks a verdict. Isolate only this sample."""

    def __init__(self, tag):
        if tag not in {"test_collection_error", "test_patch_conflict", "missing_official_files", "invalid_test_results",
                       "inconsistent_test_counts", "no_test_execution", "test_target_mismatch",
                       "inconsistent_publisher_verdict", "malformed_publisher_evidence",
                       "math_reference", "math_runtime", "math_timeout",
                       "nemotron_reference", "nemotron_review",
                       "science_review", "science_format", "science_rubric"}:
            raise ValueError("unknown publisher verifier tag")
        self.tag = tag
        super().__init__(tag)


class RolloutError(ValueError):
    codes = {
        "platform_identity",
        "invalid_config",
        "protocol_drift",
        "archive_identity",
        "quota_paused",
        "ledger_conflict",
        "invalid_sample",
        "transport",
    }
    stages = {
        "preflight",
        "prepare",
        "submit",
        "poll",
        "archive",
        "audit",
        "grade",
        "export",
        "retire",
        "manifest",
    }
    fields = {
        "mode",
        "isolation_mode",
        "owner",
        "tenant",
        "revision",
        "commit",
        "image",
        "slots",
        "limits",
        "resources",
        "thinking_level",
        "sampling_params",
        "model_profile",
        "samples_per_case",
        "service_slots",
        "schedule",
        "manifest",
        "credential",
    }

    def __init__(self, code, stage, *, field=None, status=None, run=None, index=None):
        if (
            code not in self.codes
            or stage not in self.stages
            or (field is not None and field not in self.fields)
        ):
            raise ValueError("unregistered error")
        parts = [code, stage]
        if field:
            parts.append("field=" + field)
        self.http_status = (
            status if type(status) is int and 100 <= status <= 599 else None
        )
        if self.http_status is not None:
            parts.append(f"http={self.http_status}")
        if type(index) is int and 0 < index <= 10**7:
            parts.append(f"index={index}")
        if run is not None:
            parts.append("run=" + str(uuid.UUID(run)))
        super().__init__(" ".join(parts))


def public(exc):
    if type(exc) is RolloutError:
        return str(exc)
    frames = traceback.extract_tb(exc.__traceback__)
    base = Path(__file__).resolve().parents[1]
    location = ""
    for frame in reversed(frames):
        path = Path(frame.filename).resolve()
        if path.is_relative_to(base) and re.fullmatch(
            r"[A-Za-z_][A-Za-z_0-9]*(?:[.]py)?", path.name
        ):
            location = f" {path.name}:{frame.lineno}"
            break
    name = type(exc).__name__
    return (name if re.fullmatch(r"[A-Za-z]{1,50}", name) else "Error") + location
