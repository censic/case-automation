import re
from pathlib import Path
from typing import Any


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def detect_case_archetype(case_id: str, pdf_extract: dict[str, Any], excel_scan: dict[str, Any]) -> dict[str, Any]:
    text = _norm(pdf_extract.get("full_text", ""))
    sheet_names = [_norm(s.get("name", "")) for s in excel_scan.get("sheets", [])]
    combined = " ".join([_norm(case_id), text[:6000], " ".join(sheet_names)])

    restructure_markers = [
        "restructur",
        "distress",
        "exchange offer",
        "recover",
        "capitalized debt",
        "chapter 11",
        "covenant",
        "default",
    ]
    score = sum(1 for marker in restructure_markers if marker in combined)

    if "pinewood_mobile_homes" in _norm(case_id):
        score += 3
    if score >= 2:
        archetype = "restructuring"
    else:
        archetype = "valuation_general"

    return {
        "case_archetype": archetype,
        "archetype_confidence": min(1.0, 0.35 + (0.15 * score)),
        "signals": [m for m in restructure_markers if m in combined],
    }


def resolve_case_templates(case_id: str, strategy: dict[str, Any], uploaded_word_template: str | None) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    excel_template: str | None = None
    word_template = uploaded_word_template
    cid = _norm(case_id)
    archetype = strategy.get("case_archetype", "")

    if "pinewood_mobile_homes" in cid or archetype == "restructuring":
        pinewood_excel = root / "templates" / "excel" / "Pinewood Model.xlsx"
        if pinewood_excel.exists():
            excel_template = str(pinewood_excel)
        writeup_word = root / "templates" / "class_materials" / "Write_up_template.docx"
        if (not word_template) and writeup_word.exists():
            word_template = str(writeup_word)

    return {
        "excel_template_path": excel_template,
        "word_template_path": word_template,
        "strategy_version": "v1",
    }
