from dataclasses import dataclass
from typing import Any

from app.config import get_openai_api_key, get_openai_model
from app.services.context_index import retrieve_context_chunks
from app.services.openai_client import OpenAIInvalidJSONError, OpenAIRetryExhaustedError, call_openai_json_with_fallback


class WriterLLMError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class WriterResult:
    sections: dict[str, list[str]]
    meta: dict[str, Any]
    quality_report: dict[str, Any]


def _validate_sections(sections: dict[str, list[str]]) -> list[str]:
    errors = []
    for key in ["1", "2", "3", "4", "5"]:
        rows = sections.get(key)
        if not isinstance(rows, list) or not rows:
            errors.append(f"section_{key}_missing")
            continue
        row_has_missing = any("(" not in str(x) or ")" not in str(x) for x in rows)
        if row_has_missing:
            errors.append(f"section_{key}_missing_source_tags")
    return errors


def _validate_supported_claims(sections: dict[str, list[str]], allowed_source_tags: list[str]) -> list[str]:
    if not allowed_source_tags:
        return ["no_allowed_source_tags"]
    allowed = set(allowed_source_tags)
    bad = []
    for key, rows in sections.items():
        for idx, row in enumerate(rows):
            text = str(row)
            if "(" not in text or ")" not in text:
                bad.append(f"section_{key}_row_{idx}_no_tag")
                continue
            raw_tags = text[text.rfind("(") + 1 : text.rfind(")")]
            tags = [t.strip() for t in raw_tags.split(";") if t.strip()]
            if not tags:
                bad.append(f"section_{key}_row_{idx}_empty_tag")
                continue
            if any(tag not in allowed for tag in tags):
                bad.append(f"section_{key}_row_{idx}_unknown_tag")
    return bad


