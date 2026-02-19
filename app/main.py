import json
import os
import sys
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.requests import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.config import OUTPUT_ROOT, get_openai_api_key, get_openai_runtime_status
from app.db import init_db
from app.schemas import (
    ArtifactManifest,
    CaseUploadResponse,
    ExportResponse,
    ReviewApprovalRequest,
    ReviewPayload,
)
from app.services.case_store import dump_json, get_case, load_json, update_case
from app.services.case_strategy import detect_case_archetype, resolve_case_templates
from app.services.analysis_planner import build_analysis_plan
from app.services.context_index import build_context_index, build_context_summary
from app.services.extract_excel import scan_excel_workbook
from app.services.extract_pdf import extract_pdf_text
from app.services.ingest import create_case
from app.services.method_selection import build_review_payload
from app.services.modeling import build_models, get_supported_methods
from app.services.reconciliation import run_reconciliation_checks
from app.services.reference_profile import build_style_profile
from app.services.report_writer import write_case_report
from app.services.workbook_writer import write_case_workbook
from app.services.writer_evidence import build_evidence_pack
from app.services.writer_llm import WriterLLMError, draft_report_sections

app = FastAPI(title="Case Automation MVP", version="0.2.0")
templates = Jinja2Templates(directory="app/templates")


@app.on_event("startup")
def startup() -> None:
    init_db()
    runtime = get_openai_runtime_status()
    print(
        "[startup] openai_ready="
        f"{runtime['has_openai_key']} source={runtime['openai_key_source']} model={runtime['openai_model']}"
    )


