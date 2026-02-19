import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def _pretty_case_name(case_id: str) -> str:
    parts = [p for p in (case_id or "").split("_") if p]
    if len(parts) > 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
        parts = parts[3:]
    cleaned = " ".join(parts).strip()
    return cleaned.title() if cleaned else case_id


def _clean_writer_line(text: str) -> str:
    out = str(text or "").strip()
    if not out:
        return ""
    out = out.replace('{"source_tags":', "(").replace("}", ")").replace('"', "")
    out = out.replace("(source_tags:", "(")
    out = out.replace("source_tags:", "")
    out = out.replace(" (Review Payload)", " (Review Assumptions)")
    out = " ".join(out.split())
    # Drop bracket-only source artifacts from intermediate writer output.
    out = re.sub(r"\[[^\]]+\]", "", out).strip()
    out = re.sub(r"\s+\.", ".", out)
    if out and out[-1].isalnum():
        out += "."
    return out


def _insert_after(paragraph: Paragraph, text: str, style_name: str) -> Paragraph:
    p = OxmlElement("w:p")
    paragraph._p.addnext(p)
    new_para = Paragraph(p, paragraph._parent)
    if style_name:
        new_para.style = style_name
    new_para.add_run(text)
    new_para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    return new_para


def _remove_paragraph(paragraph: Paragraph) -> None:
    parent = paragraph._element.getparent()
    parent.remove(paragraph._element)


def _set_heading_emphasis(paragraph: Paragraph, heading_text: str) -> None:
    paragraph.text = heading_text
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if not paragraph.runs:
        paragraph.add_run(heading_text)
    for run in paragraph.runs:
        run.bold = True
        run.underline = True


def _normalize_body_paragraphs(section_key: str, body_lines: list[str]) -> list[str]:
    lines = [_clean_writer_line(str(x)) for x in (body_lines or [])]
    if section_key == "5":
        return [x for x in lines if x]

    chunks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if not line:
            if current:
                chunks.append(current)
                current = []
            continue
        current.append(line)
    if current:
        chunks.append(current)

    if not chunks:
        return []
    if len(chunks) == 1:
        return [" ".join(chunks[0]).strip()]
    return [" ".join(chunk).strip() for chunk in chunks if chunk]


def _replace_section(
    doc: Document,
    heading_aliases: list[str],
    body_lines: list[str],
    next_aliases: list[str] | None,
    section_key: str,
) -> bool:
    paragraphs = doc.paragraphs
    start = None
    alias_set = {_norm(x) for x in heading_aliases}
    for idx, para in enumerate(paragraphs):
        if _norm(para.text) in alias_set:
            start = idx
            break
    if start is None:
        return False

    end = len(paragraphs)
    if next_aliases:
        next_set = {_norm(x) for x in next_aliases}
        for idx in range(start + 1, len(paragraphs)):
            if _norm(paragraphs[idx].text) in next_set:
                end = idx
                break

    heading = paragraphs[start]
    original_heading_text = heading.text.strip() or heading_aliases[0]
    _set_heading_emphasis(heading, original_heading_text)

    body_style = "Normal"
    if start + 1 < end and paragraphs[start + 1].style:
        body_style = paragraphs[start + 1].style.name

    for idx in range(end - 1, start, -1):
        _remove_paragraph(paragraphs[idx])

    body_paragraphs = _normalize_body_paragraphs(section_key, body_lines)
    cur = heading
    for text in body_paragraphs:
        cur = _insert_after(cur, text, body_style)
    return True


def _append_section(doc: Document, heading_text: str, body_lines: list[str], section_key: str) -> None:
    h = doc.add_paragraph(heading_text)
    _set_heading_emphasis(h, heading_text)
    for text in _normalize_body_paragraphs(section_key, body_lines):
        p = doc.add_paragraph(text)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def write_case_report(
    template_path: str,
    out_path: Path,
    case_id: str,
    review_data: dict,
    model_output: dict,
    style_profile: dict | None = None,
    case_strategy: dict | None = None,
    drafted_sections: dict[str, list[str]] | None = None,
) -> str:
    del review_data, model_output, style_profile, case_strategy

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document(template_path)
    pretty_case = _pretty_case_name(case_id)
    for p in doc.paragraphs:
        if "[INSERT CASE NAME]" in p.text:
            p.text = p.text.replace("[INSERT CASE NAME]", pretty_case)

    sections = drafted_sections or {
        "1": ["Statement draft unavailable. (Case PDF p.1)"],
        "2": ["Facts/assumptions draft unavailable. (Review Assumptions)"],
        "3": ["Analysis draft unavailable. (SUMMARY tab)"],
        "4": ["Recommendations draft unavailable. (CHECKS tab)"],
        "5": ["Appendix draft unavailable. (Workbook exhibits)"],
    }

    ok_1 = _replace_section(
        doc,
        ["Statement of the Problem", "A. Statement of the Problem", "1. Statement of the Problem"],
        sections.get("1", []),
        ["Relevant Facts and Assumptions", "B. Relevant Facts and Assumptions", "2. Relevant Facts and Assumptions"],
        "1",
    )
    ok_2 = _replace_section(
        doc,
        ["Relevant Facts and Assumptions", "B. Relevant Facts and Assumptions", "2. Relevant Facts and Assumptions"],
        sections.get("2", []),
        ["Analysis of the Case", "C. Analysis of the Case", "3. Analysis of the Case"],
        "2",
    )
    ok_3 = _replace_section(
        doc,
        ["Analysis of the Case", "C. Analysis of the Case", "3. Analysis of the Case"],
        sections.get("3", []),
        ["Recommendation", "Recommendations", "D. Recommendation", "4. Recommendations"],
        "3",
    )
    ok_4 = _replace_section(
        doc,
        ["Recommendation", "Recommendations", "D. Recommendation", "4. Recommendations"],
        sections.get("4", []),
        ["Appendix", "5. Appendix"],
        "4",
    )
    ok_5 = _replace_section(doc, ["Appendix", "5. Appendix"], sections.get("5", []), None, "5")

    if not (ok_1 and ok_2 and ok_3 and ok_4):
        _append_section(doc, "1. Statement of the Problem", sections.get("1", []), "1")
        _append_section(doc, "2. Relevant Facts and Assumptions", sections.get("2", []), "2")
        _append_section(doc, "3. Analysis of the Case", sections.get("3", []), "3")
        _append_section(doc, "4. Recommendations", sections.get("4", []), "4")
        if not ok_5:
            _append_section(doc, "5. Appendix", sections.get("5", []), "5")
    elif not ok_5:
        _append_section(doc, "5. Appendix", sections.get("5", []), "5")

    doc.save(out_path)
    return str(out_path)
