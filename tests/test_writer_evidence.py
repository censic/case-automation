from app.services.writer_evidence import build_evidence_pack


def test_build_evidence_pack_adds_fallback_problem_and_recommendation_facts():
    analysis = {
        "pdf_extract": {
            "pages": [
                {"page": 1, "text": "Background only with little direct recommendation language."},
            ]
        },
        "excel_scan": {"sheets": []},
        "analysis_plan": {"decision_question": "Should Sterling acquire the unit?"},
    }
    review = {
        "assumptions": {"tax_rate": 0.35},
        "selected_methods": ["DCF"],
        "suggested_methods": [{"name": "DCF", "include_in_report": True, "relevance_reason": "core", "evidence_refs": ["Exhibit 7!A7"]}],
    }
    model_output = {"methods": {"DCF": {"key_outputs": {"enterprise_value": 300.0}}}}

    evidence = build_evidence_pack(analysis, review, model_output)
    coverage = evidence["coverage"]

    assert len(evidence["problem_statement_facts"]) >= 2
    assert len(evidence["recommendation_facts"]) >= 2
    assert "problem" not in coverage["blocking_sections"]
    assert "recommendation" not in coverage["blocking_sections"]


def test_build_evidence_pack_adaptive_analysis_minimum_for_single_method_restructuring():
    analysis = {
        "pdf_extract": {
            "pages": [
                {"page": 1, "text": "Restructuring context with exchange offer and recoveries."},
            ]
        },
        "excel_scan": {"sheets": []},
        "analysis_plan": {"decision_question": "Should restructuring exchange offer proceed?"},
        "case_strategy": {"case_archetype": "restructuring"},
    }
    review = {
        "assumptions": {"tax_rate": 0.35},
        "selected_methods": ["DCF"],
        "suggested_methods": [
            {"name": "DCF", "include_in_report": True, "relevance_reason": "core", "evidence_refs": ["Exhibit 7!A7"]},
            {"name": "Trading Comps", "include_in_report": False, "relevance_reason": "not core", "evidence_refs": []},
        ],
    }
    model_output = {"methods": {"DCF": {"key_outputs": {"enterprise_value": 300.0}}}}

    evidence = build_evidence_pack(analysis, review, model_output)
    coverage = evidence["coverage"]
    assert coverage["minimum_required"]["analysis"] == 1
    assert coverage["minimum_required"]["analysis_basis"] == "restructuring_single_method"
    assert "analysis" not in coverage["blocking_sections"]


def test_build_evidence_pack_analysis_minimum_stays_two_for_multi_method():
    analysis = {
        "pdf_extract": {"pages": [{"page": 1, "text": "General valuation context."}]},
        "excel_scan": {"sheets": []},
        "analysis_plan": {"decision_question": "Should acquisition proceed?"},
        "case_strategy": {"case_archetype": "valuation_general"},
    }
    review = {
        "assumptions": {"tax_rate": 0.35},
        "selected_methods": ["DCF", "Trading Comps"],
        "suggested_methods": [
            {"name": "DCF", "include_in_report": True, "relevance_reason": "core", "evidence_refs": []},
            {"name": "Trading Comps", "include_in_report": True, "relevance_reason": "core", "evidence_refs": []},
        ],
    }
    model_output = {
        "methods": {
            "DCF": {"key_outputs": {"enterprise_value": 300.0}},
            "Trading Comps": {"key_outputs": {"enterprise_value": 280.0}},
        }
    }
    evidence = build_evidence_pack(analysis, review, model_output)
    coverage = evidence["coverage"]
    assert coverage["minimum_required"]["analysis"] == 2
    assert coverage["minimum_required"]["analysis_basis"] == "default_multi_method"
