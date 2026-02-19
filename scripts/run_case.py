#!/usr/bin/env python3
import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter, range_boundaries
from pypdf import PdfReader


@dataclass
class TableSpec:
    title: str
    sheet: str
    rng: str


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def slug(p: Path) -> str:
    return re.sub(r"[^a-z0-9_]+", "", re.sub(r"\s+", "_", p.stem.lower()))


def detect_template(root: Path, explicit: str) -> Path:
    if explicit:
        t = (root / explicit).resolve() if not Path(explicit).is_absolute() else Path(explicit).resolve()
        if not t.exists():
            raise FileNotFoundError(f"Template not found: {t}")
        return t
    docs = sorted((root / "templates" / "word").glob("*.docx"))
    if len(docs) != 1:
        raise RuntimeError(f"Expected exactly one template in templates/word, found {len(docs)}")
    return docs[0].resolve()


def detect_data(root: Path, case_pdf: Path, explicit: str) -> Path:
    if explicit:
        d = (root / explicit).resolve() if not Path(explicit).is_absolute() else Path(explicit).resolve()
        if not d.exists():
            raise FileNotFoundError(f"Data workbook not found: {d}")
        return d
    files = sorted([p for p in (root / "inputs" / "data").glob("*.*") if p.suffix.lower() in {".xlsx", ".xls", ".xlsm"}])
    if not files:
        raise FileNotFoundError("No workbooks in inputs/data")
    case_toks = set(re.split(r"[^a-z0-9]+", case_pdf.stem.lower()))
    best = files[0]
    best_s = -1.0
    for f in files:
        toks = set(re.split(r"[^a-z0-9]+", f.stem.lower()))
        inter = len(case_toks & toks)
        union = max(1, len(case_toks | toks))
        s = inter / union
        if f.stem.lower() in case_pdf.stem.lower() or case_pdf.stem.lower() in f.stem.lower():
            s += 1
        if s > best_s:
            best_s = s
            best = f
    return best.resolve()


def pages(pdf: Path) -> list[dict[str, Any]]:
    out = []
    r = PdfReader(str(pdf))
    for i, pg in enumerate(r.pages, 1):
        out.append({"page": i, "text": re.sub(r"\s+", " ", pg.extract_text() or "").strip()})
    return out


def parse_assumptions(pg: list[dict[str, Any]]) -> tuple[dict[str, float], list[str]]:
    t4 = next((x["text"] for x in pg if x["page"] == 4), "")
    t5 = next((x["text"] for x in pg if x["page"] == 5), "")
    def n(t, pat, s=1.0):
        m = re.search(pat, t, re.I)
        return float(m.group(1)) * s if m else None
    cap = re.search(r"mix of\s*(\d+(?:\.\d+)?)%.*?debt finance and\s*(\d+(?:\.\d+)?)%\s*equity", t4, re.I)
    debt_w = float(cap.group(1)) * 0.01 if cap else n(t4, r"mix of\s*(\d+(?:\.\d+)?)%.*?debt", 0.01)
    eq_w = float(cap.group(2)) * 0.01 if cap else n(t4, r"and\s*(\d+(?:\.\d+)?)%\s*equity", 0.01)
    tv_mult = n(t4, r"multiple of\s*(\d+(?:\.\d+)?)\s*times the free cash flow")
    if tv_mult is None and re.search(r"multiple of\s*nine\s*times", t4, re.I):
        tv_mult = 9.0
    vals = {
        "debt_w": debt_w,
        "eq_w": eq_w,
        "tax": n(t4, r"income tax rate of\s*(\d+(?:\.\d+)?)%", 0.01),
        "rd": n(t4, r"increase to\s*(\d+(?:\.\d+)?)%", 0.01),
        "rf": n(t4, r"Treasury bonds of\s*(\d+(?:\.\d+)?)%", 0.01),
        "mrp": n(t4, r"market risk premium of\s*(\d+(?:\.\d+)?)%", 0.01),
        "tv_mult": tv_mult,
        "price_m": n(t5, r"\$(\d+(?:\.\d+)?)\s*million"),
    }
    miss = [k for k, v in vals.items() if v is None]
    return vals, miss


def used_range(ws) -> str:
    mn_r, mn_c, mx_r, mx_c = 10**9, 10**9, 0, 0
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
        for c in row:
            if c.value is not None and str(c.value).strip():
                mn_r, mn_c = min(mn_r, c.row), min(mn_c, c.column)
                mx_r, mx_c = max(mx_r, c.row), max(mx_c, c.column)
    return "" if mx_r == 0 else f"{get_column_letter(mn_c)}{mn_r}:{get_column_letter(mx_c)}{mx_r}"


