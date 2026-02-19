import pytest

from app.services.openai_client import OpenAIInvalidJSONError, OpenAIRetryExhaustedError
from app.services.writer_llm import WriterLLMError, draft_report_sections


def _base_evidence_pack() -> dict:
    return {
        "analysis_plan": {"decision_question": "Should we invest?"},
        "coverage": {"passed": True, "blocking_sections": []},
        "all_source_tags": ["Case PDF p.1", "Review Assumptions"],
    }


def test_writer_maps_invalid_json_exhaustion_to_specific_error(monkeypatch):
    monkeypatch.setattr("app.services.writer_llm.get_openai_api_key", lambda: "test-key")
    monkeypatch.setattr("openai.OpenAI", lambda api_key: object())

    def _raise(*args, **kwargs):
        raise OpenAIRetryExhaustedError(
            "failed",
            attempts=[{"model": "m1", "error": "invalid json"}],
            last_error=OpenAIInvalidJSONError("bad json", "m1", "{}", "unparseable_output"),
        )

    monkeypatch.setattr("app.services.writer_llm._call_openai", _raise)

    with pytest.raises(WriterLLMError) as exc:
        draft_report_sections("case", _base_evidence_pack(), {}, ["DCF"])
    assert exc.value.code == "openai_invalid_json_output"


def test_writer_quality_report_has_parse_and_repair_metadata(monkeypatch):
    monkeypatch.setattr("app.services.writer_llm.get_openai_api_key", lambda: "test-key")
    monkeypatch.setattr("openai.OpenAI", lambda api_key: object())

    responses = [
        (
            {"sections": {"1": ["A (Case PDF p.1)"], "2": ["B (Case PDF p.1)"], "3": ["C (Case PDF p.1)"], "4": ["D (Case PDF p.1)"], "5": ["E (Review Assumptions)"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 2,
                "json_repair_used": True,
            },
        ),
        (
            {"sections": {"1": ["A (Case PDF p.1)"], "2": ["B (Case PDF p.1)"], "3": ["C (Case PDF p.1)"], "4": ["D (Case PDF p.1)"], "5": ["E (Review Assumptions)"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
    ]

    def _fake_call(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr("app.services.writer_llm._call_openai", _fake_call)

    result = draft_report_sections("case", _base_evidence_pack(), {}, ["DCF"])
    assert result.quality_report["parse_attempts_draft"] == 2
    assert result.quality_report["parse_attempts_critique"] == 1
    assert result.quality_report["json_repair_used_draft"] is True
    assert result.quality_report["json_repair_used_critique"] is False


def test_missing_tags_are_auto_fixed(monkeypatch):
    monkeypatch.setattr("app.services.writer_llm.get_openai_api_key", lambda: "test-key")
    monkeypatch.setattr("openai.OpenAI", lambda api_key: object())

    responses = [
        (
            {"sections": {"1": ["A without tags"], "2": ["B without tags"], "3": ["C without tags"], "4": ["D without tags"], "5": ["E without tags"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
        (
            {"sections": {"1": ["A without tags"], "2": ["B without tags"], "3": ["C without tags"], "4": ["D without tags"], "5": ["E without tags"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
    ]

    def _fake_call(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr("app.services.writer_llm._call_openai", _fake_call)

    result = draft_report_sections("case", _base_evidence_pack(), {}, ["DCF"])
    assert result.quality_report["tag_recovery_applied"] is True
    assert result.quality_report["tag_repair_llm_pass_used"] is False
    assert all("(" in row and ")" in row for rows in result.sections.values() for row in rows)


def test_unknown_tags_are_replaced_with_allowed_tags(monkeypatch):
    monkeypatch.setattr("app.services.writer_llm.get_openai_api_key", lambda: "test-key")
    monkeypatch.setattr("openai.OpenAI", lambda api_key: object())

    responses = [
        (
            {"sections": {"1": ["A (Unknown)"], "2": ["B (Unknown)"], "3": ["C (Unknown)"], "4": ["D (Unknown)"], "5": ["E (Unknown)"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
        (
            {"sections": {"1": ["A (Unknown)"], "2": ["B (Unknown)"], "3": ["C (Unknown)"], "4": ["D (Unknown)"], "5": ["E (Unknown)"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
    ]

    def _fake_call(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr("app.services.writer_llm._call_openai", _fake_call)

    result = draft_report_sections("case", _base_evidence_pack(), {}, ["DCF"])
    bad = [row for rows in result.sections.values() for row in rows if "(Unknown)" in row]
    assert not bad
    assert result.quality_report["tag_recovery_applied"] is True


def test_empty_section_gets_placeholder(monkeypatch):
    monkeypatch.setattr("app.services.writer_llm.get_openai_api_key", lambda: "test-key")
    monkeypatch.setattr("openai.OpenAI", lambda api_key: object())

    responses = [
        (
            {"sections": {"1": ["A (Case PDF p.1)"], "2": [], "3": ["C (Case PDF p.1)"], "4": ["D (Case PDF p.1)"], "5": ["E (Review Assumptions)"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
        (
            {"sections": {"1": ["A (Case PDF p.1)"], "2": [], "3": ["C (Case PDF p.1)"], "4": ["D (Case PDF p.1)"], "5": ["E (Review Assumptions)"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
    ]

    def _fake_call(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr("app.services.writer_llm._call_openai", _fake_call)

    result = draft_report_sections("case", _base_evidence_pack(), {}, ["DCF"])
    assert result.sections["2"]
    assert "(" in result.sections["2"][0] and ")" in result.sections["2"][0]


def test_no_allowed_tags_still_fails_on_missing_tags(monkeypatch):
    monkeypatch.setattr("app.services.writer_llm.get_openai_api_key", lambda: "test-key")
    monkeypatch.setattr("openai.OpenAI", lambda api_key: object())

    responses = [
        (
            {"sections": {"1": ["A"], "2": ["B"], "3": ["C"], "4": ["D"], "5": ["E"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
        (
            {"sections": {"1": ["A"], "2": ["B"], "3": ["C"], "4": ["D"], "5": ["E"]}},
            {
                "model_used": "gpt-4.1-mini",
                "attempted_models": ["gpt-4.1-mini"],
                "fallback_attempted": False,
                "parse_attempts": 1,
                "json_repair_used": False,
            },
        ),
    ]

    def _fake_call(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr("app.services.writer_llm._call_openai", _fake_call)
    evidence = _base_evidence_pack()
    evidence["all_source_tags"] = []

    with pytest.raises(WriterLLMError) as exc:
        draft_report_sections("case", evidence, {}, ["DCF"])
    assert exc.value.code == "writer_plan_invalid"
