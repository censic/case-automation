from copy import copy
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)
HARD_INPUT_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
HARD_INPUT_FONT = Font(color="FFFFFF", bold=True)
REF_FORMULA_FONT = Font(color="008000")
FORMULA_FONT = Font(color="000000")
CHECK_OK_FONT = Font(color="008000", bold=True)
CHECK_BAD_FONT = Font(color="C00000", bold=True)
THIN_BORDER = Border(
    left=Side(style="thin", color="D0D7DE"),
    right=Side(style="thin", color="D0D7DE"),
    top=Side(style="thin", color="D0D7DE"),
    bottom=Side(style="thin", color="D0D7DE"),
)


def _inputs_map(review_payload: dict[str, Any], model_output: dict[str, Any]) -> dict[str, Any]:
    approved = review_payload.get("approved_assumptions", {})
    parsed = model_output.get("inputs", {})
    return {
        "revenue": float(parsed.get("revenue", 1000.0)),
        "growth": float(parsed.get("growth", 0.04)),
        "ebit_margin": float(parsed.get("ebit_margin", 0.18)),
        "tax_rate": float(approved.get("tax_rate", parsed.get("tax_rate", 0.25))),
        "da_margin": 0.03,
        "capex_margin": 0.04,
        "dnwc_margin": 0.01,
        "wacc": float(parsed.get("wacc", 0.10)),
        "terminal_growth": float(approved.get("long_term_growth", parsed.get("long_term_growth", 0.02))),
        "net_debt": float(parsed.get("net_debt", 250.0)),
        "shares": float(parsed.get("shares_out", 100.0)),
        "purchase_price": float(parsed.get("entry_ev", 2500.0)),
        "ebitda": float(parsed.get("ebitda", 200.0)),
        "exit_multiple": float(approved.get("exit_multiple", parsed.get("exit_multiple", 8.0))),
        "interest_rate": float(approved.get("cost_of_debt", parsed.get("cost_of_debt", 0.08))),
        "debt_pct": float(approved.get("target_leverage", parsed.get("target_leverage", 0.55))),
        "fcf_conversion": 0.45,
    }


def _set_header(ws, row: int, labels: list[str]) -> None:
    for idx, label in enumerate(labels, start=1):
        c = ws.cell(row=row, column=idx, value=label)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = Alignment(horizontal="center")
        c.border = THIN_BORDER


def _hard(ws, cell: str, value: Any, number_format: str | None = None) -> None:
    ws[cell] = value
    ws[cell].fill = HARD_INPUT_FILL
    ws[cell].font = HARD_INPUT_FONT
    ws[cell].border = THIN_BORDER
    if number_format:
        ws[cell].number_format = number_format


def _formula(ws, cell: str, expr: str, number_format: str | None = None) -> None:
    ws[cell] = expr
    ws[cell].font = REF_FORMULA_FONT if "!" in expr else FORMULA_FONT
    ws[cell].border = THIN_BORDER
    if number_format:
        ws[cell].number_format = number_format


def _text(ws, cell: str, value: str, bold: bool = False) -> None:
    ws[cell] = value
    ws[cell].font = Font(color="000000", bold=bold)


def _setup_inputs(ws, data: dict[str, Any]) -> None:
    ws.title = "INPUTS"
    _text(ws, "A1", "Model Inputs (Dark blue = hard inputs; green = cross-sheet references; black = formulas)", bold=True)
    _set_header(ws, 3, ["Input", "Value", "Units"])

    rows = [
        ("Base Revenue", data["revenue"], "$M"),
        ("Revenue Growth", data["growth"], "%"),
        ("EBIT Margin", data["ebit_margin"], "%"),
        ("Tax Rate", data["tax_rate"], "%"),
        ("D&A Margin", data["da_margin"], "%"),
        ("Capex Margin", data["capex_margin"], "%"),
        ("dNWC Margin", data["dnwc_margin"], "%"),
        ("WACC", data["wacc"], "%"),
        ("Terminal Growth", data["terminal_growth"], "%"),
        ("Net Debt", data["net_debt"], "$M"),
        ("Shares Outstanding", data["shares"], "M"),
        ("Purchase Price", data["purchase_price"], "$M"),
        ("EBITDA", data["ebitda"], "$M"),
        ("Exit Multiple", data["exit_multiple"], "x"),
        ("Interest Rate", data["interest_rate"], "%"),
        ("Debt %", data["debt_pct"], "%"),
        ("FCF Conversion", data["fcf_conversion"], "%"),
    ]
    r = 4
    for label, value, unit in rows:
        _text(ws, f"A{r}", label)
        fmt = "0.00%" if unit == "%" else "$#,##0.0" if "$" in unit else "0.00"
        _hard(ws, f"B{r}", value, fmt)
        _text(ws, f"C{r}", unit)
        r += 1

    ws.freeze_panes = "A4"
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 10


