from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .dcf import build_dcf
from .lbo import build_lbo
from .trading_comps import build_trading_comps
from .transaction_comps import build_transaction_comps

KEYWORDS = {
    "revenue": ["revenue", "net sales", "sales"],
    "ebitda": ["ebitda"],
    "ebit_margin": ["ebit margin", "operating margin"],
    "net_debt": ["net debt", "total debt"],
    "shares_out": ["shares", "diluted shares"],
    "wacc": ["wacc"],
    "growth": ["growth"],
    "entry_ev": ["entry ev", "purchase price", "enterprise value"],
}

SUPPORTED_METHODS = ["DCF", "Trading Comps", "Transaction Comps", "LBO"]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float))


def _scan_openpyxl(path: Path) -> dict[str, Any]:
    wb = load_workbook(str(path), data_only=True)
    found: dict[str, Any] = {}

    for ws in wb.worksheets:
        max_r = min(ws.max_row, 300)
        max_c = min(ws.max_column, 20)
        for r in range(1, max_r + 1):
            for c in range(1, max_c + 1):
                val = ws.cell(r, c).value
                if not isinstance(val, str):
                    continue
                txt = val.strip().lower()
                if not txt:
                    continue
                for field, aliases in KEYWORDS.items():
                    if field in found:
                        continue
                    if any(alias in txt for alias in aliases):
                        right = ws.cell(r, c + 1).value
                        below = ws.cell(r + 1, c).value
                        candidate = right if _is_number(right) else below
                        if _is_number(candidate):
                            found[field] = float(candidate)
                            found[f"{field}_source"] = f"{ws.title}!R{r}C{c}"

    return found


def _scan_xls(path: Path) -> dict[str, Any]:
    try:
        import xlrd  # type: ignore
    except Exception:
        return {}

    book = xlrd.open_workbook(str(path), formatting_info=False)
    found: dict[str, Any] = {}
    for sheet in book.sheets():
        rows = min(sheet.nrows, 300)
        cols = min(sheet.ncols, 20)
        for r in range(rows):
            for c in range(cols):
                val = sheet.cell_value(r, c)
                if not isinstance(val, str):
                    continue
                txt = val.strip().lower()
                for field, aliases in KEYWORDS.items():
                    if field in found:
                        continue
                    if any(alias in txt for alias in aliases):
                        candidate = None
                        if c + 1 < cols:
                            rv = sheet.cell_value(r, c + 1)
                            if isinstance(rv, (int, float)):
                                candidate = rv
                        if candidate is None and r + 1 < rows:
                            bv = sheet.cell_value(r + 1, c)
                            if isinstance(bv, (int, float)):
                                candidate = bv
                        if candidate is not None:
                            found[field] = float(candidate)
                            found[f"{field}_source"] = f"{sheet.name}!R{r+1}C{c+1}"
    return found


def parse_model_inputs(excel_path: str, assumptions: dict[str, Any]) -> dict[str, Any]:
    path = Path(excel_path)
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        parsed = _scan_openpyxl(path)
    elif path.suffix.lower() == ".xls":
        parsed = _scan_xls(path)
    else:
        parsed = {}

    merged = dict(assumptions)
    merged.update(parsed)
    return merged


def build_models(excel_path: str, assumptions: dict[str, Any], selected_methods: list[str]) -> dict[str, Any]:
    inputs = parse_model_inputs(excel_path, assumptions)
    outputs: dict[str, Any] = {}

    for method in selected_methods:
        name = method.strip().lower()
        if name == "dcf":
            outputs["DCF"] = build_dcf(inputs)
        elif name in {"trading comps", "trading_comps"}:
            outputs["Trading Comps"] = build_trading_comps(inputs)
        elif name in {"transaction comps", "transaction_comps"}:
            outputs["Transaction Comps"] = build_transaction_comps(inputs)
        elif name == "lbo":
            outputs["LBO"] = build_lbo(inputs)

    return {
        "inputs": inputs,
        "methods": outputs,
    }


def get_supported_methods() -> list[str]:
    return list(SUPPORTED_METHODS)