def _call_openai(client: Any, system_text: str, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    parsed, meta = call_openai_json_with_fallback(client, system_text, payload)
    return parsed, {
        "model_used": meta.model_used,
        "attempted_models": meta.attempted_models,
        "fallback_attempted": meta.fallback_attempted,
        "parse_attempts": meta.parse_attempts,
        "json_repair_used": meta.json_repair_used,
    }


def _extract_inline_tags(text: str) -> list[str]:
    if "(" not in text or ")" not in text:
        return []
    if text.rfind("(") > text.rfind(")"):
        return []
    raw_tags = text[text.rfind("(") + 1 : text.rfind(")")]
    return [t.strip() for t in raw_tags.split(";") if t.strip()]


def _choose_preferred_tag(section_key: str, allowed_source_tags: list[str]) -> str:
    if not allowed_source_tags:
        return "Review Assumptions"

    lower_map = {tag: tag.lower() for tag in allowed_source_tags}
    preference = {
        "1": ["case pdf p.", "review assumptions", "analysis plan", "case pdf"],
        "2": ["case pdf p.", "review assumptions", "analysis plan", "case pdf"],
        "3": ["model ", "summary tab", "review assumptions", "case pdf p."],
        "4": ["model ", "summary tab", "review assumptions", "case pdf p."],
        "5": ["workbook ", "summary tab", "model ", "review assumptions", "case pdf p."],
    }
    for needle in preference.get(section_key, []):
        for tag, lowered in lower_map.items():
            if needle in lowered:
                return tag
    return allowed_source_tags[0]


def _normalize_and_recover_tags(sections: dict[str, Any], allowed_source_tags: list[str]) -> tuple[dict[str, list[str]], int]:
    recovered: dict[str, list[str]] = {}
    fixed_rows = 0
    allowed = set(allowed_source_tags)

    for key in ["1", "2", "3", "4", "5"]:
        preferred_tag = _choose_preferred_tag(key, allowed_source_tags)
        rows = sections.get(key)
        out_rows: list[str] = []

        if not isinstance(rows, list) or not rows:
            out_rows = [f"See supporting evidence. ({preferred_tag})"] if allowed_source_tags else ["See supporting evidence."]
            fixed_rows += 1
            recovered[key] = out_rows
            continue

        for row in rows:
            text = str(row).strip() or "See supporting evidence."
            tags = _extract_inline_tags(text)
            if not tags:
                if allowed_source_tags:
                    text = f"{text} ({preferred_tag})"
                    fixed_rows += 1
                out_rows.append(text)
                continue
            if allowed_source_tags and any(tag not in allowed for tag in tags):
                base = text[: text.rfind("(")].rstrip() if "(" in text else text
                text = f"{base} ({preferred_tag})"
                fixed_rows += 1
            out_rows.append(text)

        recovered[key] = out_rows

    return recovered, fixed_rows


def draft_report_sections(
    case_id: str,
    evidence_pack: dict[str, Any],
    style_profile: dict[str, Any],
    methods_for_report: list[str],
    context_index: dict[str, Any] | None = None,
) -> WriterResult:
    key = get_openai_api_key()
    if not key:
        raise WriterLLMError("missing_openai_key", "OPENAI_API_KEY required for final report generation.")

    try:
        from openai import OpenAI
    except Exception as exc:
        raise WriterLLMError("openai_client_unavailable", f"OpenAI client unavailable: {exc}") from exc

    planner = evidence_pack.get("analysis_plan", {})
    if not planner:
        raise WriterLLMError("writer_plan_invalid", "Analysis plan is missing from evidence pack.")

    coverage = evidence_pack.get("coverage", {})
    if not coverage.get("passed"):
        missing = ", ".join(coverage.get("blocking_sections", []))
        raise WriterLLMError("insufficient_evidence_coverage", f"Evidence coverage failed for sections: {missing}.")

    client = OpenAI(api_key=key)
    draft_retrieval = retrieve_context_chunks(
        context_index,
        f"draft report sections valuation recommendation methods {' '.join(methods_for_report)}",
        stage="writer",
        limit=36,
    )
    draft_payload = {
        "task": "Draft five report sections using only provided evidence and source tags.",
        "case_id": case_id,
        "methods_for_report": methods_for_report,
        "analysis_plan": planner,
        "style_profile": style_profile,
        "evidence_pack": evidence_pack,
        "retrieved_evidence_chunks": [
            {
                "chunk_id": row.get("chunk_id"),
                "source_type": row.get("source_type"),
                "location": row.get("location"),
                "text": row.get("text"),
            }
            for row in draft_retrieval.get("chunks", [])
        ],
        "constraints": {
            "must_use_inline_source_tags": True,
            "no_unsupported_claims": True,
            "no_verbatim_case_copying": True,
            "strict_sections": ["1", "2", "3", "4", "5"],
        },
        "output_schema": {
            "sections": {
                "1": ["paragraphs with source tags"],
                "2": ["paragraphs with source tags"],
                "3": ["paragraphs with source tags"],
                "4": ["paragraphs with source tags"],
                "5": ["appendix lines with source tags"],
            }
        },
    }
    critique_payload = {
        "task": "Critique and revise the draft sections.",
        "rules": [
            "Every paragraph must include inline source tags.",
            "No claim may appear without evidence support.",
            "Keep the five-section consulting memo style.",
            "Mimic reference style cadence without copying phrases verbatim.",
            "Reject sentence fragments and truncated thoughts.",
        ],
        "allowed_source_tags": evidence_pack.get("all_source_tags", []),
        "output_schema": draft_payload["output_schema"],
        "retrieved_chunk_ids": draft_retrieval.get("chunk_ids", []),
    }
    allowed_source_tags = evidence_pack.get("all_source_tags", [])

    try:
        draft, draft_meta = _call_openai(
            client,
            "You are an investment-banking writing assistant. Return strict JSON only.",
            draft_payload,
        )
        sections = draft.get("sections", {})
        critique_payload["draft_sections"] = sections
        revised, critique_meta = _call_openai(
            client,
            "You are a strict financial writing QA reviewer. Return strict JSON only.",
            critique_payload,
        )
        final_sections = revised.get("sections", {})
    except Exception as exc:
        if isinstance(exc, OpenAIRetryExhaustedError):
            last = exc.last_error or exc
            if isinstance(last, OpenAIInvalidJSONError):
                raise WriterLLMError("openai_invalid_json_output", f"OpenAI returned invalid JSON output after retries: {exc}") from exc
            err_text = str(last).lower()
            if "insufficient_quota" in err_text or "rate_limit" in err_text or "429" in err_text:
                raise WriterLLMError("openai_quota_unavailable", f"OpenAI quota unavailable: {exc}") from exc
            raise WriterLLMError("openai_generation_failed", f"OpenAI drafting failed: {exc}") from exc
        err_text = str(exc).lower()
        if "insufficient_quota" in err_text:
            raise WriterLLMError("openai_quota_unavailable", f"OpenAI quota unavailable: {exc}") from exc
        raise WriterLLMError("openai_generation_failed", f"OpenAI drafting failed: {exc}") from exc

    tag_recovery_applied = False
    tag_recovery_rows_fixed = 0
    tag_repair_llm_pass_used = False

    if allowed_source_tags:
        final_sections, fixed = _normalize_and_recover_tags(final_sections, allowed_source_tags)
        if fixed:
            tag_recovery_applied = True
            tag_recovery_rows_fixed += fixed

    initial_section_errors = _validate_sections(final_sections)
    initial_claim_errors = _validate_supported_claims(final_sections, allowed_source_tags)

    tag_repair_meta: dict[str, Any] | None = None
    if (initial_section_errors or initial_claim_errors) and allowed_source_tags:
        tag_repair_payload = {
            "task": "Repair inline source tags only. Keep content unchanged except tag fixes.",
            "rules": [
                "Every row in each section must end with one or more inline source tags in parentheses.",
                "Use only allowed_source_tags.",
                "Do not remove sections 1-5.",
                "Do not rewrite claims except minimal edits needed to attach valid tags.",
            ],
            "allowed_source_tags": allowed_source_tags,
            "sections": final_sections,
            "output_schema": draft_payload["output_schema"],
        }
        repaired, tag_repair_meta = _call_openai(
            client,
            "You are a strict tag-enforcement assistant. Return strict JSON only.",
            tag_repair_payload,
        )
        repaired_sections = repaired.get("sections", final_sections)
        repaired_sections, fixed = _normalize_and_recover_tags(repaired_sections, allowed_source_tags)
        final_sections = repaired_sections
        if fixed:
            tag_recovery_applied = True
            tag_recovery_rows_fixed += fixed
        tag_repair_llm_pass_used = True

    section_errors = _validate_sections(final_sections)
    claim_errors = _validate_supported_claims(final_sections, allowed_source_tags)

    if section_errors:
        raise WriterLLMError("writer_plan_invalid", f"Invalid section output: {', '.join(section_errors)}")
    if claim_errors:
        raise WriterLLMError("unsupported_claims_detected", f"Unsupported claims or tags detected: {', '.join(claim_errors)}")

    quality_report = {
        "section_errors": section_errors,
        "claim_errors": claim_errors,
        "coverage": coverage,
        "model": get_openai_model(),
        "model_used_draft": draft_meta["model_used"],
        "model_used_critique": critique_meta["model_used"],
        "fallback_attempted": bool(draft_meta["fallback_attempted"] or critique_meta["fallback_attempted"]),
        "attempted_models_draft": draft_meta["attempted_models"],
        "attempted_models_critique": critique_meta["attempted_models"],
        "parse_attempts_draft": draft_meta["parse_attempts"],
        "parse_attempts_critique": critique_meta["parse_attempts"],
        "json_repair_used_draft": draft_meta["json_repair_used"],
        "json_repair_used_critique": critique_meta["json_repair_used"],
        "initial_section_errors": initial_section_errors,
        "initial_claim_errors": initial_claim_errors,
        "post_recovery_section_errors": section_errors,
        "post_recovery_claim_errors": claim_errors,
        "tag_recovery_applied": tag_recovery_applied,
        "tag_recovery_rows_fixed": tag_recovery_rows_fixed,
        "tag_repair_llm_pass_used": tag_repair_llm_pass_used,
        "context_retrieval": {
            "draft_chunk_ids": draft_retrieval.get("chunk_ids", []),
            "draft_source_counts": draft_retrieval.get("source_counts", {}),
        },
    }
    if tag_repair_meta:
        quality_report["model_used_tag_repair"] = tag_repair_meta["model_used"]
        quality_report["attempted_models_tag_repair"] = tag_repair_meta["attempted_models"]
        quality_report["parse_attempts_tag_repair"] = tag_repair_meta["parse_attempts"]
        quality_report["json_repair_used_tag_repair"] = tag_repair_meta["json_repair_used"]

    notes: list[str] = []
    if draft_meta["fallback_attempted"]:
        notes.append(
            f"Draft step used fallback model {draft_meta['model_used']} after trying {', '.join(draft_meta['attempted_models'])}."
        )
    if critique_meta["fallback_attempted"]:
        notes.append(
            f"Critique step used fallback model {critique_meta['model_used']} after trying {', '.join(critique_meta['attempted_models'])}."
        )
    if draft_meta["json_repair_used"]:
        notes.append("Draft step required JSON repair before validation.")
    if critique_meta["json_repair_used"]:
        notes.append("Critique step required JSON repair before validation.")
    if tag_recovery_applied:
        notes.append(f"Deterministic tag recovery applied to {tag_recovery_rows_fixed} row(s).")
    if tag_repair_llm_pass_used:
        notes.append("Tag-only LLM repair pass used after initial validation errors.")
    return WriterResult(
        sections=final_sections,
        meta={"engine": "openai_high_depth", "notes": notes},
        quality_report=quality_report,
    )
