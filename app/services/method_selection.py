import re
from typing import Any

from app.config import get_openai_api_key
from app.schemas import MethodSelection, ReviewPayload
from app.services.context_index import retrieve_context_chunks
from app.services.openai_client import call_openai_json_with_fallback


DEFAULT_ASSUMPTIONS = {
    "tax_rate": 0.25,
    "risk_free_rate": 0.035,
    "market_risk_premium": 0.05,
    "cost_of_debt": 0.06,
    "target_leverage": 0.35,
    "exit_multiple": 8.0,
    "long_term_growth": 0.02,
}


def _find_percent(text: str, pattern: str, divisor: float = 100.0) -> float | None:
    match = re.search(pattern, text, re.I)
    if not match:
        return None
    return float(match.group(1)) / divisor


def extract_assumptions_from_text(pdf_text: str) -> dict[str, Any]:
    assumptions = dict(DEFAULT_ASSUMPTIONS)
    candidates = {
        "tax_rate": _find_percent(pdf_text, r"tax(?: rate)?[^\d]{0,20}(\d+(?:\.\d+)?)%"),
        "risk_free_rate": _find_percent(pdf_text, r"risk[- ]free(?: rate)?[^\d]{0,20}(\d+(?:\.\d+)?)%"),
        "market_risk_premium": _find_percent(pdf_text, r"market risk premium[^\d]{0,20}(\d+(?:\.\d+)?)%"),
        "cost_of_debt": _find_percent(pdf_text, r"cost of debt[^\d]{0,20}(\d+(?:\.\d+)?)%"),
        "target_leverage": _find_percent(pdf_text, r"(\d+(?:\.\d+)?)%\s*debt"),
        "long_term_growth": _find_percent(pdf_text, r"terminal growth[^\d]{0,20}(\d+(?:\.\d+)?)%"),
    }
    for key, value in candidates.items():
        if value is not None:
            assumptions[key] = value

    m = re.search(r"(\d+(?:\.\d+)?)x\s*(?:exit|terminal)?\s*multiple", pdf_text, re.I)
    if m:
        assumptions["exit_multiple"] = float(m.group(1))

    return assumptions


def _method_relevance(name: str, missing_inputs: list[str], pdf_text: str, hits: dict[str, list[str]]) -> tuple[bool, str, list[str]]:
    lower = pdf_text.lower()
    base_refs: list[str] = []
    if name == "DCF":
        base_refs = (hits.get("revenue", [])[:1] + hits.get("cash flow", [])[:1]) or ["Case PDF pages with DCF assumptions"]
    elif name == "Trading Comps":
        base_refs = (hits.get("multiple", [])[:2] + hits.get("ebitda", [])[:1]) or ["Comparable company references in case"]
    elif name == "Transaction Comps":
        base_refs = (hits.get("multiple", [])[:2]) or ["Precedent transaction references in case"]
    elif name == "LBO":
        base_refs = (hits.get("debt", [])[:2]) or ["Debt/financing references in case"]

    missing_n = len(missing_inputs)
    if name == "LBO" and ("lbo" not in lower and "leveraged buyout" not in lower):
        return False, "Excluded from narrative: case does not frame a leveraged-buyout decision.", base_refs
    if missing_n >= 2:
        return False, f"Excluded from narrative: insufficient inputs ({missing_n} critical gaps).", base_refs
    if missing_n == 1:
        return True, "Included with qualification: one input gap flagged and handled via conservative assumptions.", base_refs
    return True, "Included: sufficient direct evidence and model support.", base_refs


def _deterministic_methods(excel_scan: dict, pdf_text: str) -> list[MethodSelection]:
    hits = excel_scan.get("keyword_hits", {})
    pdf_lower = pdf_text.lower()

    dcf_missing = []
    if not hits.get("revenue"):
        dcf_missing.append("Revenue line-item")
    if not hits.get("cash flow") and "cash flow" not in pdf_lower:
        dcf_missing.append("Cash-flow references")

    trading_missing = []
    if "comparable" not in pdf_lower and not hits.get("multiple"):
        trading_missing.append("Comparable company multiple inputs")

    trans_missing = []
    if "transaction" not in pdf_lower and "precedent" not in pdf_lower and not hits.get("multiple"):
        trans_missing.append("Precedent transaction inputs")

    lbo_missing = []
    if "lbo" not in pdf_lower and "leveraged buyout" not in pdf_lower:
        lbo_missing.append("Explicit LBO framing in case text")
    if not hits.get("debt"):
        lbo_missing.append("Debt schedule inputs")

    methods = [
        ("DCF", "Core valuation method anchored on UFCF/WACC; defaults to enabled.", ["Revenue", "Operating margin", "Tax rate", "WACC assumptions"], dcf_missing),
        ("Trading Comps", "Enabled when company-level multiples can be inferred from case exhibits.", ["Peer metrics", "EV/EBITDA or EV/Revenue multiples"], trading_missing),
        ("Transaction Comps", "Enabled for precedent deal framing and implied valuation ranges.", ["Deal multiples", "Normalization assumptions"], trans_missing),
        ("LBO", "Enabled when financing structure and sponsor return framing are present.", ["Entry valuation", "Debt terms", "Exit multiple"], lbo_missing),
    ]

    out: list[MethodSelection] = []
    for name, rationale, req, miss in methods:
        include, reason, refs = _method_relevance(name, miss, pdf_text, hits)
        out.append(
            MethodSelection(
                name=name,
                eligible=True,
                rationale=rationale,
                required_inputs=req,
                missing_inputs=miss,
                include_in_report=include,
                relevance_reason=reason,
                evidence_refs=refs,
            )
        )
    return out