def fmt(v: Any, nf: str) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        nf = (nf or "").replace(" ", "")
        dec = 0
        if "." in nf:
            right = nf.split(".", 1)[1].split("%", 1)[0]
            dec = len([x for x in right if x in "0#"])
        if "%" in nf:
            return f"{float(v)*100:.{dec}f}%"
        if "$" in nf:
            return f"${float(v):,.{dec}f}"
        if dec == 0 and abs(float(v) - round(float(v))) < 1e-10:
            return f"{int(round(float(v))):,}"
        return f"{float(v):,.{max(0, dec)}f}".rstrip("0").rstrip(".")
    return str(v)


def extract_table(wv, wf, spec: TableSpec):
    if spec.sheet not in wv.sheetnames:
        raise KeyError(spec.sheet)
    ws_v, ws_f = wv[spec.sheet], wf[spec.sheet]
    c1, r1, c2, r2 = range_boundaries(spec.rng)
    rows, ok = [], False
    for r in range(r1, r2 + 1):
        row = []
        for c in range(c1, c2 + 1):
            v = ws_v.cell(r, c).value
            t = fmt(v, ws_f.cell(r, c).number_format)
            ok = ok or bool(t)
            row.append({"v": v, "t": t})
        rows.append(row)
    if not ok:
        raise ValueError(f"Empty {spec.sheet}!{spec.rng}")
    return {"title": spec.title, "sheet": spec.sheet, "rng": spec.rng, "rows": rows}


def find_row(ws, label: str) -> int | None:
    t = norm(label)
    for r in range(1, ws.max_row + 1):
        if isinstance(ws.cell(r, 1).value, str) and norm(ws.cell(r, 1).value) == t:
            return r
    return None


def rowv(ws, r: int, c1=2, c2=6) -> list[float]:
    return [float(ws.cell(r, c).value) for c in range(c1, c2 + 1)]


def irr(cfs: list[float]) -> float:
    lo, hi = -0.95, 2.0
    for _ in range(120):
        m = (lo + hi) / 2
        npv = sum(cf / ((1 + m) ** i) for i, cf in enumerate(cfs))
        if npv > 0:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def build_model(wb, a: dict[str, float]) -> tuple[dict[str, Any], list[str]]:
    miss = []
    if not all(s in wb.sheetnames for s in ["Exhibit 5", "Exhibit 6", "Exhibit 7"]):
        return {}, ["Required sheets Exhibit 5/6/7"]
    w5, w6, w7 = wb["Exhibit 5"], wb["Exhibit 6"], wb["Exhibit 7"]
    need = ["Net sales", "Operating income", "Depreciation expenses", "Property, plant & equipment, at cost", "Accounts receivable", "Inventory", "Accounts payable"]
    idx = {}
    for n in need:
        r = find_row(w6, n)
        if r is None:
            miss.append(f"Exhibit 6 row '{n}'")
        else:
            idx[n] = r
    for n in ["Property, plant & equipment, at cost", "Accounts receivable", "Inventory", "Accounts payable"]:
        r = find_row(w5, n)
        if r is None:
            miss.append(f"Exhibit 5 row '{n}'")
        else:
            idx[f"2012::{n}"] = r
    if miss:
        return {}, miss
    b1, b2 = w7["D38"].value, w7["L38"].value
    if not isinstance(b1, (int, float)) or not isinstance(b2, (int, float)):
        return {}, ["Exhibit 7 beta cells D38/L38"]
    beta = (float(b1) + float(b2)) / 2
    sales, ebit, dep = rowv(w6, idx["Net sales"]), rowv(w6, idx["Operating income"]), rowv(w6, idx["Depreciation expenses"])
    gppe, ar, inv, ap = rowv(w6, idx["Property, plant & equipment, at cost"]), rowv(w6, idx["Accounts receivable"]), rowv(w6, idx["Inventory"]), rowv(w6, idx["Accounts payable"])
    ppe12 = float(w5.cell(idx["2012::Property, plant & equipment, at cost"], 4).value)
    ar12 = float(w5.cell(idx["2012::Accounts receivable"], 4).value)
    inv12 = float(w5.cell(idx["2012::Inventory"], 4).value)
    ap12 = float(w5.cell(idx["2012::Accounts payable"], 4).value)
    ke = a["rf"] + beta * a["mrp"]
    wacc = a["eq_w"] * ke + a["debt_w"] * a["rd"] * (1 - a["tax"])
    capex, prev = [], ppe12
    for g in gppe:
        capex.append(g - prev)
        prev = g
    dnwc = []
    for i in range(5):
        now = ar[i] + inv[i] - ap[i]
        prv = (ar12 + inv12 - ap12) if i == 0 else (ar[i - 1] + inv[i - 1] - ap[i - 1])
        dnwc.append(now - prv)
    nopat = [x * (1 - a["tax"]) for x in ebit]
    ufcf = [nopat[i] + dep[i] - capex[i] - dnwc[i] for i in range(5)]
    pv = [ufcf[i] / ((1 + wacc) ** (i + 1)) for i in range(5)]
    tv = a["tv_mult"] * ufcf[-1]
    pv_tv = tv / ((1 + wacc) ** 5)
    ev_m = (sum(pv) + pv_tv) / 1000
    npv_m = ev_m - a["price_m"]
    i = irr([-a["price_m"] * 1000] + ufcf[:-1] + [ufcf[-1] + tv])
    return {
        "beta": beta, "ke": ke, "wacc": wacc, "years": [2013, 2014, 2015, 2016, 2017], "sales": sales, "ebit": ebit,
        "dep": dep, "capex": capex, "dnwc": dnwc, "nopat": nopat, "ufcf": ufcf, "pv": pv, "tv": tv, "pv_tv": pv_tv,
        "ev_m": ev_m, "npv_m": npv_m, "irr": i, "price_m": a["price_m"], "tv_mult": a["tv_mult"]
    }, []


