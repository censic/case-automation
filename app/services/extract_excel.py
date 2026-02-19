import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _used_range(ws) -> str:
    min_r, min_c, max_r, max_c = 10**9, 10**9, 0, 0
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
        for cell in row:
            if cell.value is not None and str(cell.value).strip():
                min_r = min(min_r, cell.row)
                min_c = min(min_c, cell.column)
                max_r = max(max_r, cell.row)
                max_c = max(max_c, cell.column)
    if max_r == 0:
        return ""
    return f"{get_column_letter(min_c)}{min_r}:{get_column_letter(max_c)}{max_r}"


def _scan_openpyxl(excel_path: Path) -> dict:
    wb_values = load_workbook(str(excel_path), data_only=True)
    keyword_hits = {
        "revenue": [],
        "ebitda": [],
        "ebit": [],
        "cash flow": [],
        "debt": [],
        "shares": [],
        "multiple": [],
        "beta": [],
        "wacc": [],
    }
    sheets = []

    for ws in wb_values.worksheets:
        used = _used_range(ws)
        sheets.append({"name": ws.title, "used_range": used})
        scan_rows = min(ws.max_row, 250)
        scan_cols = min(ws.max_column, 20)
        for r in range(1, scan_rows + 1):
            for c in range(1, scan_cols + 1):
                value = ws.cell(r, c).value
                txt = _norm(value)
                if not txt:
                    continue
                for key in keyword_hits:
                    if key in txt:
                        keyword_hits[key].append(f"{ws.title}!{get_column_letter(c)}{r}")

    return {
        "file_type": excel_path.suffix.lower(),
        "sheets": sheets,
        "keyword_hits": keyword_hits,
    }


def _scan_xls(excel_path: Path) -> dict:
    try:
        import xlrd  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise ValueError(".xls support requires xlrd. Install with `pip install xlrd`.") from exc

    book = xlrd.open_workbook(str(excel_path), formatting_info=False)
    keyword_hits = {
        "revenue": [],
        "ebitda": [],
        "ebit": [],
        "cash flow": [],
        "debt": [],
        "shares": [],
        "multiple": [],
        "beta": [],
        "wacc": [],
    }
    sheets = []

    for sheet in book.sheets():
        used_range = f"A1:{get_column_letter(max(1, sheet.ncols))}{max(1, sheet.nrows)}"
        sheets.append({"name": sheet.name, "used_range": used_range})
        scan_rows = min(sheet.nrows, 250)
        scan_cols = min(sheet.ncols, 20)
        for r in range(scan_rows):
            for c in range(scan_cols):
                txt = _norm(sheet.cell_value(r, c))
                if not txt:
                    continue
                for key in keyword_hits:
                    if key in txt:
                        keyword_hits[key].append(f"{sheet.name}!{get_column_letter(c + 1)}{r + 1}")

    return {
        "file_type": excel_path.suffix.lower(),
        "sheets": sheets,
        "keyword_hits": keyword_hits,
    }


def scan_excel_workbook(excel_path: str) -> dict:
    path = Path(excel_path)
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return _scan_openpyxl(path)
    if suffix == ".xls":
        return _scan_xls(path)
    raise ValueError(f"Unsupported workbook type: {suffix}")