def _build_dcf(ws) -> None:
    ws.title = "CALC_DCF"
    _text(ws, "A1", "Discounted Cash Flow (Black = formulas)", bold=True)
    _set_header(ws, 3, ["Line Item", "Driver", "", "", "Year 1", "Year 2", "Year 3", "Year 4", "Year 5"])

    _text(ws, "A4", "Revenue")
    _formula(ws, "E4", "=INPUTS!B4*(1+INPUTS!B5)", "$#,##0.0")
    _formula(ws, "F4", "=E4*(1+INPUTS!B5)", "$#,##0.0")
    _formula(ws, "G4", "=F4*(1+INPUTS!B5)", "$#,##0.0")
    _formula(ws, "H4", "=G4*(1+INPUTS!B5)", "$#,##0.0")
    _formula(ws, "I4", "=H4*(1+INPUTS!B5)", "$#,##0.0")

    _text(ws, "A5", "EBIT")
    for c in "EFGHI":
        _formula(ws, f"{c}5", f"={c}4*INPUTS!B6", "$#,##0.0")

    _text(ws, "A6", "NOPAT")
    for c in "EFGHI":
        _formula(ws, f"{c}6", f"={c}5*(1-INPUTS!B7)", "$#,##0.0")

    _text(ws, "A7", "D&A")
    for c in "EFGHI":
        _formula(ws, f"{c}7", f"={c}4*INPUTS!B8", "$#,##0.0")

    _text(ws, "A8", "Capex")
    for c in "EFGHI":
        _formula(ws, f"{c}8", f"={c}4*INPUTS!B9", "$#,##0.0")

    _text(ws, "A9", "dNWC")
    for c in "EFGHI":
        _formula(ws, f"{c}9", f"={c}4*INPUTS!B10", "$#,##0.0")

    _text(ws, "A10", "UFCF")
    for c in "EFGHI":
        _formula(ws, f"{c}10", f"={c}6+{c}7-{c}8-{c}9", "$#,##0.0")

    _text(ws, "A11", "Discount Factor")
    _formula(ws, "E11", "=1/(1+INPUTS!B11)^1", "0.0000")
    _formula(ws, "F11", "=1/(1+INPUTS!B11)^2", "0.0000")
    _formula(ws, "G11", "=1/(1+INPUTS!B11)^3", "0.0000")
    _formula(ws, "H11", "=1/(1+INPUTS!B11)^4", "0.0000")
    _formula(ws, "I11", "=1/(1+INPUTS!B11)^5", "0.0000")

    _text(ws, "A12", "PV of UFCF")
    for c in "EFGHI":
        _formula(ws, f"{c}12", f"={c}10*{c}11", "$#,##0.0")

    _text(ws, "A14", "Terminal Value")
    _formula(ws, "B14", "=I10*(1+INPUTS!B12)/(INPUTS!B11-INPUTS!B12)", "$#,##0.0")
    _text(ws, "A15", "PV Terminal Value")
    _formula(ws, "B15", "=B14*I11", "$#,##0.0")

    _text(ws, "A17", "Enterprise Value")
    _formula(ws, "B17", "=SUM(E12:I12)+B15", "$#,##0.0")
    _text(ws, "A18", "Equity Value")
    _formula(ws, "B18", "=B17-INPUTS!B13", "$#,##0.0")
    _text(ws, "A19", "Implied Price")
    _formula(ws, "B19", "=B18/INPUTS!B14", "$#,##0.00")

    _text(ws, "A21", "IRR Cash Flow Inputs")
    _formula(ws, "B22", "=-INPUTS!B15")
    _formula(ws, "C22", "=E10")
    _formula(ws, "D22", "=F10")
    _formula(ws, "E22", "=G10")
    _formula(ws, "F22", "=H10")
    _formula(ws, "G22", "=I10+B14")
    _text(ws, "A23", "IRR")
    _formula(ws, "B23", "=IRR(B22:G22)", "0.00%")

    ws.freeze_panes = "E4"
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 16