def _openai_enhance(
    pdf_excerpt: str,
    excel_scan: dict,
    assumptions: dict,
    methods: list[MethodSelection],
    context_index: dict[str, Any] | None = None,
) -> tuple[dict, list[MethodSelection], list[str]]:
    openai_api_key = get_openai_api_key()
    if not openai_api_key:
        return assumptions, methods, ["OPENAI_API_KEY not set. Using deterministic method selection."]

    try:
        from openai import OpenAI

        client = OpenAI(api_key=openai_api_key)
        retrieval = retrieve_context_chunks(
            context_index,
            "method selection dcf comps lbo relevance evidence assumptions",
            stage="method_selection",
            limit=24,
        )
        prompt = {
            "task": "Review finance case metadata and refine assumptions/method priorities.",
            "assumptions": assumptions,
            "methods": [m.model_dump() for m in methods],
            "excel_scan": excel_scan,
            "pdf_excerpt": pdf_excerpt[:12000],
            "retrieved_evidence_chunks": [
                {
                    "chunk_id": row.get("chunk_id"),
                    "source_type": row.get("source_type"),
                    "location": row.get("location"),
                    "text": row.get("text"),
                }
                for row in retrieval.get("chunks", [])
            ],
            "output_schema": {
                "assumptions": "object",
                "method_order": "array of method names",
                "quality_flags": "array of strings",
                "method_overrides": "map method -> {include_in_report, relevance_reason}",
            },
        }
        parsed, call_meta = call_openai_json_with_fallback(
            client,
            "You are a financial modeling copilot. Return strict JSON only.",
            prompt,
        )

        refined_assumptions = assumptions | parsed.get("assumptions", {})
        order = parsed.get("method_order", [])
        by_name = {m.name: m for m in methods}

        overrides = parsed.get("method_overrides", {}) or {}
        for name, override in overrides.items():
            if name in by_name:
                by_name[name].include_in_report = bool(override.get("include_in_report", by_name[name].include_in_report))
                by_name[name].relevance_reason = str(override.get("relevance_reason", by_name[name].relevance_reason))

        ordered = [by_name[name] for name in order if name in by_name]
        for m in methods:
            if m.name not in {x.name for x in ordered}:
                ordered.append(m)

        flags = parsed.get("quality_flags", [])
        if call_meta.fallback_attempted:
            flags.append(
                f"OpenAI refinement fallback used model {call_meta.model_used} after trying {', '.join(call_meta.attempted_models)}."
            )
        flags.append(
            f"Method-selection retrieval used {len(retrieval.get('chunk_ids', []))} chunks across sources {retrieval.get('source_counts', {})}."
        )
        return refined_assumptions, ordered, flags
    except Exception as exc:
        return assumptions, methods, [f"OpenAI refinement unavailable: {exc}"]


def build_review_payload(
    case_id: str,
    pdf_extract: dict,
    excel_scan: dict,
    style_profile_summary: dict[str, Any] | None = None,
    case_strategy: dict[str, Any] | None = None,
    context_index: dict[str, Any] | None = None,
) -> ReviewPayload:
    full_text = pdf_extract.get("full_text", "")
    assumptions = extract_assumptions_from_text(full_text)
    methods = _deterministic_methods(excel_scan, full_text)

    assumptions, methods, ai_flags = _openai_enhance(full_text, excel_scan, assumptions, methods, context_index=context_index)
    strategy = case_strategy or {}
    archetype = str(strategy.get("case_archetype", ""))
    if archetype == "restructuring":
        for m in methods:
            if m.name in {"Trading Comps", "Transaction Comps", "LBO"}:
                m.include_in_report = False
                if m.name == "LBO":
                    m.relevance_reason = "Excluded from narrative: case does not frame a leveraged-buyout decision."
                else:
                    m.relevance_reason = "Excluded from narrative: restructuring case prioritizes recoveries/exchange-capital structure analysis over market multiple valuation."
        ai_flags.append("Case archetype detected as restructuring; market multiple/LBO narratives down-weighted.")

    summary = {
        "page_count": pdf_extract.get("page_count", 0),
        "sheet_count": len(excel_scan.get("sheets", [])),
        "sheet_names": [s["name"] for s in excel_scan.get("sheets", [])],
    }

    quality_flags = ai_flags
    if any(not p.get("text") for p in pdf_extract.get("pages", [])):
        quality_flags.append("One or more PDF pages had empty text extraction.")

    evidence_density = sum(len(m.evidence_refs) for m in methods)
    writer_readiness = {
        "has_openai_key": bool(get_openai_api_key()),
        "evidence_density_score": evidence_density,
        "reference_style_quality": (style_profile_summary or {}).get("docx_headings_detected", 0),
    }

    return ReviewPayload(
        case_id=case_id,
        status="analyzed",
        extracted_summary=summary,
        assumptions=assumptions,
        suggested_methods=methods,
        quality_flags=quality_flags,
        style_profile_summary=style_profile_summary or {},
        writer_readiness=writer_readiness,
    )

