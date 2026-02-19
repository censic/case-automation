import json

import pytest

from app.services.openai_client import OpenAIInvalidJSONError, OpenAIRetryExhaustedError, call_openai_json_with_fallback


class _FakeResponse:
    def __init__(self, payload: object):
        if isinstance(payload, dict):
            self.output_text = json.dumps(payload)
        elif isinstance(payload, str):
            self.output_text = payload
        else:
            self.output_text = str(payload)


class _FakeResponses:
    def __init__(self, plan: dict[str, list[object]]):
        self.plan = plan

    def create(self, model: str, input: list[dict]):  # noqa: A002
        actions = self.plan.get(model, [])
        if not actions:
            raise RuntimeError(f"No planned action for model={model}")
        action = actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return _FakeResponse(action)


class _FakeClient:
    def __init__(self, plan: dict[str, list[object]]):
        self.responses = _FakeResponses(plan)


def test_call_openai_json_with_fallback_primary_success():
    client = _FakeClient({"m1": [{"ok": True}]})
    parsed, meta = call_openai_json_with_fallback(client, "sys", {"x": 1}, model_candidates=["m1", "m2"])
    assert parsed["ok"] is True
    assert meta.model_used == "m1"
    assert meta.fallback_attempted is False
    assert meta.attempted_models == ["m1"]
    assert meta.parse_attempts == 1
    assert meta.json_repair_used is False


def test_call_openai_json_with_fallback_uses_second_model_after_quota():
    client = _FakeClient(
        {
            "m1": [RuntimeError("Error code: 429 insufficient_quota")],
            "m2": [{"ok": True}],
        }
    )
    parsed, meta = call_openai_json_with_fallback(client, "sys", {"x": 1}, model_candidates=["m1", "m2"])
    assert parsed["ok"] is True
    assert meta.model_used == "m2"
    assert meta.fallback_attempted is True
    assert meta.attempted_models == ["m1", "m2"]
    assert meta.json_repair_used is False


def test_call_openai_json_with_fallback_uses_second_model_after_model_not_found():
    client = _FakeClient(
        {
            "m1": [RuntimeError("Error code: 400 model_not_found")],
            "m2": [{"ok": True}],
        }
    )
    parsed, meta = call_openai_json_with_fallback(client, "sys", {"x": 1}, model_candidates=["m1", "m2"])
    assert parsed["ok"] is True
    assert meta.model_used == "m2"
    assert meta.fallback_attempted is True
    assert meta.attempted_models == ["m1", "m2"]
    assert meta.json_repair_used is False


def test_call_openai_json_with_fallback_parses_fenced_json():
    client = _FakeClient(
        {
            "m1": ["```json\n{\"ok\": true}\n```"],
        }
    )
    parsed, meta = call_openai_json_with_fallback(client, "sys", {"x": 1}, model_candidates=["m1"])
    assert parsed["ok"] is True
    assert meta.json_repair_used is False


def test_call_openai_json_with_fallback_repairs_invalid_json_on_same_model():
    client = _FakeClient(
        {
            "m1": ["not-json", {"ok": True}],
        }
    )
    parsed, meta = call_openai_json_with_fallback(client, "sys", {"output_schema": {"ok": "bool"}}, model_candidates=["m1"])
    assert parsed["ok"] is True
    assert meta.model_used == "m1"
    assert meta.parse_attempts == 2
    assert meta.json_repair_used is True


def test_call_openai_json_with_fallback_moves_to_next_model_after_failed_repair():
    client = _FakeClient(
        {
            "m1": ["bad output", "still bad output"],
            "m2": [{"ok": True}],
        }
    )
    parsed, meta = call_openai_json_with_fallback(client, "sys", {"output_schema": {"ok": "bool"}}, model_candidates=["m1", "m2"])
    assert parsed["ok"] is True
    assert meta.model_used == "m2"
    assert meta.fallback_attempted is True


def test_call_openai_json_with_fallback_non_retryable_raises_immediately():
    client = _FakeClient(
        {
            "m1": [RuntimeError("invalid_request_error bad schema")],
            "m2": [{"ok": True}],
        }
    )
    with pytest.raises(RuntimeError, match="invalid_request_error"):
        call_openai_json_with_fallback(client, "sys", {"x": 1}, model_candidates=["m1", "m2"])


def test_call_openai_json_with_fallback_exhausts_retryable_models():
    client = _FakeClient(
        {
            "m1": [RuntimeError("Error code: 429 insufficient_quota")],
            "m2": [RuntimeError("rate_limit exceeded")],
        }
    )
    with pytest.raises(OpenAIRetryExhaustedError):
        call_openai_json_with_fallback(client, "sys", {"x": 1}, model_candidates=["m1", "m2"])


def test_call_openai_json_with_fallback_raises_invalid_json_when_single_model_repair_fails():
    client = _FakeClient(
        {
            "m1": ["bad output", "still bad output"],
        }
    )
    with pytest.raises(OpenAIRetryExhaustedError) as exc:
        call_openai_json_with_fallback(client, "sys", {"output_schema": {"ok": "bool"}}, model_candidates=["m1"])
    assert isinstance(exc.value.last_error, OpenAIInvalidJSONError)