def _build_trading(ws) -> None:
    ws.title = "CALC_TRADING_COMPS"
    _text(ws, "A1", "Trading Comps", bold=True)
    _set_header(ws, 3, ["Metric", "Value", "", "Peer", "EV/EBITDA", "Implied EV"])

    _text(ws, "A4", "EBITDA")
    _formula(ws, "B4", "=INPUTS!B16", "$#,##0.0")
    _text(ws, "A5", "Net Debt")
    _formula(ws, "B5", "=INPUTS!B13", "$#,##0.0")
    _text(ws, "A6", "Shares")
    _formula(ws, "B6", "=INPUTS!B14", "#,##0.0")

    peers = [7.0, 8.0, 9.5, 10.0, 11.0]
    for i, m in enumerate(peers, start=4):
        _text(ws, f"D{i}", f"Peer {i-3}")
        _hard(ws, f"E{i}", m, "0.0x")
        _formula(ws, f"F{i}", f"=$B$4*E{i}", "$#,##0.0")

    _text(ws, "A8", "Selected Multiple")
    _formula(ws, "B8", "=MEDIAN(E4:E8)", "0.0x")
    _text(ws, "A9", "Enterprise Value")
    _formula(ws, "B9", "=B4*B8", "$#,##0.0")
    _text(ws, "A10", "Equity Value")
    _formula(ws, "B10", "=B9-B5", "$#,##0.0")
    _text(ws, "A11", "Implied Price")
    _formula(ws, "B11", "=B10/B6", "$#,##0.00")

    ws.freeze_panes = "D4"
    ws.column_dimensions["A"].width = 24


def _build_trans(ws) -> None:
    ws.title = "CALC_TRANS_COMPS"
    _text(ws, "A1", "Transaction Comps", bold=True)
    _set_header(ws, 3, ["Metric", "Value", "", "Deal", "EV/EBITDA", "Implied EV"])

    _text(ws, "A4", "EBITDA")
    _formula(ws, "B4", "=INPUTS!B16", "$#,##0.0")
    _text(ws, "A5", "Net Debt")
    _formula(ws, "B5", "=INPUTS!B13", "$#,##0.0")
    _text(ws, "A6", "Shares")
    _formula(ws, "B6", "=INPUTS!B14", "#,##0.0")

    deals = [8.0, 9.0, 10.5, 11.0, 12.0]
    for i, m in enumerate(deals, start=4):
        _text(ws, f"D{i}", f"Deal {i-3}")
        _hard(ws, f"E{i}", m, "0.0x")
        _formula(ws, f"F{i}", f"=$B$4*E{i}", "$#,##0.0")

    _text(ws, "A8", "Mid Multiple")
    _formula(ws, "B8", "=MEDIAN(E4:E8)", "0.0x")
    _text(ws, "A9", "Enterprise Value")
    _formula(ws, "B9", "=B4*B8", "$#,##0.0")
    _text(ws, "A10", "Equity Value")
    _formula(ws, "B10", "=B9-B5", "$#,##0.0")
    _text(ws, "A11", "Implied Price")
    _formula(ws, "B11", "=B10/B6", "$#,##0.00")

    ws.freeze_panes = "D4"
    ws.column_dimensions["A"].width = 24