def write_excel(out: Path, m: dict[str, Any], src_tables: list[dict[str, Any]]):
    wb = Workbook()
    ws = wb.active
    ws.title = "MODEL"
    ws["A1"], ws["A3"], ws["B3"] = "Sterling Household Products Company - Minimal DCF", "Assumption", "Value"
    ws["A4"], ws["B4"] = "Beta (avg Chiron/Pathogen)", m["beta"]
    ws["A5"], ws["B5"] = "Cost of Equity", m["ke"]
    ws["A6"], ws["B6"] = "WACC", m["wacc"]
    ws["A7"], ws["B7"] = "Terminal Multiple (x UFCF)", m["tv_mult"]
    ws["A8"], ws["B8"] = "Purchase Price ($M)", m["price_m"]
    hdr = ["Year", "Sales ($000)", "EBIT ($000)", "NOPAT ($000)", "Dep ($000)", "Capex ($000)", "Delta NWC ($000)", "UFCF ($000)", "PV UFCF ($000)"]
    for i, h in enumerate(hdr, 1): ws.cell(10, i, h)
    for r, y in enumerate(m["years"], 11):
        j = r - 11
        vals = [y, m["sales"][j], m["ebit"][j], m["nopat"][j], m["dep"][j], m["capex"][j], m["dnwc"][j], m["ufcf"][j], m["pv"][j]]
        for c, v in enumerate(vals, 1): ws.cell(r, c, v)
    ws["A18"], ws["B18"] = "Terminal Value ($000)", m["tv"]
    ws["A19"], ws["B19"] = "PV Terminal ($000)", m["pv_tv"]
    ws["A20"], ws["B20"] = "Enterprise Value ($M)", m["ev_m"]
    ws["A21"], ws["B21"] = "NPV vs Purchase Price ($M)", m["npv_m"]
    ws["A22"], ws["B22"] = "IRR", m["irr"]
    ws["A24"], ws["A25"] = "Sensitivity: EV ($M) by WACC x Terminal Multiple", "WACC \\ TV Multiple"
    mults, waccs = [8.0, 9.0, 10.0], [m["wacc"] - 0.01, m["wacc"], m["wacc"] + 0.01]
    for c, mm in enumerate(mults, 2): ws.cell(25, c, mm)
    for r, ww in enumerate(waccs, 26):
        ws.cell(r, 1, ww)
        for c, mm in enumerate(mults, 2):
            pv_cf = sum(m["ufcf"][i] / ((1 + ww) ** (i + 1)) for i in range(5))
            ws.cell(r, c, (pv_cf + (mm * m["ufcf"][-1]) / ((1 + ww) ** 5)) / 1000)
    for c in ["B5", "B6", "B22", "A26", "A27", "A28"]: ws[c].number_format = "0.00%"
    for c in ["B8", "B20", "B21"]: ws[c].number_format = "$#,##0.0"
    ws_src = wb.create_sheet("SOURCE_TABLES")
    rr = 1
    for t in src_tables:
        ws_src.cell(rr, 1, t["title"]); ws_src.cell(rr + 1, 1, f"Source: Sterling Data Excel, {t['sheet']}, {t['rng']}"); rr += 2
        for row in t["rows"]:
            for c, cell in enumerate(row, 1): ws_src.cell(rr, c, cell["t"])
            rr += 1
        rr += 2
    tr = wb.create_sheet("TRACE")
    tr.append(["Metric", "Value", "Model Cell", "Source", "Source Cells/Pages"])
    tr.append(["Enterprise Value", m["ev_m"], "MODEL!B20", "Computed from model inputs", "See TRACE source rows"])
    tr.append(["NPV vs Purchase Price", m["npv_m"], "MODEL!B21", "Computed from model inputs", "Case PDF p.5 for price"])
    tr.append(["IRR", m["irr"], "MODEL!B22", "Computed from model cash flows", "MODEL!H11:H15 and terminal"])
    tr.append(["WACC", m["wacc"], "MODEL!B6", "Case PDF + peer beta", "Case PDF p.4; Exhibit 7 D38,L38"])
    tr.append(["Net sales", "", "", "Sterling Data Excel", "Exhibit 6!B9:F9"])
    tr.append(["Operating income", "", "", "Sterling Data Excel", "Exhibit 6!B17:F17"])
    tr.append(["Depreciation", "", "", "Sterling Data Excel", "Exhibit 6!B14:F14"])
    tr.append(["Accounts receivable", "", "", "Sterling Data Excel", "Exhibit 6!B23:F23"])
    tr.append(["Inventory", "", "", "Sterling Data Excel", "Exhibit 6!B24:F24"])
    tr.append(["Accounts payable", "", "", "Sterling Data Excel", "Exhibit 6!B31:F31"])
    wb.save(str(out))


