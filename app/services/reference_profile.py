import re
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader


SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _docx_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    doc = Document(str(path))
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    headings = [p.text.strip() for p in doc.paragraphs if p.style and "heading" in p.style.name.lower() and p.text.strip()]
    para_lens = [len(p.split()) for p in paras]
    return {
        "paragraph_count": len(paras),
        "avg_paragraph_words": round(sum(para_lens) / max(1, len(para_lens)), 1),
        "headings": headings[:20],
    }


def _pdf_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    reader = PdfReader(str(path))
    texts = []
    for page in reader.pages[:15]:
        texts.append((page.extract_text() or "").strip())
    full = " ".join(texts)
    sents = [s for s in SENT_SPLIT.split(full) if s.strip()]
    sent_lens = [len(s.split()) for s in sents]
    return {
        "page_count": len(reader.pages),
        "avg_sentence_words": round(sum(sent_lens) / max(1, len(sent_lens)), 1),
    }


def _xlsx_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    suffix = path.suffix.lower()
    if suffix not in {".xlsx", ".xlsm"}:
        return {"note": "Reference workbook profiling is limited for legacy .xls files."}

    wb = load_workbook(path, data_only=False)
    sheet_names = wb.sheetnames
    color_counts = {"blue_hardcode_like": 0, "black_formula_like": 0}

    for ws in wb.worksheets[:8]:
        max_r = min(ws.max_row, 200)
        max_c = min(ws.max_column, 20)
        for r in range(1, max_r + 1):
            for c in range(1, max_c + 1):
                cell = ws.cell(r, c)
                if cell.value is None:
                    continue
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    color_counts["black_formula_like"] += 1
                elif isinstance(cell.value, (int, float)):
                    color_counts["blue_hardcode_like"] += 1

    return {
        "sheet_names": sheet_names,
        "style_hints": color_counts,
    }


def build_style_profile(reference_docx_path: str | None, reference_pdf_path: str | None, reference_xlsx_path: str | None) -> dict[str, Any]:
    profile = {
        "writing": {},
        "formatting": {},
        "workbook": {},
    }

    if reference_docx_path:
        profile["writing"] = _docx_profile(Path(reference_docx_path))

    if reference_pdf_path:
        profile["formatting"] = _pdf_profile(Path(reference_pdf_path))

    if reference_xlsx_path:
        profile["workbook"] = _xlsx_profile(Path(reference_xlsx_path))

    # concise summary for UI/reporting
    profile["summary"] = {
        "has_reference_docx": bool(reference_docx_path),
        "has_reference_pdf": bool(reference_pdf_path),
        "has_reference_xlsx": bool(reference_xlsx_path),
        "docx_headings_detected": len(profile.get("writing", {}).get("headings", [])),
        "reference_sheet_count": len(profile.get("workbook", {}).get("sheet_names", [])),
    }
    return profile