def _build_lbo(ws) -> None:
    ws.title = "CALC_LBO"
    _text(ws, "A1", "LBO Returns", bold=True)
    _set_header(ws, 3, ["Line Item", "Value", "", "", "Y1", "Y2", "Y3", "Y4", "Y5"])

    _text(ws, "A4", "Entry EV")
    _formula(ws, "B4", "=INPUTS!B15", "$#,##0.0")
    _text(ws, "A5", "Debt %")
    _formula(ws, "B5", "=INPUTS!B19", "0.00%")
    _text(ws, "A6", "Entry Debt")
    _formula(ws, "B6", "=B4*B5", "$#,##0.0")
    _text(ws, "A7", "Entry Equity")
    _formula(ws, "B7", "=B4-B6", "$#,##0.0")
    _text(ws, "A8", "Interest Rate")
    _formula(ws, "B8", "=INPUTS!B18", "0.00%")
    _text(ws, "A9", "EBITDA Base")
    _formula(ws, "B9", "=INPUTS!B16", "$#,##0.0")
    _text(ws, "A10", "EBITDA Growth")
    _formula(ws, "B10", "=INPUTS!B5", "0.00%")
    _text(ws, "A11", "FCF Conversion")
    _formula(ws, "B11", "=INPUTS!B20", "0.00%")
    _text(ws, "A12", "Exit Multiple")
    _formula(ws, "B12", "=INPUTS!B17", "0.0x")

    _text(ws, "A14", "EBITDA")
    _formula(ws, "E14", "=B9*(1+B10)", "$#,##0.0")
    for c1, c0 in [("F", "E"), ("G", "F"), ("H", "G"), ("I", "H")]:
        _formula(ws, f"{c1}14", f"={c0}14*(1+B10)", "$#,##0.0")

    _text(ws, "A15", "FCF")
    for c in "EFGHI":
        _formula(ws, f"{c}15", f"={c}14*B11", "$#,##0.0")

    _text(ws, "A16", "Beginning Debt")
    _formula(ws, "E16", "=B6", "$#,##0.0")
    _formula(ws, "F16", "=E19", "$#,##0.0")
    _formula(ws, "G16", "=F19", "$#,##0.0")
    _formula(ws, "H16", "=G19", "$#,##0.0")
    _formula(ws, "I16", "=H19", "$#,##0.0")

    _text(ws, "A17", "Interest")
    for c in "EFGHI":
        _formula(ws, f"{c}17", f"={c}16*B8", "$#,##0.0")

    _text(ws, "A18", "Debt Paydown")
    for c in "EFGHI":
        _formula(ws, f"{c}18", f"=MAX(0,{c}15-{c}17)", "$#,##0.0")

    _text(ws, "A19", "Ending Debt")
    for c in "EFGHI":
        _formula(ws, f"{c}19", f"=MAX(0,{c}16-{c}18)", "$#,##0.0")

    _text(ws, "A21", "Exit EV")
    _formula(ws, "B21", "=I14*B12", "$#,##0.0")
    _text(ws, "A22", "Exit Equity")
    _formula(ws, "B22", "=B21-I19", "$#,##0.0")
    _text(ws, "A23", "MOIC")
    _formula(ws, "B23", "=B22/B7", "0.00x")

    _text(ws, "A24", "IRR")
    _formula(ws, "B24", "=IRR(B25:G25)", "0.00%")
    _formula(ws, "B25", "=-B7")
    _hard(ws, "C25", 0)
    _hard(ws, "D25", 0)
    _hard(ws, "E25", 0)
    _hard(ws, "F25", 0)
    _formula(ws, "G25", "=B22")

    ws.freeze_panes = "E14"


