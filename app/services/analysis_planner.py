import re
from typing import Any

from app.config import get_openai_api_key
from app.services.context_index import retrieve_context_chunks
from app.services.openai_client import call_openai_json_with_fallback


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_DISCLAIMER_PATTERNS = [
    re.compile(r"prepared this case solely as a basis for class discussion", re.I),
    re.compile(r"for the exclusive use of", re.I),
    re.compile(r"this document is authorized for use only", re.I),
    re.compile(r"harvard business school", re.I),
]


def _clean_page_text(text: str) -> str:
    line = re.sub(r"\s+", " ", (text or "")).strip()
    if not line:
        return ""
    for pat in _DISCLAIMER_PATTERNS:
        if pat.search(line):
            return ""
    return line


def _extract_case_summary(pdf_extract: dict[str, Any]) -> str:
    snippets: list[str] = []
    for page in pdf_extract.get("pages", []):
        text = _clean_page_text(page.get("text", ""))
        if not text:
            continue
        for sentence in _SENTENCE_SPLIT.split(text):
            s = sentence.strip()
            if len(s) < 60:
                continue
            snippets.append(s)
            if len(snippets) >= 12:
                return " ".join(snippets)
    return " ".join(snippets)


def _default_plan(excel_scan: dict[str, Any], pdf_extract: dict[str, Any]) -> dict[str, Any]:
    page_count = int(pdf_extract.get("page_count", 0))
    sheets = [s.get("name", "") for s in excel_scan.get("sheets", []) if s.get("name")]
    return {
        "decision_question": "Should Sterling proceed with the transaction based on risk-adjusted value creation?",
        "key_questions": [
            "Does the acquisition generate positive NPV versus purchase price?",
            "Which valuation methods are supported by case evidence?",
            "How sensitive is value to WACC, terminal assumptions, and operating drivers?",
            "Should expansion economics change the recommendation?",
        ],
        "required_analyses": [
            "Build DCF with explicit UFCF bridge and terminal value.",
            "Assess comparables relevance and include only if evidence supports it.",
            "Evaluate capital structure assumptions for WACC and financing risk.",
            "Run sensitivity grid for value-dominant assumptions.",
        ],
        "required_inputs": [
            {"name": "purchase_price", "expected_source": "Case PDF"},
            {"name": "capital_mix", "expected_source": "Case PDF"},
            {"name": "tax_rate", "expected_source": "Case PDF"},
            {"name": "risk_free_rate", "expected_source": "Case PDF"},
            {"name": "market_risk_premium", "expected_source": "Case PDF"},
            {"name": "beta_selection", "expected_source": "Case Excel"},
            {"name": "pro_forma_forecast", "expected_source": "Case Excel"},
        ],
        "method_inclusion_rationale": {
            "DCF": "Core method for intrinsic valuation and investment decision.",
            "Trading Comps": "Use only if peer multiples can be grounded in the case exhibits.",
            "Transaction Comps": "Use only if precedent transaction context exists in the case data.",
            "LBO": "Use only when financing structure and sponsor-style return framing are present.",
        },
        "metadata": {
            "planner_engine": "deterministic_default",
            "sheet_names": sheets,
            "pdf_page_count": page_count,
        },
    }


def build_analysis_plan(
    case_id: str,
    pdf_extract: dict[str, Any],
    excel_scan: dict[str, Any],
    style_profile_summary: dict[str, Any] | None = None,
    context_index: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    style_profile_summary = style_profile_summary or {}
    openai_key = get_openai_api_key()
    if not openai_key:
        warnings.append("OPENAI_API_KEY missing; using deterministic analysis plan.")
        return _default_plan(excel_scan, pdf_extract), warnings

    case_summary = _extract_case_summary(pdf_extract)
    retrieval = retrieve_context_chunks(
        context_index,
        "valuation planning dcf assumptions wacc debt growth method selection",
        stage="planner",
        limit=28,
    )
    prompt = {
        "task": "Build a case-specific valuation workplan before writing. Return strict JSON only.",
        "case_id": case_id,
        "case_summary": case_summary[:12000],
        "excel_scan": excel_scan,
        "style_profile_summary": style_profile_summary,
        "retrieved_evidence_chunks": [
            {
                "chunk_id": row.get("chunk_id"),
                "source_type": row.get("source_type"),
                "location": row.get("location"),
                "text": row.get("text"),
            }
            for row in retrieval.get("chunks", [])
        ],
        "constraints": {
            "must_be_case_specific": True,
            "identify_if_unlever_relever_beta_needed": True,
            "identify_method_selection_logic": True,
            "no_generic_boilerplate": True,
        },
        "output_schema": {
            "decision_question": "string",
            "key_questions": ["string"],
            "required_analyses": ["string"],
            "required_inputs": [{"name": "string", "expected_source": "string"}],
            "method_inclusion_rationale": {"DCF": "string", "Trading Comps": "string", "Transaction Comps": "string", "LBO": "string"},
        },
    }

    try:
        from openai import OpenAI

        client = OpenAI(api_key=openai_key)
        parsed, call_meta = call_openai_json_with_fallback(
            client,
            "You are a finance case planning copilot. Return strict JSON only with no markdown.",
            prompt,
        )
        for req in ["decision_question", "key_questions", "required_analyses", "required_inputs", "method_inclusion_rationale"]:
            if req not in parsed:
                raise ValueError(f"Missing required planner field: {req}")
        parsed["metadata"] = {
            "planner_engine": "openai",
            "model": call_meta.model_used,
            "question_count": len(parsed.get("key_questions", [])),
            "retrieval_chunk_ids": retrieval.get("chunk_ids", []),
            "retrieval_source_counts": retrieval.get("source_counts", {}),
        }
        if call_meta.fallback_attempted:
            warnings.append(
                f"Planner used fallback model {call_meta.model_used} after trying {', '.join(call_meta.attempted_models)}."
            )
        return parsed, warnings
    except Exception as exc:
        warnings.append(f"OpenAI planner unavailable: {exc}")
        fallback = _default_plan(excel_scan, pdf_extract)
        fallback["metadata"]["planner_engine"] = "deterministic_after_error"
        return fallback, warnings
