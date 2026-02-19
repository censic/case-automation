from pathlib import Path

from app import config


def test_openai_key_source_env_and_dotenv_precedence(monkeypatch, tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=dotenv_key\nOPENAI_MODEL=gpt-4.1-mini\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env_file)

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert config.get_openai_api_key() == "dotenv_key"
    assert config.get_openai_key_source() == ".env"

    monkeypatch.setenv("OPENAI_API_KEY", "process_key")
    assert config.get_openai_api_key() == "process_key"
    assert config.get_openai_key_source() == "process_env"


def test_openai_model_from_dotenv(monkeypatch, tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_MODEL=gpt-4.1\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env_file)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    assert config.get_openai_model() == "gpt-4.1"


def test_openai_model_fallbacks_from_dotenv(monkeypatch, tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_MODEL=gpt-5.1-mini\nOPENAI_MODEL_FALLBACKS=gpt-5.1-mini, gpt-4.1-mini, gpt-4.1-mini, gpt-4o-mini\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env_file)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL_FALLBACKS", raising=False)
    assert config.get_openai_model_fallbacks() == ["gpt-4.1-mini", "gpt-4o-mini"]


def test_openai_model_default_primary_and_fallback(monkeypatch, tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env_file)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL_FALLBACKS", raising=False)
    assert config.get_openai_model() == "gpt-5.1-mini"
    assert config.get_openai_model_fallbacks() == ["gpt-4.1-mini"]


def test_openai_max_model_retries_default_and_invalid(monkeypatch, tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_MAX_MODEL_RETRIES=bad\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env_file)
    monkeypatch.delenv("OPENAI_MAX_MODEL_RETRIES", raising=False)
    assert config.get_openai_max_model_retries() == 2