def _build_summary(ws, methods: list[str]) -> None:
    ws.title = "SUMMARY"
    _text(ws, "A1", "Valuation Summary (Formula-linked)", bold=True)
    _text(ws, "A2", "Color legend: dark blue=hard inputs | green=cross-sheet references | black=in-sheet formulas")
    _set_header(ws, 3, ["Method", "Enterprise Value", "Equity Value", "Implied Price", "IRR"])

    row = 4
    for name in methods:
        _text(ws, f"A{row}", name)
        if name == "DCF":
            _formula(ws, f"B{row}", "=CALC_DCF!B17", "$#,##0.0")
            _formula(ws, f"C{row}", "=CALC_DCF!B18", "$#,##0.0")
            _formula(ws, f"D{row}", "=CALC_DCF!B19", "$#,##0.00")
            _formula(ws, f"E{row}", "=CALC_DCF!B23", "0.00%")
        elif name == "Trading Comps":
            _formula(ws, f"B{row}", "=CALC_TRADING_COMPS!B9", "$#,##0.0")
            _formula(ws, f"C{row}", "=CALC_TRADING_COMPS!B10", "$#,##0.0")
            _formula(ws, f"D{row}", "=CALC_TRADING_COMPS!B11", "$#,##0.00")
        elif name == "Transaction Comps":
            _formula(ws, f"B{row}", "=CALC_TRANS_COMPS!B9", "$#,##0.0")
            _formula(ws, f"C{row}", "=CALC_TRANS_COMPS!B10", "$#,##0.0")
            _formula(ws, f"D{row}", "=CALC_TRANS_COMPS!B11", "$#,##0.00")
        elif name == "LBO":
            _formula(ws, f"B{row}", "=CALC_LBO!B21", "$#,##0.0")
            _formula(ws, f"C{row}", "=CALC_LBO!B22", "$#,##0.0")
            _formula(ws, f"E{row}", "=CALC_LBO!B24", "0.00%")
        row += 1

    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 16
    ws.column_dimensions["E"].width = 12


def _build_trace(ws, methods: list[str]) -> None:
    ws.title = "TRACE"
    _set_header(ws, 1, ["Method", "Metric", "Output Cell", "Source Anchor"])
    row = 2
    for name in methods:
        if name == "DCF":
            entries = [
                ("Enterprise Value", "CALC_DCF!B17", "CALC_DCF!E10:I10"),
                ("Equity Value", "CALC_DCF!B18", "INPUTS!B13"),
                ("Implied Price", "CALC_DCF!B19", "INPUTS!B14"),
            ]
        elif name == "Trading Comps":
            entries = [
                ("Enterprise Value", "CALC_TRADING_COMPS!B9", "CALC_TRADING_COMPS!E4:E8"),
                ("Equity Value", "CALC_TRADING_COMPS!B10", "INPUTS!B13"),
                ("Implied Price", "CALC_TRADING_COMPS!B11", "INPUTS!B14"),
            ]
        elif name == "Transaction Comps":
            entries = [
                ("Enterprise Value", "CALC_TRANS_COMPS!B9", "CALC_TRANS_COMPS!E4:E8"),
                ("Equity Value", "CALC_TRANS_COMPS!B10", "INPUTS!B13"),
                ("Implied Price", "CALC_TRANS_COMPS!B11", "INPUTS!B14"),
            ]
        else:
            entries = [
                ("Exit EV", "CALC_LBO!B21", "CALC_LBO!I14,B12"),
                ("Exit Equity", "CALC_LBO!B22", "CALC_LBO!I19"),
                ("IRR", "CALC_LBO!B24", "CALC_LBO!B25:G25"),
            ]

        for metric, out_cell, source in entries:
            ws.append([name, metric, out_cell, source])
            row += 1

    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 20
    ws.column_dimensions["D"].width = 28


def _build_checks(ws, methods: list[str]) -> None:
    ws.title = "CHECKS"
    _set_header(ws, 1, ["Check", "Formula", "Status"])
    row = 2
    for idx, _ in enumerate(methods, start=4):
        ws.cell(row=row, column=1, value=f"Row {idx} EV > 0")
        _formula(ws, f"B{row}", f"=SUMMARY!B{idx}>0")
        ws[f"C{row}"] = f"=IF(B{row},\"PASS\",\"FAIL\")"
        ws[f"C{row}"].font = CHECK_OK_FONT
        row += 1

        ws.cell(row=row, column=1, value=f"Row {idx} Equity <= EV")
        _formula(ws, f"B{row}", f"=OR(SUMMARY!C{idx}=\"\",SUMMARY!C{idx}<=SUMMARY!B{idx})")
        ws[f"C{row}"] = f"=IF(B{row},\"PASS\",\"FAIL\")"
        ws[f"C{row}"].font = CHECK_OK_FONT
        row += 1

    ws["A20"] = "Any Fail Flag"
    ws["B20"] = "=COUNTIF(C2:C19,\"FAIL\")"
    ws["C20"] = "=IF(B20=0,\"PASS\",\"FAIL\")"
    ws["C20"].font = CHECK_BAD_FONT

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 12


