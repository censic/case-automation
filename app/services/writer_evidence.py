import re
from typing import Any


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_DISCLAIMER_PATTERNS = [
    re.compile(r"prepared this case solely as a basis for class discussion", re.I),
    re.compile(r"for the exclusive use of", re.I),
    re.compile(r"this document is authorized for use only", re.I),
    re.compile(r"harvard business school", re.I),
]


def _clean_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return ""
    for pat in _DISCLAIMER_PATTERNS:
        if pat.search(cleaned):
            return ""
    return cleaned


def _candidate_sentences(pdf_extract: dict[str, Any], max_items: int = 80) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page in pdf_extract.get("pages", []):
        page_num = int(page.get("page", 0))
        text = _clean_text(page.get("text", ""))
        if not text:
            continue
        for sentence in _SENTENCE_SPLIT.split(text):
            s = sentence.strip()
            if len(s) < 45:
                continue
            out.append(
                {
                    "fact_text": s,
                    "source_type": "pdf_page",
                    "source_ref": f"Case PDF p.{page_num}",
                    "source_tags": [f"Case PDF p.{page_num}"],
                    "confidence": "medium",
                }
            )
            if len(out) >= max_items:
                return out
    return out


def _pick(sentences: list[dict[str, Any]], include: list[str], max_items: int) -> list[dict[str, Any]]:
    keys = [k.lower() for k in include]
    selected: list[dict[str, Any]] = []
    for row in sentences:
        text = row.get("fact_text", "").lower()
        if any(k in text for k in keys):
            selected.append(row)
            if len(selected) >= max_items:
                return selected
    return selected


def _assumption_facts(review: dict[str, Any]) -> list[dict[str, Any]]:
    assumptions = review.get("approved_assumptions") or review.get("assumptions", {})
    out = []
    for key, value in assumptions.items():
        out.append(
            {
                "fact_text": f"Assumption {key} = {value}",
                "source_type": "review_payload",
                "source_ref": "Review Assumptions",
                "source_tags": ["Review Assumptions"],
                "confidence": "high",
                "numeric_value": value,
            }
        )
    return out


