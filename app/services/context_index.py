import re
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 3}


def _trim(text: str, limit: int = 1600) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _append_chunk(chunks: list[dict[str, Any]], source_type: str, source_name: str, text: str, location: str, priority: int = 1) -> None:
    if not (text or "").strip():
        return
    chunks.append(
        {
            "chunk_id": f"{source_type}_{len(chunks) + 1}",
            "source_type": source_type,
            "source_name": source_name,
            "location": location,
            "text": _trim(text),
            "tokens": sorted(_tokenize(text)),
            "priority": priority,
        }
    )


def _case_pdf_chunks(pdf_extract: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
    for page in pdf_extract.get("pages", []):
        page_no = page.get("page")
        text = page.get("text", "")
        _append_chunk(chunks, "case_pdf", "case.pdf", text, f"p{page_no}", priority=3)


def _case_excel_chunks(excel_scan: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
    sheets = [s.get("name", "") for s in excel_scan.get("sheets", []) if s.get("name")]
    if sheets:
        _append_chunk(chunks, "case_excel", "data.xlsx", f"Workbook sheets: {', '.join(sheets)}", "workbook", priority=2)
    for key, refs in (excel_scan.get("keyword_hits", {}) or {}).items():
        if refs:
            sample = ", ".join(refs[:12])
            _append_chunk(chunks, "case_excel", "data.xlsx", f"Keyword '{key}' found at: {sample}", f"keyword:{key}", priority=2)


def _docx_chunks(path: Path, source_type: str, chunks: list[dict[str, Any]]) -> None:
    if not path.exists():
        return
    doc = Document(str(path))
    for idx, para in enumerate(doc.paragraphs, start=1):
        text = para.text.strip()
        if len(text) < 20:
            continue
        _append_chunk(chunks, source_type, path.name, text, f"paragraph:{idx}", priority=2)


def _pdf_chunks(path: Path, source_type: str, chunks: list[dict[str, Any]]) -> None:
    if not path.exists():
        return
    reader = PdfReader(str(path))
    for idx, page in enumerate(reader.pages, start=1):
        text = re.sub(r"\s+", " ", page.extract_text() or "").strip()
        if len(text) < 40:
            continue
        _append_chunk(chunks, source_type, path.name, text, f"p{idx}", priority=2)


def _xlsx_chunks(path: Path, source_type: str, chunks: list[dict[str, Any]]) -> None:
    if not path.exists() or path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return
    wb = load_workbook(path, data_only=False)
    try:
        for ws in wb.worksheets:
            max_r = min(ws.max_row, 180)
            max_c = min(ws.max_column, 16)
            for r in range(1, max_r + 1):
                for c in range(1, max_c):
                    left = ws.cell(r, c).value
                    right = ws.cell(r, c + 1).value
                    if not isinstance(left, str) or not str(left).strip():
                        continue
                    if right is None or right == "":
                        continue
                    label = str(left).strip()
                    _append_chunk(
                        chunks,
                        source_type,
                        path.name,
                        f"{label}: {right}",
                        f"{ws.title}!R{r}C{c}",
                        priority=2,
                    )
    finally:
        wb.close()


def _source_type_quotas(stage: str) -> dict[str, int]:
    if stage == "planner":
        return {"case_pdf": 8, "case_excel": 6, "reference_docx": 6, "reference_pdf": 4, "reference_xlsx": 6}
    if stage == "writer":
        return {"case_pdf": 8, "case_excel": 8, "reference_docx": 8, "reference_pdf": 5, "reference_xlsx": 8}
    return {"case_pdf": 6, "case_excel": 6, "reference_docx": 4, "reference_pdf": 4, "reference_xlsx": 6}


def retrieve_context_chunks(
    context_index: dict[str, Any] | None,
    query_text: str,
    *,
    stage: str,
    limit: int = 30,
) -> dict[str, Any]:
    if not context_index:
        return {"chunks": [], "chunk_ids": [], "source_counts": {}, "query": query_text, "stage": stage}

    chunks = context_index.get("chunks", [])
    if not chunks:
        return {"chunks": [], "chunk_ids": [], "source_counts": {}, "query": query_text, "stage": stage}

    query_tokens = _tokenize(query_text)
    ranked: list[tuple[float, dict[str, Any]]] = []
    for chunk in chunks:
        token_set = set(chunk.get("tokens", []))
        overlap = len(token_set.intersection(query_tokens))
        source_bonus = 0.2 if chunk.get("source_type", "").startswith("reference_") else 0.0
        score = overlap + float(chunk.get("priority", 1)) * 0.05 + source_bonus
        if score <= 0 and query_tokens:
            continue
        ranked.append((score, chunk))
    ranked.sort(key=lambda row: row[0], reverse=True)

    quotas = _source_type_quotas(stage)
    source_counts: dict[str, int] = {}
    selected: list[dict[str, Any]] = []
    for _, chunk in ranked:
        st = str(chunk.get("source_type", ""))
        allowed = quotas.get(st, 3)
        if source_counts.get(st, 0) >= allowed:
            continue
        selected.append(chunk)
        source_counts[st] = source_counts.get(st, 0) + 1
        if len(selected) >= limit:
            break

    return {
        "chunks": selected,
        "chunk_ids": [c.get("chunk_id", "") for c in selected],
        "source_counts": source_counts,
        "query": query_text,
        "stage": stage,
    }


def build_context_index(
    pdf_extract: dict[str, Any],
    excel_scan: dict[str, Any],
    *,
    reference_docx_path: str | None = None,
    reference_pdf_path: str | None = None,
    reference_xlsx_path: str | None = None,
) -> dict[str, Any]:
    chunks: list[dict[str, Any]] = []

    _case_pdf_chunks(pdf_extract, chunks)
    _case_excel_chunks(excel_scan, chunks)

    if reference_docx_path:
        _docx_chunks(Path(reference_docx_path), "reference_docx", chunks)
    if reference_pdf_path:
        _pdf_chunks(Path(reference_pdf_path), "reference_pdf", chunks)
    if reference_xlsx_path:
        _xlsx_chunks(Path(reference_xlsx_path), "reference_xlsx", chunks)

    counts: dict[str, int] = {}
    for chunk in chunks:
        st = str(chunk.get("source_type", "unknown"))
        counts[st] = counts.get(st, 0) + 1

    return {
        "chunks": chunks,
        "summary": {
            "chunk_count": len(chunks),
            "source_counts": counts,
            "has_references": any(k.startswith("reference_") and v > 0 for k, v in counts.items()),
        },
    }


def build_context_summary(context_index: dict[str, Any] | None) -> dict[str, Any]:
    if not context_index:
        return {"chunk_count": 0, "source_counts": {}, "has_references": False}
    return context_index.get("summary", {"chunk_count": 0, "source_counts": {}, "has_references": False})