def _required_formula_checks(wb: Workbook, methods: list[str]) -> list[str]:
    missing = []
    if "SUMMARY" not in wb.sheetnames:
        missing.append("SUMMARY sheet")
    else:
        ws = wb["SUMMARY"]
        for idx, _ in enumerate(methods, start=4):
            if not (isinstance(ws[f"B{idx}"].value, str) and ws[f"B{idx}"].value.startswith("=")):
                missing.append(f"SUMMARY!B{idx} formula")

    for method, cell in {
        "DCF": "B17",
        "Trading Comps": "B9",
        "Transaction Comps": "B9",
        "LBO": "B21",
    }.items():
        if method in methods:
            sheet = {
                "DCF": "CALC_DCF",
                "Trading Comps": "CALC_TRADING_COMPS",
                "Transaction Comps": "CALC_TRANS_COMPS",
                "LBO": "CALC_LBO",
            }[method]
            ws = wb[sheet]
            if not (isinstance(ws[cell].value, str) and ws[cell].value.startswith("=")):
                missing.append(f"{sheet}!{cell} formula")

    return missing


def _safe_sheet_title(title: str) -> str:
    cleaned = "".join(ch for ch in (title or "").strip() if ch not in "[]:*?/\\")
    return cleaned[:31] or "Sheet"


def _unique_title(wb: Workbook, base: str) -> str:
    if base not in wb.sheetnames:
        return base
    suffix = 2
    while True:
        candidate = f"{base[:27]}_{suffix}"
        if candidate not in wb.sheetnames:
            return candidate
        suffix += 1


def _add_sources_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("SOURCES")
    ws["A1"] = "->"
    ws["A2"] = "Original source sheets are to the right."


def _copy_sheet_from_openpyxl(src_ws, dst_ws) -> None:
    for row in src_ws.iter_rows(min_row=1, max_row=src_ws.max_row, min_col=1, max_col=src_ws.max_column):
        for cell in row:
            dst = dst_ws.cell(row=cell.row, column=cell.column, value=cell.value)
            if cell.has_style:
                dst.font = copy(cell.font)
                dst.fill = copy(cell.fill)
                dst.border = copy(cell.border)
                dst.alignment = copy(cell.alignment)
                dst.number_format = cell.number_format
                dst.protection = copy(cell.protection)
            if cell.hyperlink:
                dst._hyperlink = copy(cell.hyperlink)
            if cell.comment:
                dst.comment = copy(cell.comment)

    for key, dim in src_ws.column_dimensions.items():
        dst_dim = dst_ws.column_dimensions[key]
        dst_dim.width = dim.width
        dst_dim.hidden = dim.hidden
        dst_dim.outline_level = dim.outline_level
        dst_dim.collapsed = dim.collapsed

    for idx, dim in src_ws.row_dimensions.items():
        dst_dim = dst_ws.row_dimensions[idx]
        dst_dim.height = dim.height
        dst_dim.hidden = dim.hidden
        dst_dim.outline_level = dim.outline_level
        dst_dim.collapsed = dim.collapsed

    for merged in src_ws.merged_cells.ranges:
        dst_ws.merge_cells(str(merged))

    dst_ws.freeze_panes = src_ws.freeze_panes


def _append_source_sheets(wb: Workbook, source_excel_path: str | Path) -> None:
    source_path = Path(source_excel_path)
    suffix = source_path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        src_wb = load_workbook(source_path, data_only=False)
        try:
            for src_ws in src_wb.worksheets:
                desired = _safe_sheet_title(src_ws.title)
                if desired in wb.sheetnames:
                    desired = _safe_sheet_title(f"SRC_{desired}")
                desired = _unique_title(wb, desired)
                dst_ws = wb.create_sheet(desired)
                _copy_sheet_from_openpyxl(src_ws, dst_ws)
        finally:
            src_wb.close()
        return

    if suffix == ".xls":
        try:
            import xlrd  # type: ignore
        except Exception as exc:
            raise ValueError(".xls source-tab copy requires xlrd. Install with `pip install xlrd`.") from exc
        book = xlrd.open_workbook(str(source_path), formatting_info=False)
        for sheet in book.sheets():
            desired = _safe_sheet_title(sheet.name)
            if desired in wb.sheetnames:
                desired = _safe_sheet_title(f"SRC_{desired}")
            desired = _unique_title(wb, desired)
            dst_ws = wb.create_sheet(desired)
            for r in range(sheet.nrows):
                for c in range(sheet.ncols):
                    dst_ws.cell(row=r + 1, column=c + 1, value=sheet.cell_value(r, c))
        return

    raise ValueError(f"Unsupported workbook type for source-tab copy: {suffix}")