def _case_output_dirs(case_id: str) -> dict[str, Path]:
    short_key = hashlib.sha1(case_id.encode("utf-8")).hexdigest()[:12]
    root = OUTPUT_ROOT / f"c_{short_key}"
    dirs = {
        "root": root,
        "word": root / "word",
        "excel": root / "excel",
        "logs": root / "logs",
        "json": root / "json",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def _write_markdown_logs(case_id: str, review_data: dict[str, Any], model_output: dict[str, Any], recon: dict[str, Any], logs_dir: Path) -> list[str]:
    sources = logs_dir / "sources_used.md"
    model_choice = logs_dir / "model_choice.md"
    number_trace = logs_dir / "number_trace.md"

    sources.write_text(
        "\n".join(
            [
                f"# Sources Used - {case_id}",
                "",
                "## Assumptions",
            ]
            + [f"- {k}: {v}" for k, v in review_data.get("approved_assumptions", {}).items()]
        )
        + "\n",
        encoding="utf-8",
    )

    model_choice.write_text(
        "\n".join(
            [
                f"# Model Choice - {case_id}",
                "",
                "## Selected Methods",
            ]
            + [f"- {name}" for name in review_data.get("selected_methods", [])]
            + ["", "## Notes", review_data.get("notes", "")]
        )
        + "\n",
        encoding="utf-8",
    )

    trace_lines = [f"# Number Trace - {case_id}", "", "## Outputs"]
    for method, payload in model_output.get("methods", {}).items():
        outputs = payload.get("key_outputs", {})
        trace_lines.append(f"- {method}: {json.dumps(outputs)}")
    trace_lines.append("")
    trace_lines.append("## Reconciliation")
    for chk in recon.get("checks", []):
        trace_lines.append(f"- {chk['name']}: {'PASS' if chk['passed'] else 'FAIL'} ({chk['detail']})")
    number_trace.write_text("\n".join(trace_lines) + "\n", encoding="utf-8")

    return [str(sources), str(model_choice), str(number_trace)]


def _write_writer_evidence_map(case_id: str, logs_dir: Path, evidence_pack: dict[str, Any], methods_for_report: list[str], writer_meta: dict[str, Any]) -> str:
    out = logs_dir / "writer_evidence_map.md"
    lines = [
        f"# Writer Evidence Map - {case_id}",
        "",
        f"- Writer engine: {writer_meta.get('engine', 'unknown')}",
        f"- Methods in report: {', '.join(methods_for_report) if methods_for_report else 'none'}",
        "",
        "## Method Relevance",
    ]
    for m in evidence_pack.get("method_relevance", []):
        lines.append(f"- {m.get('name')}: include={m.get('include_in_report')} | {m.get('relevance_reason')}")
        refs = m.get("evidence_refs", [])
        if refs:
            lines.append(f"  refs: {', '.join(refs)}")

    lines += ["", "## Section Evidence Counts"]
    lines.append(f"- Statement facts: {len(evidence_pack.get('problem_statement_facts', []))}")
    lines.append(f"- Facts/assumptions facts: {len(evidence_pack.get('facts_assumptions_facts', []))}")
    lines.append(f"- Analysis facts: {len(evidence_pack.get('analysis_facts', []))}")
    lines.append(f"- Recommendation facts: {len(evidence_pack.get('recommendation_facts', []))}")
    lines.append(f"- Appendix exhibits: {len(evidence_pack.get('appendix_exhibits', []))}")
    lines += ["", "## Writer Notes"]
    for note in writer_meta.get("notes", []):
        lines.append(f"- {note}")

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(out)


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/debug/env")
def debug_env():
    runtime = get_openai_runtime_status()
    return {
        **runtime,
        "writer_runtime_ready": bool(runtime["has_openai_key"]),
        "python_executable": sys.executable,
        "pid": os.getpid(),
        "cwd": str(Path.cwd()),
    }


def _writer_readiness_summary(record: Any, analysis_payload: dict[str, Any] | None = None) -> dict[str, Any]:
    runtime = get_openai_runtime_status()
    analysis_payload = analysis_payload or load_json(record.analysis_json_path)
    has_analysis = bool(analysis_payload)
    has_style = bool(load_json(record.style_profile_json_path))
    review_payload = load_json(record.review_json_path)
    selected_methods = review_payload.get("selected_methods") or []
    model_output = {}
    if selected_methods:
        model_output = build_models(
            excel_path=record.excel_path,
            assumptions=review_payload.get("approved_assumptions", review_payload.get("assumptions", {})),
            selected_methods=selected_methods,
        )
    evidence_pack = build_evidence_pack(analysis_payload, review_payload, model_output) if has_analysis else {}
    coverage = evidence_pack.get("coverage", {"passed": False, "blocking_sections": ["analysis"]})

    blocking_issues: list[str] = []
    if not runtime["has_openai_key"]:
        blocking_issues.append("OPENAI_API_KEY missing.")
    if not has_analysis:
        blocking_issues.append("Case not analyzed yet.")
    if not has_style:
        blocking_issues.append("Style profile missing.")
    if not coverage.get("passed"):
        blocking_issues.append(
            f"Evidence coverage failed: {', '.join(coverage.get('blocking_sections', []))}"
        )
    return {
        "has_openai_key": bool(runtime["has_openai_key"]),
        "openai_key_source": runtime["openai_key_source"],
        "openai_model": runtime["openai_model"],
        "analysis_present": has_analysis,
        "style_profile_present": has_style,
        "evidence_minimum_passed": bool(coverage.get("passed")),
        "coverage_counts": coverage.get("counts", {}),
        "coverage_minimum_required": coverage.get("minimum_required", {}),
        "case_archetype": ((analysis_payload or {}).get("case_strategy") or {}).get("case_archetype"),
        "template_resolution": ((analysis_payload or {}).get("template_resolution") or {}),
        "reference_mode": ((analysis_payload or {}).get("reference_mode") or {}),
        "context_index_summary": ((analysis_payload or {}).get("context_index_summary") or {}),
        "selected_report_methods": [m for m in selected_methods if isinstance(m, str)],
        "quality_gate_ready": len(blocking_issues) == 0,
        "blocking_issues": blocking_issues,
    }


@app.post("/cases", response_model=CaseUploadResponse)
def create_case_endpoint(
    case_pdf: UploadFile = File(...),
    case_excel: UploadFile = File(...),
    word_template: UploadFile | None = File(default=None),
    reference_docx: UploadFile | None = File(default=None),
    reference_pdf: UploadFile | None = File(default=None),
    reference_xlsx: UploadFile | None = File(default=None),
):
    try:
        record = create_case(
            case_pdf=case_pdf,
            case_excel=case_excel,
            word_template=word_template,
            reference_docx=reference_docx,
            reference_pdf=reference_pdf,
            reference_xlsx=reference_xlsx,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"message": f"Case creation failed: {exc}", "code": "create_case_failed"},
        ) from exc
    return CaseUploadResponse(case_id=record.case_id, status=record.status)