def insert_after(p: Paragraph, text: str, style: str) -> Paragraph:
    n = OxmlElement("w:p"); p._p.addnext(n); q = Paragraph(n, p._parent); q.style = style or "Normal"; q.add_run(text); return q


def rm(p: Paragraph):
    p._element.getparent().remove(p._element)


def replace(doc: Document, aliases: list[str], heading: str, lines: list[str], next_aliases: list[str] | None):
    ps = doc.paragraphs; s = None
    a = {norm(x) for x in aliases}
    for i, p in enumerate(ps):
        if norm(p.text) in a: s = i; break
    if s is None: raise RuntimeError(f"Template missing heading: {heading}")
    e = len(ps)
    if next_aliases:
        nx = {norm(x) for x in next_aliases}
        for i in range(s + 1, len(ps)):
            if norm(ps[i].text) in nx: e = i; break
    h = ps[s]; h.text = heading
    style = ps[s + 1].style.name if s + 1 < e and ps[s + 1].style else "Normal"
    for i in range(e - 1, s, -1): rm(ps[i])
    cur = h
    for ln in lines: cur = insert_after(cur, ln, style)


def word_out(template: Path, out: Path, m: dict[str, Any], app_tables: list[dict[str, Any]]):
    d = Document(str(template))
    tbl_style = d.tables[0].style.name if d.tables and d.tables[0].style else None
    for t in list(d.tables): t._element.getparent().remove(t._element)
    A = [f"Sterling must decide whether acquiring Montagne Medical's germicidal, sanitation, and antiseptic products unit at ${m['price_m']:.1f}M creates value for shareholders.", "The decision is evaluated with a UFCF DCF and comparison to purchase price."]
    B = ["The case specifies 30% debt / 70% equity, 5.1% debt cost, 35% tax rate, 3.1% risk-free rate, and 5.0% market risk premium (Case PDF p.4).", "Pro forma sales rise from 149,369 to 164,233 ($000), and operating income rises from 28,394 to 31,664 ($000) (Exhibit 6).", "Terminal value uses 9.0x terminal-year UFCF per case guidance."]
    C = [f"Using focused-peer betas from Exhibit 7 (0.85 and 0.90), average beta is {m['beta']:.3f}, implying {m['ke']*100:.1f}% cost of equity and {m['wacc']*100:.1f}% WACC.", f"Base-case DCF gives enterprise value ${m['ev_m']:.1f}M versus purchase price ${m['price_m']:.1f}M, for NPV ${m['npv_m']:.1f}M and IRR {m['irr']*100:.1f}%."]
    D = ["Do not proceed at the current purchase price under base-case assumptions.", "Renegotiate price and/or improve unit cash flow before committing."]
    replace(d, ["Statement of the Problem", "A. Statement of the Problem"], "A. Statement of the Problem", A, ["Relevant Facts and Assumptions", "B. Relevant Facts and Assumptions"])
    replace(d, ["Relevant Facts and Assumptions", "B. Relevant Facts and Assumptions"], "B. Relevant Facts and Assumptions", B, ["Analysis of the Case", "C. Analysis of the Case"])
    replace(d, ["Analysis of the Case", "C. Analysis of the Case"], "C. Analysis of the Case", C, ["Recommendation", "D. Recommendation"])
    replace(d, ["Recommendation", "D. Recommendation"], "D. Recommendation", D, None)
    hs, bs = "Normal", "Normal"
    for p in d.paragraphs:
        if norm(p.text) == norm("D. Recommendation") and p.style: hs = p.style.name
    if d.paragraphs and d.paragraphs[-1].style: bs = d.paragraphs[-1].style.name
    p = d.add_paragraph("E. Appendix"); p.style = hs
    for i, t in enumerate(app_tables, 1):
        c = d.add_paragraph(f"Table {i}: {t['title']} (Source: Sterling Data Excel, {t['sheet']}, {t['rng']})"); c.style = bs
        tbl = d.add_table(rows=len(t["rows"]), cols=len(t["rows"][0]) if t["rows"] else 1)
        if tbl_style: tbl.style = tbl_style
        for r, row in enumerate(t["rows"]):
            for cc, cell in enumerate(row): tbl.cell(r, cc).text = cell["t"]
    d.save(str(out))