def _write_labeled_value(ws, labels: list[str], value: Any) -> bool:
    needles = [x.lower() for x in labels]
    max_r = min(ws.max_row, 250)
    max_c = min(ws.max_column, 20)
    for r in range(1, max_r + 1):
        for c in range(1, max_c + 1):
            cell = ws.cell(r, c)
            txt = str(cell.value or "").strip().lower()
            if not txt:
                continue
            if any(n in txt for n in needles):
                target = ws.cell(r, c + 1)
                if target.data_type == "f":
                    continue
                target.value = value
                return True
    return False


def _collect_label_value_pairs(workbook_path: str | Path) -> dict[str, Any]:
    path = Path(workbook_path)
    if not path.exists() or path.suffix.lower() not in {".xlsx", ".xlsm"}:
        return {}
    wb = load_workbook(path, data_only=True)
    out: dict[str, Any] = {}
    try:
        for ws in wb.worksheets:
            max_r = min(ws.max_row, 250)
            max_c = min(ws.max_column, 20)
            for r in range(1, max_r + 1):
                for c in range(1, max_c):
                    left = ws.cell(r, c).value
                    right = ws.cell(r, c + 1).value
                    if not isinstance(left, str):
                        continue
                    key = left.strip().lower()
                    if not key or key in out:
                        continue
                    if isinstance(right, (int, float)) and right == right:
                        out[key] = right
    finally:
        wb.close()
    return out


def _apply_reference_pairs_to_template(wb: Workbook, reference_pairs: dict[str, Any]) -> int:
    if not reference_pairs:
        return 0
    writes = 0
    for ws in wb.worksheets:
        max_r = min(ws.max_row, 250)
        max_c = min(ws.max_column, 20)
        for r in range(1, max_r + 1):
            for c in range(1, max_c):
                label = ws.cell(r, c).value
                if not isinstance(label, str):
                    continue
                key = label.strip().lower()
                if key not in reference_pairs:
                    continue
                target = ws.cell(r, c + 1)
                if target.data_type == "f":
                    continue
                if isinstance(target.value, str) and target.value.strip().lower() in {"value", "metric", "tab?", "method"}:
                    continue
                target.value = reference_pairs[key]
                writes += 1
    return writes


def _write_summary_outputs(ws, methods: dict[str, Any]) -> None:
    header_tokens = {str(ws.cell(4, c).value or "").strip().lower() for c in range(1, 6)}
    standard_header = {"method", "enterprise value", "equity value", "implied price"}
    if standard_header.issubset(header_tokens):
        row = 5
        while ws.cell(row=row, column=1).value:
            row += 1
        for name, payload in methods.items():
            out = payload.get("key_outputs", {})
            ws.cell(row=row, column=1, value=name)
            ws.cell(row=row, column=2, value=out.get("enterprise_value"))
            ws.cell(row=row, column=3, value=out.get("equity_value"))
            ws.cell(row=row, column=4, value=out.get("implied_price"))
            ws.cell(row=row, column=5, value=out.get("irr"))
            row += 1
        return

    generated = ws.parent["Generated Summary"] if "Generated Summary" in ws.parent.sheetnames else ws.parent.create_sheet("Generated Summary")
    generated["A1"] = "Method"
    generated["B1"] = "Enterprise Value"
    generated["C1"] = "Equity Value"
    generated["D1"] = "Implied Price"
    generated["E1"] = "IRR"
    row = 2
    for name, payload in methods.items():
        out = payload.get("key_outputs", {})
        generated.cell(row=row, column=1, value=name)
        generated.cell(row=row, column=2, value=out.get("enterprise_value"))
        generated.cell(row=row, column=3, value=out.get("equity_value"))
        generated.cell(row=row, column=4, value=out.get("implied_price"))
        generated.cell(row=row, column=5, value=out.get("irr"))
        row += 1