def _analysis_facts(model_output: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for method_name, payload in (model_output.get("methods", {}) or {}).items():
        key_out = payload.get("key_outputs", {})
        out.append(
            {
                "fact_text": (
                    f"{method_name}: EV={key_out.get('enterprise_value')}, "
                    f"Equity={key_out.get('equity_value')}, "
                    f"Implied Price={key_out.get('implied_price')}, "
                    f"IRR={key_out.get('irr')}"
                ),
                "source_type": "model_output",
                "source_ref": f"Model {method_name} tab",
                "source_tags": [f"Model {method_name} tab", "SUMMARY tab"],
                "confidence": "high",
            }
        )
    return out


def _method_relevance_facts(review: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for m in review.get("suggested_methods", []):
        if isinstance(m, dict):
            row = m
        else:
            row = getattr(m, "model_dump", lambda: {})()
        rows.append(
            {
                "name": row.get("name", ""),
                "include_in_report": row.get("include_in_report", True),
                "relevance_reason": row.get("relevance_reason", ""),
                "evidence_refs": row.get("evidence_refs", []),
            }
        )
    return rows


def _report_methods(review: dict[str, Any]) -> list[str]:
    selected = [str(m).strip() for m in (review.get("selected_methods") or []) if str(m).strip()]
    suggested = review.get("suggested_methods") or []
    include_map: dict[str, bool] = {}
    for row in suggested:
        if isinstance(row, dict):
            name = str(row.get("name", "")).strip()
            if name:
                include_map[name] = bool(row.get("include_in_report", True))
        else:
            dumped = getattr(row, "model_dump", lambda: {})()
            name = str(dumped.get("name", "")).strip()
            if name:
                include_map[name] = bool(dumped.get("include_in_report", True))

    if selected:
        return [m for m in selected if include_map.get(m, True)]
    return [name for name, include in include_map.items() if include]


def _coverage_minimums(review: dict[str, Any], analysis_payload: dict[str, Any]) -> dict[str, Any]:
    minimums = {"problem": 2, "facts_assumptions": 5, "analysis": 2, "recommendation": 2}
    report_methods = _report_methods(review)
    archetype = str((analysis_payload.get("case_strategy") or {}).get("case_archetype", ""))

    if len(report_methods) <= 1:
        minimums["analysis"] = 1
        basis = "single_report_method"
    if archetype == "restructuring" and len(report_methods) <= 1:
        minimums["analysis"] = 1
        basis = "restructuring_single_method"
    if len(report_methods) > 1:
        basis = "default_multi_method"
    return {"minimums": minimums, "analysis_basis": basis}


def _coverage(
    problem: list[dict[str, Any]],
    facts: list[dict[str, Any]],
    analysis: list[dict[str, Any]],
    recommendation: list[dict[str, Any]],
    review: dict[str, Any],
    analysis_payload: dict[str, Any],
) -> dict[str, Any]:
    minimums_meta = _coverage_minimums(review, analysis_payload)
    minimums = minimums_meta["minimums"]
    counts = {
        "problem": len(problem),
        "facts_assumptions": len(facts),
        "analysis": len(analysis),
        "recommendation": len(recommendation),
    }
    blocking = [k for k, min_count in minimums.items() if counts.get(k, 0) < min_count]
    return {
        "counts": counts,
        "minimum_required": {**minimums, "analysis_basis": minimums_meta["analysis_basis"]},
        "passed": not blocking,
        "blocking_sections": blocking,
    }


def _fallback_problem_facts(analysis_plan: dict[str, Any], review: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    decision = str(analysis_plan.get("decision_question", "")).strip()
    if decision:
        out.append(
            {
                "fact_text": f"Decision framing: {decision}",
                "source_type": "analysis_plan",
                "source_ref": "Analysis Plan",
                "source_tags": ["Analysis Plan"],
                "confidence": "high",
            }
        )
    methods = review.get("selected_methods") or [m.get("name") for m in review.get("suggested_methods", []) if isinstance(m, dict)]
    if methods:
        out.append(
            {
                "fact_text": f"Selected valuation methods: {', '.join(str(m) for m in methods if m)}",
                "source_type": "review_payload",
                "source_ref": "Review Payload",
                "source_tags": ["Review Payload"],
                "confidence": "high",
            }
        )
    return out


def _fallback_recommendation_facts(review: dict[str, Any], model_output: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    assumptions = review.get("approved_assumptions") or review.get("assumptions", {})
    if assumptions:
        out.append(
            {
                "fact_text": f"Recommendation anchor assumptions count: {len(assumptions)}",
                "source_type": "review_payload",
                "source_ref": "Review Assumptions",
                "source_tags": ["Review Assumptions"],
                "confidence": "high",
            }
        )
    method_outputs = model_output.get("methods", {}) or {}
    if method_outputs:
        out.append(
            {
                "fact_text": f"Recommendation informed by modeled methods: {', '.join(method_outputs.keys())}",
                "source_type": "model_output",
                "source_ref": "Model Summary",
                "source_tags": ["SUMMARY tab"],
                "confidence": "high",
            }
        )
    return out


def build_evidence_pack(analysis: dict[str, Any], review: dict[str, Any], model_output: dict[str, Any]) -> dict[str, Any]:
    pdf_extract = analysis.get("pdf_extract", {}) or {}
    excel_scan = analysis.get("excel_scan", {}) or {}
    analysis_plan = analysis.get("analysis_plan", {}) or {}

    sentences = _candidate_sentences(pdf_extract)
    problem_statement_facts = _pick(sentences, ["decide", "question", "purchase price", "value-additive", "acquire", "acquisition"], 4)
    facts_assumptions_facts = _assumption_facts(review) + _pick(
        sentences,
        ["tax", "risk-free", "market risk premium", "debt", "equity", "terminal value", "multiple", "beta", "wacc", "growth"],
        12,
    )
    analysis_facts = _analysis_facts(model_output) + _pick(
        sentences,
        ["cash flow", "free cash flow", "terminal", "expansion", "capacity", "sensitivity", "wacc", "beta", "comparable", "precedent"],
        10,
    )
    recommendation_facts = _pick(
        sentences,
        ["conclusion", "value-additive", "purchase price", "risk", "recommendation", "expansion"],
        6,
    )
    if len(problem_statement_facts) < 2:
        for row in _fallback_problem_facts(analysis_plan, review):
            if len(problem_statement_facts) >= 2:
                break
            problem_statement_facts.append(row)
    if len(recommendation_facts) < 2:
        for row in _fallback_recommendation_facts(review, model_output):
            if len(recommendation_facts) >= 2:
                break
            recommendation_facts.append(row)

    appendix_exhibits = []
    for idx, sh in enumerate(excel_scan.get("sheets", [])[:12], start=1):
        appendix_exhibits.append(
            {
                "label": f"Exhibit {idx}",
                "description": f"{sh.get('name')} ({sh.get('used_range')})",
                "source_tags": [f"Workbook {sh.get('name')}"],
            }
        )

    coverage = _coverage(
        problem_statement_facts,
        facts_assumptions_facts,
        analysis_facts,
        recommendation_facts,
        review,
        analysis,
    )
    method_relevance = _method_relevance_facts(review)
    all_source_tags = sorted(
        {
            tag
            for group in [problem_statement_facts, facts_assumptions_facts, analysis_facts, recommendation_facts]
            for row in group
            for tag in row.get("source_tags", [])
            if tag
        }
    )

    return {
        "analysis_plan": analysis_plan,
        "problem_statement_facts": problem_statement_facts,
        "facts_assumptions_facts": facts_assumptions_facts,
        "analysis_facts": analysis_facts,
        "recommendation_facts": recommendation_facts,
        "appendix_exhibits": appendix_exhibits,
        "method_relevance": method_relevance,
        "coverage": coverage,
        "all_source_tags": all_source_tags,
    }
