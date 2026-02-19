import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.config import DB_PATH


EXTRA_COLUMNS = {
    "reference_docx_path": "TEXT",
    "reference_pdf_path": "TEXT",
    "reference_xlsx_path": "TEXT",
    "style_profile_json_path": "TEXT",
}


def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r[1] for r in rows}


def init_db() -> None:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                pdf_path TEXT NOT NULL,
                excel_path TEXT NOT NULL,
                template_path TEXT,
                analysis_json_path TEXT,
                review_json_path TEXT,
                artifacts_json_path TEXT,
                notes TEXT
            )
            """
        )
        cols = _existing_columns(conn, "cases")
        for col, col_type in EXTRA_COLUMNS.items():
            if col not in cols:
                conn.execute(f"ALTER TABLE cases ADD COLUMN {col} {col_type}")
        conn.commit()


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