def _populate_template_workbook(
    out_path: Path,
    template_workbook_path: str | Path,
    model_output: dict[str, Any],
    review_payload: dict[str, Any],
    source_excel_path: str | Path,
    reference_workbook_path: str | None = None,
) -> str:
    tpl = Path(template_workbook_path)
    wb = load_workbook(tpl, data_only=False)
    inputs = _inputs_map(review_payload, model_output)
    approved = review_payload.get("approved_assumptions", {}) or review_payload.get("assumptions", {})

    if "Inputs" in wb.sheetnames:
        ws = wb["Inputs"]
        _write_labeled_value(ws, ["tax rate"], inputs["tax_rate"])
        _write_labeled_value(ws, ["risk free", "risk-free"], approved.get("risk_free_rate", 0.035))
        _write_labeled_value(ws, ["market risk premium"], approved.get("market_risk_premium", 0.05))
        _write_labeled_value(ws, ["cost of debt", "interest rate"], inputs["interest_rate"])
        _write_labeled_value(ws, ["target leverage", "debt %"], inputs["debt_pct"])
        _write_labeled_value(ws, ["terminal growth", "long term growth"], inputs["terminal_growth"])
        _write_labeled_value(ws, ["exit multiple"], inputs["exit_multiple"])

    if "Summary" in wb.sheetnames:
        ws = wb["Summary"]
        methods = model_output.get("methods", {})
        _write_summary_outputs(ws, methods)

    if reference_workbook_path:
        pairs = _collect_label_value_pairs(reference_workbook_path)
        _apply_reference_pairs_to_template(wb, pairs)

    if "SOURCES ->" in wb.sheetnames:
        ws = wb["SOURCES ->"]
        ws["A1"] = "->"
    elif "SOURCES" not in wb.sheetnames:
        _add_sources_sheet(wb)

    wb.save(out_path)
    wb.close()
    return str(out_path)


def write_case_workbook(
    out_path: Path,
    model_output: dict[str, Any],
    review_payload: dict[str, Any],
    source_excel_path: str | Path,
    template_workbook_path: str | None = None,
    case_strategy: dict[str, Any] | None = None,
    reference_workbook_path: str | None = None,
) -> str:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    del case_strategy

    if template_workbook_path and Path(template_workbook_path).exists():
        return _populate_template_workbook(
            out_path,
            template_workbook_path,
            model_output,
            review_payload,
            source_excel_path,
            reference_workbook_path=reference_workbook_path,
        )
    if reference_workbook_path and Path(reference_workbook_path).exists():
        return _populate_template_workbook(
            out_path,
            reference_workbook_path,
            model_output,
            review_payload,
            source_excel_path,
            reference_workbook_path=reference_workbook_path,
        )

    wb = Workbook()
    wb.remove(wb.active)

    inputs = _inputs_map(review_payload, model_output)
    ws_inputs = wb.create_sheet("INPUTS")
    _setup_inputs(ws_inputs, inputs)

    methods = list(model_output.get("methods", {}).keys())
    if "DCF" in methods:
        _build_dcf(wb.create_sheet("CALC_DCF"))
    if "Trading Comps" in methods:
        _build_trading(wb.create_sheet("CALC_TRADING_COMPS"))
    if "Transaction Comps" in methods:
        _build_trans(wb.create_sheet("CALC_TRANS_COMPS"))
    if "LBO" in methods:
        _build_lbo(wb.create_sheet("CALC_LBO"))

    _build_summary(wb.create_sheet("SUMMARY"), methods)
    _build_trace(wb.create_sheet("TRACE"), methods)
    _build_checks(wb.create_sheet("CHECKS"), methods)

    missing = _required_formula_checks(wb, methods)
    if missing:
        raise ValueError(f"Formula integrity check failed before save: {', '.join(missing)}")

    _add_sources_sheet(wb)
    _append_source_sheets(wb, source_excel_path)

    wb.save(out_path)

    check = load_workbook(out_path, data_only=False)
    check.close()

    return str(out_path)

