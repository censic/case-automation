# FINAN 675 Case Automation MVP

Local web app for single-user Harvard case workflow:
1. Upload one case PDF + one case spreadsheet (plus optional reference files).
2. Analyze assumptions, method relevance, and writer readiness.
3. Approve review gate (required).
4. Export final Word report and Excel model.

## MVP Scope
- Interface: local-hosted web app (`FastAPI`) on Windows.
- Methods: `DCF`, `Trading Comps`, `Transaction Comps`, `LBO`.
- Data policy: uploaded files only (no external market-data APIs).
- Report formatting: strict DOCX template usage (section replacement only).
- PDF support: text-based PDFs only (no OCR in phase 1).

## Important Writer Requirement
Final report generation now requires OpenAI because narrative writing is case-grounded and evidence-tagged.

Set before running export:
```powershell
$env:OPENAI_API_KEY="<your_key>"
$env:OPENAI_MODEL="gpt-5-thinking"
$env:OPENAI_MODEL_FALLBACKS="gpt-5-mini, gpt-4.1-mini"
$env:OPENAI_MAX_MODEL_RETRIES="2"
```

Or create `.env` in project root:
```text
OPENAI_API_KEY=<your_key>
OPENAI_MODEL=gpt-5-thinking
OPENAI_MODEL_FALLBACKS=gpt-5-mini, gpt-4.1-mini
OPENAI_MAX_MODEL_RETRIES=2
```

If missing, `POST /cases/{case_id}/export` returns:
- `stage: report_generation_precheck`
- `code: missing_openai_key`

## Project Layout
- `app/main.py`: API routes and workflow state machine.
- `app/services/`: ingestion, extraction, method selection, modeling, writing, workbook export.
- `app/templates/`: local UI pages (`/` and `/cases/{case_id}/ui`).
- `scripts/run_server.py`: local launcher.
- `tests/`: unit/integration contract tests.

## Setup
```powershell
pip install -r requirements.txt
```

## Run
```powershell
python scripts/run_server.py
```
Then open `http://127.0.0.1:8000`.

## API Endpoints
- `POST /cases`
- `POST /cases/{case_id}/analyze`
- `GET /cases/{case_id}/review`
- `POST /cases/{case_id}/review/approve`
- `POST /cases/{case_id}/export`
- `GET /cases/{case_id}/artifacts`
- `GET /debug/env`
- `GET /cases/{case_id}/debug/writer-readiness`

## Outputs
Per case id, artifacts are saved under `outputs/<case_id>/`:
- `word/<case_id>_final_report.docx`
- `excel/<case_id>_model.xlsx`
- `logs/sources_used.md`
- `logs/model_choice.md`
- `logs/number_trace.md`
- `logs/writer_evidence_map.md`
- `json/analysis.json`
- `json/review.json`
- `json/model_output.json`
- `json/reconciliation_report.json`
- `json/style_profile.json`
- `json/writer_evidence.json`
- `json/writer_sections.json`

## Notes
- Existing `scripts/run_case.py` is kept as legacy prototype.
- `.xls` parsing requires `xlrd`.
- Export fails if reconciliation checks fail.

## Showcase
- End-to-end case workflow: upload → analyze → approve → export.
- Deterministic modeling with method selection (`DCF`, `Trading Comps`, `Transaction Comps`, `LBO`).
- Evidence-tagged narrative writing with strict DOCX template replacement.
- Full artifact trail (JSON + logs) for transparency and grading.