@app.post("/cases/{case_id}/analyze", response_model=ReviewPayload)
def analyze_case(case_id: str):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")

    pdf_extract = extract_pdf_text(record.pdf_path)
    excel_scan = scan_excel_workbook(record.excel_path)

    dirs = _case_output_dirs(case_id)

    style_profile = build_style_profile(
        record.reference_docx_path,
        record.reference_pdf_path,
        record.reference_xlsx_path,
    )
    context_index = build_context_index(
        pdf_extract,
        excel_scan,
        reference_docx_path=record.reference_docx_path,
        reference_pdf_path=record.reference_pdf_path,
        reference_xlsx_path=record.reference_xlsx_path,
    )
    context_summary = build_context_summary(context_index)
    case_strategy = detect_case_archetype(case_id, pdf_extract, excel_scan)
    template_resolution = resolve_case_templates(case_id, case_strategy, record.template_path)
    reference_mode = {
        "enabled": bool(record.reference_docx_path or record.reference_pdf_path or record.reference_xlsx_path),
        "reason": "reference_files_present" if (record.reference_docx_path or record.reference_pdf_path or record.reference_xlsx_path) else "no_references",
        "sources_used": [name for name, path in {
            "reference_docx": record.reference_docx_path,
            "reference_pdf": record.reference_pdf_path,
            "reference_xlsx": record.reference_xlsx_path,
        }.items() if path],
    }
    analysis_plan, planner_flags = build_analysis_plan(
        case_id=case_id,
        pdf_extract=pdf_extract,
        excel_scan=excel_scan,
        style_profile_summary=style_profile.get("summary", {}),
        context_index=context_index,
    )
    style_profile_json = dirs["json"] / "style_profile.json"
    dump_json(style_profile_json, style_profile)

    review_payload = build_review_payload(
        case_id,
        pdf_extract,
        excel_scan,
        style_profile_summary=style_profile.get("summary", {}),
        case_strategy=case_strategy,
        context_index=context_index,
    )

    analysis_json = dirs["json"] / "analysis.json"
    context_index_json = dirs["json"] / "context_index.json"
    review_json = dirs["json"] / "review.json"
    dump_json(context_index_json, context_index)

    dump_json(
        analysis_json,
        {
            "pdf_extract": pdf_extract,
            "excel_scan": excel_scan,
            "style_profile": style_profile,
            "analysis_plan": analysis_plan,
            "case_strategy": case_strategy,
            "template_resolution": template_resolution,
            "reference_mode": reference_mode,
            "context_index_summary": context_summary,
            "context_index_path": str(context_index_json),
            "planner_flags": planner_flags,
        },
    )
    dump_json(review_json, review_payload.model_dump())

    update_case(
        case_id,
        status="analyzed",
        analysis_json_path=str(analysis_json),
        review_json_path=str(review_json),
        style_profile_json_path=str(style_profile_json),
    )

    return review_payload


@app.get("/cases/{case_id}/debug/writer-readiness")
def writer_readiness(case_id: str):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")
    return _writer_readiness_summary(record)


