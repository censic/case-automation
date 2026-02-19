from app.services.context_index import build_context_index, build_context_summary, retrieve_context_chunks


def test_context_index_build_and_retrieve():
    pdf_extract = {
        "pages": [
            {"page": 1, "text": "DCF valuation uses WACC and terminal growth assumptions."},
            {"page": 2, "text": "Debt and shares drive implied equity value."},
        ]
    }
    excel_scan = {
        "sheets": [{"name": "Summary"}, {"name": "Inputs"}],
        "keyword_hits": {"revenue": ["Inputs!B4"], "debt": ["Summary!B10"]},
    }

    index = build_context_index(pdf_extract, excel_scan)
    summary = build_context_summary(index)

    assert summary["chunk_count"] > 0
    assert summary["source_counts"]["case_pdf"] >= 2
    assert summary["source_counts"]["case_excel"] >= 1

    retrieval = retrieve_context_chunks(index, "dcf wacc debt", stage="planner", limit=8)
    assert retrieval["chunk_ids"]
    assert "case_pdf" in retrieval["source_counts"]
