import json
from datetime import datetime, timezone
from pathlib import Path

from app.db import get_conn
from app.schemas import CaseRecord


def insert_case(record: CaseRecord) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO cases (
                case_id, created_at, status, pdf_path, excel_path, template_path,
                reference_docx_path, reference_pdf_path, reference_xlsx_path,
                analysis_json_path, review_json_path, style_profile_json_path,
                artifacts_json_path, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.case_id,
                datetime.now(timezone.utc).isoformat(),
                record.status,
                record.pdf_path,
                record.excel_path,
                record.template_path,
                record.reference_docx_path,
                record.reference_pdf_path,
                record.reference_xlsx_path,
                record.analysis_json_path,
                record.review_json_path,
                record.style_profile_json_path,
                record.artifacts_json_path,
                record.notes,
            ),
        )
        conn.commit()


def update_case(case_id: str, **updates) -> None:
    if not updates:
        return
    cols = ", ".join(f"{k}=?" for k in updates.keys())
    vals = list(updates.values())
    vals.append(case_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE cases SET {cols} WHERE case_id=?", vals)
        conn.commit()


def get_case(case_id: str) -> CaseRecord | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    if not row:
        return None
    return CaseRecord(
        case_id=row["case_id"],
        status=row["status"],
        pdf_path=row["pdf_path"],
        excel_path=row["excel_path"],
        template_path=row["template_path"],
        reference_docx_path=row["reference_docx_path"],
        reference_pdf_path=row["reference_pdf_path"],
        reference_xlsx_path=row["reference_xlsx_path"],
        analysis_json_path=row["analysis_json_path"],
        review_json_path=row["review_json_path"],
        style_profile_json_path=row["style_profile_json_path"],
        artifacts_json_path=row["artifacts_json_path"],
        notes=row["notes"] or "",
    )


def load_json(path: str | None) -> dict:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def dump_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