@app.get("/cases/{case_id}/review", response_model=ReviewPayload)
def get_review(case_id: str):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")
    payload = load_json(record.review_json_path)
    if not payload:
        raise HTTPException(status_code=400, detail="Case has not been analyzed yet")
    return ReviewPayload(**payload)


@app.post("/cases/{case_id}/review/approve")
def approve_review(case_id: str, request_body: ReviewApprovalRequest):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")

    review_payload = load_json(record.review_json_path)
    if not review_payload:
        raise HTTPException(status_code=400, detail="Analyze case before approval")

    approved_assumptions = dict(review_payload.get("assumptions", {}))
    approved_assumptions.update(request_body.assumptions_override)

    selected = [str(m).strip() for m in request_body.selected_methods if str(m).strip()]
    supported = set(get_supported_methods())
    selected_supported = [m for m in selected if m in supported]

    review_payload["approved_assumptions"] = approved_assumptions
    review_payload["selected_methods"] = selected_supported
    review_payload["notes"] = request_body.notes
    review_payload["status"] = "approved"

    dump_json(Path(record.review_json_path), review_payload)
    update_case(case_id, status="approved", notes=request_body.notes)

    return {"status": "approved"}


@app.post("/cases/{case_id}/export", response_model=ExportResponse)
def export_case(case_id: str):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")

    review_payload = load_json(record.review_json_path)
    if not review_payload or review_payload.get("status") != "approved":
        raise HTTPException(status_code=400, detail="Mandatory review gate not approved")

    selected_methods = review_payload.get("selected_methods") or []
    supported = set(get_supported_methods())
    selected_methods = [m for m in selected_methods if m in supported]
    if not selected_methods:
        raise HTTPException(status_code=400, detail="No selected methods. Approve at least one method.")

    if not get_openai_api_key():
        raise HTTPException(
            status_code=400,
            detail={
                "stage": "report_generation_precheck",
                "code": "missing_openai_key",
                "message": "OPENAI_API_KEY required for final report generation.",
            },
        )

    model_output = build_models(
        excel_path=record.excel_path,
        assumptions=review_payload.get("approved_assumptions", {}),
        selected_methods=selected_methods,
    )
    recon = run_reconciliation_checks(model_output)
    if not recon.get("passed"):
        raise HTTPException(status_code=400, detail={"message": "Reconciliation failed", "checks": recon.get("checks", [])})

    dirs = _case_output_dirs(case_id)
    word_path = dirs["word"] / "final_report.docx"
    excel_path = dirs["excel"] / "model.xlsx"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    style_profile = load_json(record.style_profile_json_path)
    analysis_payload = load_json(record.analysis_json_path)
    context_index = load_json((analysis_payload or {}).get("context_index_path", ""))
    template_resolution = (analysis_payload or {}).get("template_resolution", {})
    case_strategy = (analysis_payload or {}).get("case_strategy", {})
    readiness = _writer_readiness_summary(record, analysis_payload=analysis_payload)
    if not readiness.get("quality_gate_ready"):
        raise HTTPException(
            status_code=400,
            detail={
                "stage": "writer_quality_gate",
                "code": "insufficient_evidence_coverage",
                "message": "Writer readiness checks failed before export.",
                "blocking_issues": readiness.get("blocking_issues", []),
            },
        )

    method_meta = {m.get("name"): m for m in review_payload.get("suggested_methods", []) if isinstance(m, dict)}
    methods_for_report = [m for m in selected_methods if method_meta.get(m, {}).get("include_in_report", True)]
    if not methods_for_report:
        methods_for_report = selected_methods[:1]

    evidence_pack = build_evidence_pack(analysis_payload, review_payload, model_output)
    try:
        writer_result = draft_report_sections(
            case_id=case_id,
            evidence_pack=evidence_pack,
            style_profile=style_profile,
            methods_for_report=methods_for_report,
            context_index=context_index,
        )
    except WriterLLMError as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "stage": "report_generation",
                "code": exc.code,
                "message": exc.message,
            },
        ) from exc
    drafted_sections = writer_result.sections
    writer_meta = writer_result.meta
    writer_quality_report = writer_result.quality_report

    try:
        write_case_workbook(
            excel_path,
            model_output,
            review_payload,
            record.excel_path,
            template_workbook_path=template_resolution.get("excel_template_path"),
            case_strategy=case_strategy,
            reference_workbook_path=record.reference_xlsx_path,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"stage": "workbook_build", "error": str(exc)}) from exc

    try:
        write_case_report(
            template_resolution.get("word_template_path") or record.template_path or "",
            word_path,
            case_id,
            review_payload,
            model_output,
            style_profile=style_profile,
            case_strategy=case_strategy,
            drafted_sections=drafted_sections,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"stage": "report_build", "error": str(exc)}) from exc

    recon_path = dirs["json"] / "reconciliation_report.json"
    model_output_path = dirs["json"] / "model_output.json"
    dump_json(recon_path, recon)
    dump_json(model_output_path, model_output)
    writer_sections_path = dirs["json"] / "writer_sections.json"
    writer_evidence_path = dirs["json"] / "writer_evidence.json"
    writer_quality_path = dirs["json"] / "writer_quality_report.json"
    context_usage_path = dirs["json"] / "context_usage_report.json"
    dump_json(writer_sections_path, {"sections": drafted_sections, "methods_for_report": methods_for_report, "writer_meta": writer_meta})
    dump_json(writer_evidence_path, evidence_pack)
    dump_json(writer_quality_path, writer_quality_report)
    dump_json(
        context_usage_path,
        {
            "context_index_summary": (analysis_payload or {}).get("context_index_summary", {}),
            "reference_mode": (analysis_payload or {}).get("reference_mode", {}),
            "writer_context_retrieval": writer_quality_report.get("context_retrieval", {}),
            "methods_for_report": methods_for_report,
        },
    )

    logs = _write_markdown_logs(case_id, review_payload, model_output, recon, dirs["logs"])
    writer_map_log = _write_writer_evidence_map(case_id, dirs["logs"], evidence_pack, methods_for_report, writer_meta)

    manifest = ArtifactManifest(
        case_id=case_id,
        word_path=str(word_path),
        excel_path=str(excel_path),
        logs=logs + [writer_map_log],
        json_outputs=[
            str(recon_path),
            str(model_output_path),
            str(dirs["json"] / "style_profile.json"),
            str(writer_sections_path),
            str(writer_evidence_path),
            str(writer_quality_path),
            str(context_usage_path),
        ],
    )

    artifacts_path = dirs["json"] / f"artifacts_{timestamp}.json"
    dump_json(artifacts_path, manifest.model_dump())
    update_case(case_id, status="exported", artifacts_json_path=str(artifacts_path))

    return ExportResponse(
        case_id=case_id,
        status="exported",
        artifacts=manifest,
        reconciliation=recon,
    )


@app.get("/cases/{case_id}/artifacts")
def get_artifacts(case_id: str):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")
    payload = load_json(record.artifacts_json_path)
    if not payload:
        raise HTTPException(status_code=400, detail="No artifacts yet. Export first.")
    return payload


@app.get("/cases/{case_id}/ui", response_class=HTMLResponse)
def case_ui(request: Request, case_id: str):
    record = get_case(case_id)
    if not record:
        raise HTTPException(status_code=404, detail="Case not found")
    review_payload = load_json(record.review_json_path)
    artifacts = load_json(record.artifacts_json_path)
    return templates.TemplateResponse(
        "case.html",
        {
            "request": request,
            "case_id": case_id,
            "status": record.status,
            "review": review_payload,
            "artifacts": artifacts,
        },
    )

