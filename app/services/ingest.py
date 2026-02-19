import re
import shutil
import hashlib
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.config import ALLOWED_EXCEL_EXT, ALLOWED_PDF_EXT, DEFAULT_TEMPLATE_DIR, INPUT_ROOT, MAX_UPLOAD_MB, OUTPUT_ROOT
from app.schemas import CaseRecord
from app.services.case_store import insert_case


DOCX_EXT = {".docx"}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "", re.sub(r"\s+", "_", text.lower())).strip("_")


def _short_case_id(ts: str, base_name: str) -> str:
    # Keep IDs compact to avoid Windows MAX_PATH issues in nested artifact paths.
    compact_ts = ts.replace("_", "")[:17]  # yyyymmddHHMMSS + first 3 microsecond digits
    stem = (base_name or "case")[:24]
    digest = hashlib.sha1(base_name.encode("utf-8")).hexdigest()[:6]
    return f"{compact_ts}_{stem}_{digest}"


def _is_effective_upload(upload: UploadFile | None) -> bool:
    if not upload:
        return False
    return bool((upload.filename or "").strip())


def _validate_file(upload: UploadFile, allowed_ext: set[str], field_name: str) -> None:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in allowed_ext:
        raise HTTPException(
            status_code=400,
            detail={
                "message": f"Unsupported file type: {upload.filename}",
                "field": field_name,
                "code": "unsupported_type",
            },
        )


def _save_upload(upload: UploadFile, destination: Path, field_name: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as out:
        size = 0
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_UPLOAD_MB * 1024 * 1024:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "message": f"File exceeds {MAX_UPLOAD_MB}MB: {upload.filename}",
                        "field": field_name,
                        "code": "too_large",
                    },
                )
            out.write(chunk)


def _default_template() -> Path | None:
    templates = sorted(DEFAULT_TEMPLATE_DIR.glob("*.docx"))
    return templates[0] if templates else None


def _save_optional(upload: UploadFile | None, destination: Path, allowed_ext: set[str], field_name: str) -> Path | None:
    if not _is_effective_upload(upload):
        return None
    assert upload is not None
    _validate_file(upload, allowed_ext, field_name)
    _save_upload(upload, destination, field_name)
    return destination


def _cleanup_case_paths(case_dir: Path, out_dir: Path) -> None:
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)


def create_case(
    case_pdf: UploadFile,
    case_excel: UploadFile,
    word_template: UploadFile | None,
    reference_docx: UploadFile | None,
    reference_pdf: UploadFile | None,
    reference_xlsx: UploadFile | None,
) -> CaseRecord:
    _validate_file(case_pdf, ALLOWED_PDF_EXT, "case_pdf")
    _validate_file(case_excel, ALLOWED_EXCEL_EXT, "case_excel")
    if _is_effective_upload(word_template):
        assert word_template is not None
        _validate_file(word_template, DOCX_EXT, "word_template")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    base_name = _slug(Path(case_pdf.filename or "case").stem) or "case"
    case_id = _short_case_id(ts, base_name)

    case_dir = INPUT_ROOT / case_id
    raw_dir = case_dir / "raw"
    output_dir = OUTPUT_ROOT / case_id

    pdf_path = raw_dir / f"case{Path(case_pdf.filename or 'case.pdf').suffix.lower()}"
    excel_path = raw_dir / f"data{Path(case_excel.filename or 'data.xlsx').suffix.lower()}"

    try:
        output_dir.mkdir(parents=True, exist_ok=True)

        _save_upload(case_pdf, pdf_path, "case_pdf")
        _save_upload(case_excel, excel_path, "case_excel")

        template_path: Path | None
        if _is_effective_upload(word_template):
            assert word_template is not None
            template_path = raw_dir / "template.docx"
            _save_upload(word_template, template_path, "word_template")
        else:
            template_path = _default_template()

        if not template_path:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "No Word template found. Upload one or add to templates/word.",
                    "field": "word_template",
                    "code": "missing_template",
                },
            )

        ref_docx_path = _save_optional(reference_docx, raw_dir / "reference_style.docx", DOCX_EXT, "reference_docx")
        ref_pdf_path = _save_optional(reference_pdf, raw_dir / "reference_style.pdf", ALLOWED_PDF_EXT, "reference_pdf")

        ref_xlsx_path = None
        if _is_effective_upload(reference_xlsx):
            assert reference_xlsx is not None
            ext = Path(reference_xlsx.filename or "ref.xlsx").suffix.lower()
            ref_xlsx_path = _save_optional(reference_xlsx, raw_dir / f"reference_model{ext}", ALLOWED_EXCEL_EXT, "reference_xlsx")

        record = CaseRecord(
            case_id=case_id,
            status="uploaded",
            pdf_path=str(pdf_path),
            excel_path=str(excel_path),
            template_path=str(template_path),
            reference_docx_path=str(ref_docx_path) if ref_docx_path else None,
            reference_pdf_path=str(ref_pdf_path) if ref_pdf_path else None,
            reference_xlsx_path=str(ref_xlsx_path) if ref_xlsx_path else None,
        )
        insert_case(record)
        return record

    except Exception:
        _cleanup_case_paths(case_dir, output_dir)
        raise

