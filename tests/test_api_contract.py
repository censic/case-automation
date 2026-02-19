from io import BytesIO

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_create_case_contract():
    files = {
        "case_pdf": ("case.pdf", BytesIO(b"%PDF-1.4 fake"), "application/pdf"),
        "case_excel": ("model.xlsx", BytesIO(b"PK\x03\x04 fake"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }
    response = client.post("/cases", files=files)
    assert response.status_code == 200
    body = response.json()
    assert "case_id" in body
    assert body["status"] == "uploaded"


def test_create_case_ignores_empty_optional_upload():
    files = {
        "case_pdf": ("case.pdf", BytesIO(b"%PDF-1.4 fake"), "application/pdf"),
        "case_excel": ("model.xlsx", BytesIO(b"PK\x03\x04 fake"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "reference_xlsx": ("", BytesIO(b""), "application/octet-stream"),
    }
    response = client.post("/cases", files=files)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "uploaded"


def test_create_case_invalid_optional_extension_returns_structured_error():
    files = {
        "case_pdf": ("case.pdf", BytesIO(b"%PDF-1.4 fake"), "application/pdf"),
        "case_excel": ("model.xlsx", BytesIO(b"PK\x03\x04 fake"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "reference_docx": ("bad.txt", BytesIO(b"hello"), "text/plain"),
    }
    response = client.post("/cases", files=files)
    assert response.status_code == 400
    body = response.json()
    assert body["detail"]["code"] == "unsupported_type"
    assert body["detail"]["field"] == "reference_docx"


def test_debug_env_contract():
    response = client.get("/debug/env")
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["has_openai_key"], bool)
    assert isinstance(body["openai_key_length"], int)
    assert body["openai_key_source"] in {"process_env", ".env", "windows_registry", "missing"}
    assert isinstance(body["openai_model"], str)
    assert isinstance(body["openai_model_primary"], str)
    assert isinstance(body["openai_model_fallbacks"], list)
    assert isinstance(body["openai_max_model_retries"], int)
    assert isinstance(body["writer_runtime_ready"], bool)
    assert isinstance(body["python_executable"], str)
    assert isinstance(body["pid"], int)
    assert isinstance(body["cwd"], str)


def test_writer_readiness_debug_contract():
    files = {
        "case_pdf": ("case.pdf", BytesIO(b"%PDF-1.4 fake"), "application/pdf"),
        "case_excel": ("model.xlsx", BytesIO(b"PK\x03\x04 fake"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }
    create = client.post("/cases", files=files)
    assert create.status_code == 200
    case_id = create.json()["case_id"]

    response = client.get(f"/cases/{case_id}/debug/writer-readiness")
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["has_openai_key"], bool)
    assert isinstance(body["openai_key_source"], str)
    assert isinstance(body["openai_model"], str)
    assert isinstance(body["analysis_present"], bool)
    assert isinstance(body["style_profile_present"], bool)
    assert isinstance(body["evidence_minimum_passed"], bool)
    assert isinstance(body["quality_gate_ready"], bool)
    assert isinstance(body["blocking_issues"], list)
