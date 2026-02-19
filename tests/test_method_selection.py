from app.services.method_selection import build_review_payload


def test_build_review_payload_has_four_methods_and_writer_readiness():
    pdf_extract = {
        "page_count": 2,
        "pages": [{"page": 1, "text": "Tax rate 30% and WACC 10%"}, {"page": 2, "text": "Comparable companies"}],
        "full_text": "Tax rate 30% WACC 10% comparable companies",
    }
    excel_scan = {
        "sheets": [{"name": "Exhibit 1", "used_range": "A1:B10"}],
        "keyword_hits": {
            "revenue": ["Exhibit 1!A1"],
            "cash flow": ["Exhibit 1!A2"],
            "multiple": ["Exhibit 1!A3"],
            "debt": ["Exhibit 1!A4"],
        },
    }

    payload = build_review_payload("case_1", pdf_extract, excel_scan, style_profile_summary={"docx_headings_detected": 2})

    assert payload.case_id == "case_1"
    assert len(payload.suggested_methods) == 4
    assert payload.assumptions["tax_rate"] == 0.30
    assert "has_openai_key" in payload.writer_readiness
    assert payload.writer_readiness["reference_style_quality"] == 2
    for method in payload.suggested_methods:
        assert isinstance(method.include_in_report, bool)
        assert isinstance(method.relevance_reason, str)
        assert isinstance(method.evidence_refs, list)


def test_build_review_payload_restructuring_downweights_market_methods():
    pdf_extract = {
        "page_count": 1,
        "pages": [{"page": 1, "text": "Restructuring case with exchange offer and recoveries."}],
        "full_text": "Restructuring exchange offer recoveries distressed debt",
    }
    excel_scan = {
        "sheets": [{"name": "Recoveries", "used_range": "A1:B10"}],
        "keyword_hits": {"revenue": ["Exhibit 1!A1"], "cash flow": ["Exhibit 1!A2"], "multiple": ["Exhibit 1!A3"], "debt": ["Exhibit 1!A4"]},
    }
    payload = build_review_payload(
        "pinewood_case",
        pdf_extract,
        excel_scan,
        style_profile_summary={"docx_headings_detected": 2},
        case_strategy={"case_archetype": "restructuring"},
    )
    by_name = {m.name: m for m in payload.suggested_methods}
    assert by_name["DCF"].include_in_report is True
    assert by_name["Trading Comps"].include_in_report is False
    assert by_name["Transaction Comps"].include_in_report is False
    assert by_name["LBO"].include_in_report is False
