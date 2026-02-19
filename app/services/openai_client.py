import json
import re
from dataclasses import dataclass
from typing import Any

from app.config import get_openai_max_model_retries, get_openai_model, get_openai_model_fallbacks


@dataclass
class OpenAICallMeta:
    model_used: str
    attempted_models: list[str]
    fallback_attempted: bool
    parse_attempts: int
    json_repair_used: bool


class OpenAIInvalidJSONError(RuntimeError):
    def __init__(self, message: str, model: str, raw_preview: str, stage: str):
        super().__init__(message)
        self.model = model
        self.raw_preview = raw_preview
        self.stage = stage


class OpenAIRetryExhaustedError(RuntimeError):
    def __init__(self, message: str, attempts: list[dict[str, str]], last_error: Exception | None = None):
        super().__init__(message)
        self.attempts = attempts
        self.last_error = last_error


def _is_retryable_openai_error(exc: Exception) -> bool:
    if isinstance(exc, OpenAIInvalidJSONError):
        return True
    text = str(exc).lower()
    retry_signals = [
        "insufficient_quota",
        "model_not_found",
        "does not exist",
        "rate_limit",
        "429",
        "overloaded",
        "temporarily unavailable",
        "timeout",
        "timed out",
        "connection reset",
        "service unavailable",
        "502",
        "503",
        "504",
    ]
    return any(token in text for token in retry_signals)


def _model_candidates() -> list[str]:
    primary = get_openai_model()
    fallbacks = [m for m in get_openai_model_fallbacks() if m and m != primary]
    max_retries = get_openai_max_model_retries()
    return [primary] + fallbacks[:max_retries]


def _extract_text_from_response(resp: Any) -> str:
    out_text = getattr(resp, "output_text", None)
    if isinstance(out_text, str) and out_text.strip():
        return out_text.strip()

    parts: list[str] = []
    output = getattr(resp, "output", None)
    if isinstance(output, list):
        for item in output:
            content = getattr(item, "content", None)
            if isinstance(content, list):
                for c in content:
                    text_val = getattr(c, "text", None)
                    if isinstance(text_val, str) and text_val.strip():
                        parts.append(text_val.strip())
    return "\n".join(parts).strip()


_FENCE_JSON = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.IGNORECASE | re.DOTALL)


def _extract_balanced_json_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return None


def _parse_response_json(resp: Any, model_name: str) -> tuple[dict[str, Any], str]:
    raw_text = _extract_text_from_response(resp)
    preview = raw_text[:240]
    if not raw_text:
        raise OpenAIInvalidJSONError("Empty model output.", model_name, preview, "empty_output")

    try:
        return json.loads(raw_text), raw_text
    except Exception:
        pass

    fence = _FENCE_JSON.search(raw_text)
    if fence:
        try:
            fenced = fence.group(1).strip()
            return json.loads(fenced), raw_text
        except Exception:
            pass

    balanced = _extract_balanced_json_object(raw_text)
    if balanced:
        try:
            return json.loads(balanced), raw_text
        except Exception:
            pass

    raise OpenAIInvalidJSONError("Model output was not valid JSON.", model_name, preview, "unparseable_output")


def _repair_json_output(client: Any, model_name: str, output_schema: Any, raw_text: str) -> Any:
    repair_payload = {
        "task": "Repair malformed output into strict JSON only.",
        "rules": [
            "Return valid JSON only.",
            "Do not include markdown fences.",
            "Do not include explanatory prose.",
        ],
        "output_schema": output_schema,
        "invalid_output": raw_text[:16000],
    }
    return client.responses.create(
        model=model_name,
        input=[
            {"role": "system", "content": "You repair malformed model output into strict JSON only."},
            {"role": "user", "content": json.dumps(repair_payload)},
        ],
    )


def call_openai_json_with_fallback(
    client: Any,
    system_text: str,
    payload: dict[str, Any],
    *,
    model_candidates: list[str] | None = None,
) -> tuple[dict[str, Any], OpenAICallMeta]:
    candidates = model_candidates or _model_candidates()
    attempts: list[dict[str, str]] = []
    last_error: Exception | None = None
    attempted_models: list[str] = []

    for idx, model_name in enumerate(candidates):
        attempted_models.append(model_name)
        try:
            resp = client.responses.create(
                model=model_name,
                input=[
                    {"role": "system", "content": system_text},
                    {"role": "user", "content": json.dumps(payload)},
                ],
            )
            parse_attempts = 1
            json_repair_used = False
            try:
                parsed, _raw_text = _parse_response_json(resp, model_name)
            except OpenAIInvalidJSONError as parse_exc:
                parse_attempts += 1
                json_repair_used = True
                repair_resp = _repair_json_output(client, model_name, payload.get("output_schema"), parse_exc.raw_preview or "")
                parsed, _ = _parse_response_json(repair_resp, model_name)

            return parsed, OpenAICallMeta(
                model_used=model_name,
                attempted_models=attempted_models,
                fallback_attempted=idx > 0,
                parse_attempts=parse_attempts,
                json_repair_used=json_repair_used,
            )
        except Exception as exc:
            last_error = exc
            attempts.append({"model": model_name, "error": str(exc)})
            if not _is_retryable_openai_error(exc):
                raise

    attempted = ", ".join(m["model"] for m in attempts) if attempts else "none"
    raise OpenAIRetryExhaustedError(
        f"OpenAI model attempts exhausted after trying: {attempted}.",
        attempts=attempts,
        last_error=last_error,
    )
