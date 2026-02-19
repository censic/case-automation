from pathlib import Path

from docx import Document
from openpyxl import Workbook, load_workbook

from app.services.report_writer import write_case_report
from app.services.workbook_writer import write_case_workbook


def _build_template(path: Path) -> None:
    doc = Document()
    doc.add_paragraph("Statement of the Problem")
    doc.add_paragraph("placeholder")
    doc.add_paragraph("Relevant Facts and Assumptions")
    doc.add_paragraph("placeholder")
    doc.add_paragraph("Analysis of the Case")
    doc.add_paragraph("placeholder")
    doc.add_paragraph("Recommendation")
    doc.add_paragraph("placeholder")
    doc.add_paragraph("Appendix")
    doc.add_paragraph("placeholder")
    doc.save(path)


def test_report_writer_preserves_heading_and_formats_heading(tmp_path: Path):
    template_path = tmp_path / "template.docx"
    out_path = tmp_path / "out.docx"
    _build_template(template_path)

    sections = {
        "1": ["First sentence.", "Second sentence."],
        "2": ["Facts paragraph."],
        "3": ["Analysis paragraph."],
        "4": ["Recommendation paragraph."],
        "5": ["Appendix line 1", "Appendix line 2"],
    }
    write_case_report(str(template_path), out_path, "case", {}, {}, drafted_sections=sections)

    doc = Document(str(out_path))
    p_texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]

    assert "Statement of the Problem" in p_texts
    idx = p_texts.index("Statement of the Problem")
    assert p_texts[idx + 1] == "First sentence. Second sentence."
    heading_para = next(p for p in doc.paragraphs if p.text.strip() == "Statement of the Problem")
    assert heading_para.runs
    assert all(run.bold for run in heading_para.runs)
    assert all(run.underline for run in heading_para.runs)


def test_report_writer_replaces_case_placeholder_and_cleans_source_tag_json(tmp_path: Path):
    template_path = tmp_path / "template.docx"
    out_path = tmp_path / "out.docx"
    _build_template(template_path)
    doc = Document(str(template_path))
    doc.paragraphs[0].text = "[INSERT CASE NAME]"
    doc.save(template_path)

    sections = {
        "1": ['Text {"source_tags": ["Case PDF p.1"]}'],
        "2": ["Facts (Review Assumptions)"],
        "3": ["Analysis (SUMMARY tab)"],
        "4": ["Rec (SUMMARY tab)"],
        "5": ["Appendix (Workbook Exhibit 1)"],
    }
    write_case_report(str(template_path), out_path, "20260218_foo_pinewood_mobile_homes_inc", {}, {}, drafted_sections=sections)
    out = Document(str(out_path))
    text_blob = "\n".join(p.text for p in out.paragraphs)
    assert "Pinewood Mobile Homes Inc" in text_blob
    assert '{"source_tags"' not in text_blob


def test_workbook_writer_adds_sources_and_copies_source_tabs(tmp_path: Path):
    source_path = tmp_path / "source.xlsx"
    out_path = tmp_path / "out.xlsx"

    src = Workbook()
    ws = src.active
    ws.title = "RawData"
    ws["A1"] = "x"
    src.create_sheet("Exhibit 5")
    src["Exhibit 5"]["B2"] = 123
    src.save(source_path)

    model_output = {"inputs": {}, "methods": {"DCF": {}}}
    review_payload = {"approved_assumptions": {}}
    write_case_workbook(out_path, model_output, review_payload, source_path)

    wb = load_workbook(out_path, data_only=False)
    try:
        assert "SOURCES" in wb.sheetnames
        sources_idx = wb.sheetnames.index("SOURCES")
        assert wb["SOURCES"]["A1"].value == "->"
        assert "RawData" in wb.sheetnames
        assert "Exhibit 5" in wb.sheetnames
        assert wb.sheetnames.index("RawData") > sources_idx
        assert wb.sheetnames.index("Exhibit 5") > sources_idx
        assert wb["RawData"]["A1"].value == "x"
        assert wb["Exhibit 5"]["B2"].value == 123
        inputs = wb["INPUTS"]
        summary = wb["SUMMARY"]
        calc_dcf = wb["CALC_DCF"]

        hard_fill = (inputs["B4"].fill.start_color.rgb or "").upper()
        assert hard_fill.endswith("1F4E78")

        green_formula = summary["B4"].font.color.rgb
        assert isinstance(green_formula, str)
        assert green_formula.upper().endswith("008000")

        black_formula = calc_dcf["F22"].font.color.rgb
        assert isinstance(black_formula, str)
        assert black_formula.upper().endswith("000000")
    finally:
        wb.close()


def test_workbook_writer_uses_template_population_mode(tmp_path: Path):
    source_path = tmp_path / "source.xlsx"
    template_path = tmp_path / "tpl.xlsx"
    out_path = tmp_path / "out.xlsx"

    src = Workbook()
    src.save(source_path)

    tpl = Workbook()
    ws = tpl.active
    ws.title = "Inputs"
    ws["A1"] = "Tax Rate"
    ws["A2"] = "Cost of Debt"
    tpl.create_sheet("Summary")
    tpl.save(template_path)

    model_output = {"inputs": {}, "methods": {"DCF": {"key_outputs": {"enterprise_value": 10, "equity_value": 5, "implied_price": 1, "irr": 0.1}}}}
    review_payload = {"approved_assumptions": {"tax_rate": 0.31, "cost_of_debt": 0.08}}
    write_case_workbook(out_path, model_output, review_payload, source_path, template_workbook_path=str(template_path))

    wb = load_workbook(out_path, data_only=False)
    try:
        assert "Inputs" in wb.sheetnames
        assert wb["Inputs"]["B1"].value == 0.31
        assert "Summary" in wb.sheetnames
        assert wb["Summary"]["A4"].value is None
        assert "Generated Summary" in wb.sheetnames
        assert wb["Generated Summary"]["A2"].value == "DCF"
    finally:
        wb.close()
