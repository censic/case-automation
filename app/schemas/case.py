from typing import Any

from pydantic import BaseModel, Field


class CaseUploadResponse(BaseModel):
    case_id: str
    status: str


class MethodSelection(BaseModel):
    name: str
    eligible: bool = True
    rationale: str
    required_inputs: list[str] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    include_in_report: bool = True
    relevance_reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class ReviewPayload(BaseModel):
    case_id: str
    status: str
    extracted_summary: dict[str, Any]
    assumptions: dict[str, Any]
    suggested_methods: list[MethodSelection]
    quality_flags: list[str] = Field(default_factory=list)
    style_profile_summary: dict[str, Any] = Field(default_factory=dict)
    writer_readiness: dict[str, Any] = Field(default_factory=dict)


class ReviewApprovalRequest(BaseModel):
    selected_methods: list[str]
    assumptions_override: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class ReconciliationResult(BaseModel):
    passed: bool
    checks: list[dict[str, Any]]


class ArtifactManifest(BaseModel):
    case_id: str
    word_path: str
    excel_path: str
    logs: list[str]
    json_outputs: list[str]


class ExportResponse(BaseModel):
    case_id: str
    status: str
    artifacts: ArtifactManifest
    reconciliation: ReconciliationResult


class CaseRecord(BaseModel):
    case_id: str
    status: str
    pdf_path: str
    excel_path: str
    template_path: str | None = None
    reference_docx_path: str | None = None
    reference_pdf_path: str | None = None
    reference_xlsx_path: str | None = None
    analysis_json_path: str | None = None
    review_json_path: str | None = None
    style_profile_json_path: str | None = None
    artifacts_json_path: str | None = None
    notes: str = ""