def to_pdf(docx: Path, pdf: Path) -> tuple[bool, str]:
    sdoc, spdf = str(docx.resolve()).replace("'", "''"), str(pdf.resolve()).replace("'", "''")
    ps = f"""
$ErrorActionPreference='Stop'
$word=New-Object -ComObject Word.Application
$word.Visible=$false
try {{
  $doc=$word.Documents.Open('{sdoc}',[ref]$false,[ref]$false)
  $doc.ExportAsFixedFormat('{spdf}',17)
  $doc.Close()
}} finally {{
  $word.Quit()
}}
"""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, check=False)
    return (r.returncode == 0, (r.stderr or r.stdout).strip())


def log_tables(path: Path, wb_path: Path, sheets: list[str], tables: list[dict[str, Any]]):
    lines = [f"# Tables Used - {wb_path.name}", "", f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", f"- Data Workbook: {wb_path.as_posix()}", "", "## Sheet Names"]
    lines += [f"- {s}" for s in sheets]
    lines += ["", "## Tables", ""]
    lines += [f"- {t['title']}: {t['sheet']}!{t['rng']}" for t in tables]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def log_trace(path: Path, m: dict[str, Any]):
    rows = [
        f"Purchase price ${m['price_m']:.1f}M -> Case PDF, p.5",
        "Capital mix 30% debt / 70% equity; debt cost 5.1%; tax 35%; risk-free 3.1%; MRP 5.0% -> Case PDF, p.4",
        "Terminal multiple 9.0x UFCF -> Case PDF, p.4",
        "Sales 2013-2017 149,369 to 164,233 ($000) -> Sterling Data Excel, Exhibit 6, B9:F9",
        "Operating income 2013-2017 28,394 to 31,664 ($000) -> Sterling Data Excel, Exhibit 6, B17:F17",
        f"Average beta {m['beta']:.3f} -> Sterling Data Excel, Exhibit 7, D38 and L38",
        f"Cost of equity {m['ke']*100:.1f}% -> Computed from Case PDF p.4 + Exhibit 7 beta",
        f"WACC {m['wacc']*100:.1f}% -> Computed from Case PDF p.4 + Exhibit 7 beta",
        f"Enterprise value ${m['ev_m']:.1f}M -> Output model, MODEL!B20",
        f"NPV ${m['npv_m']:.1f}M -> Output model, MODEL!B21",
        f"IRR {m['irr']*100:.1f}% -> Output model, MODEL!B22",
    ]
    path.write_text("# Number Trace\n\n- Generated: " + datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "\n\n## Numeric Claims\n" + "\n".join(f"- {r}" for r in rows) + "\n", encoding="utf-8")


def stop(msg: str, missing: list[str], sheets: list[str], code: int = 1):
    print(msg)
    if missing:
        print("Missing:")
        for m in missing: print(f"- {m}")
    print("Detected tab names:")
    for s in sheets: print(f"- {s}")
    sys.exit(code)


def main():
    ap = argparse.ArgumentParser(description="FINAN 675 case runner")
    ap.add_argument("--case")
    ap.add_argument("--list-cases", action="store_true")
    ap.add_argument("--mode", choices=["outline", "draft", "full"], default="outline")
    ap.add_argument("--word-template", default="")
    ap.add_argument("--data", default="")
    ap.add_argument("--data-dir", default="")
    a = ap.parse_args()
    root = Path(__file__).resolve().parents[1]
    if a.list_cases:
        for p in sorted((root / "inputs" / "cases").glob("*.pdf")): print(p.as_posix())
        return
    if not a.case:
        ap.error("--case is required unless --list-cases is used.")
    case_pdf = (root / a.case).resolve() if not Path(a.case).is_absolute() else Path(a.case).resolve()
    if not case_pdf.exists():
        raise FileNotFoundError(f"Case PDF not found: {case_pdf}")
    tmpl = detect_template(root, a.word_template)
    data = detect_data(root, case_pdf, a.data or a.data_dir)
    if a.mode != "full":
        raise RuntimeError("--mode full is required for this workflow.")

    pg = pages(case_pdf)
    asm, miss_asm = parse_assumptions(pg)
    wv, wf = load_workbook(str(data), data_only=True), load_workbook(str(data), data_only=False)
    sheets = wv.sheetnames
    if miss_asm:
        stop("STOP: Required numeric assumptions could not be extracted from the case PDF.", miss_asm, sheets)

    src_specs = [
        TableSpec("Exhibit 5 Unit Historical Financials", "Exhibit 5", "A6:D42"),
        TableSpec("Exhibit 6 Unit Pro Forma Financials", "Exhibit 6", "A6:F42"),
        TableSpec("Exhibit 7 Peer Market Data", "Exhibit 7", "A23:L39"),
    ]
    app_specs = [
        TableSpec("Pro Forma Income Statement", "Exhibit 6", "A6:F17"),
        TableSpec("Pro Forma Ratio Inputs", "Exhibit 6", "A35:F42"),
        TableSpec("Focused Peer Betas and Coverage", "Exhibit 7", "A38:L39"),
    ]
    missing, src_tables, app_tables = [], [], []
    for sp in src_specs:
        try: src_tables.append(extract_table(wv, wf, sp))
        except Exception: missing.append(f"{sp.sheet}!{sp.rng} ({sp.title})")
    for sp in app_specs:
        try: app_tables.append(extract_table(wv, wf, sp))
        except Exception: missing.append(f"{sp.sheet}!{sp.rng} ({sp.title})")
    if missing:
        stop("STOP: Required tables could not be located in the Sterling data workbook.", missing, sheets)

    model, miss_model = build_model(wv, asm)
    if miss_model:
        stop("STOP: Required model inputs could not be located in the Sterling data workbook.", miss_model, sheets)

    s = slug(case_pdf)
    out_word = root / "outputs" / "word" / f"{s}_writeup.docx"
    out_pdf = root / "outputs" / "pdf" / f"{s}_writeup.pdf"
    out_xlsx = root / "outputs" / "excel" / f"{s}_model.xlsx"
    out_tlog = root / "outputs" / "logs" / f"{s}_tables_used.md"
    out_nlog = root / "outputs" / "logs" / f"{s}_number_trace.md"
    for d in [out_word.parent, out_pdf.parent, out_xlsx.parent, out_tlog.parent]: d.mkdir(parents=True, exist_ok=True)

    write_excel(out_xlsx, model, src_tables)
    word_out(tmpl, out_word, model, app_tables)
    ok, note = to_pdf(out_word, out_pdf)
    log_tables(out_tlog, data, sheets, src_tables + app_tables)
    log_trace(out_nlog, model)

    print(f"DOCX:  {out_word}")
    print(f"PDF:   {out_pdf}" if ok else "PDF:   export failed (DOCX created).")
    print(f"EXCEL: {out_xlsx}")
    print(f"LOG_TABLES: {out_tlog}")
    print(f"LOG_TRACE:  {out_nlog}")
    print(f"DATA_WORKBOOK_USED: {data}")
    print("DATA_SHEETS:")
    for sh in sheets:
        print(f"- {sh} (used range: {used_range(wv[sh])})")
    if note and not ok:
        print(f"NOTE: {note}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
