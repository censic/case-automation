import os
from pathlib import Path

from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
DB_PATH = DATA_DIR / "case_automation.db"
INPUT_ROOT = ROOT_DIR / "inputs" / "cases"
OUTPUT_ROOT = ROOT_DIR / "outputs"
DEFAULT_TEMPLATE_DIR = ROOT_DIR / "templates" / "word"
ENV_PATH = ROOT_DIR / ".env"


def _normalize_env_value(value: str | None) -> str:
    if not value:
        return ""
    cleaned = value.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
        cleaned = cleaned[1:-1].strip()
    return cleaned


def _read_windows_env_registry(name: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
    except Exception:
        return ""

    locations = [
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    ]
    for hive, subkey in locations:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, name)
                if isinstance(value, str):
                    normalized = _normalize_env_value(value)
                    if normalized:
                        return normalized
        except OSError:
            continue
    return ""


def _read_dotenv(name: str) -> str:
    try:
        values = dotenv_values(ENV_PATH)
    except Exception:
        return ""
    raw = values.get(name)
    if raw is None:
        return ""
    return _normalize_env_value(str(raw))


def get_openai_api_key() -> str:
    direct = _normalize_env_value(os.getenv("OPENAI_API_KEY", ""))
    if direct:
        return direct
    dotenv_key = _read_dotenv("OPENAI_API_KEY")
    if dotenv_key:
        return dotenv_key
    return _read_windows_env_registry("OPENAI_API_KEY")


def get_openai_key_source() -> str:
    direct = _normalize_env_value(os.getenv("OPENAI_API_KEY", ""))
    if direct:
        return "process_env"
    if _read_dotenv("OPENAI_API_KEY"):
        return ".env"
    if _read_windows_env_registry("OPENAI_API_KEY"):
        return "windows_registry"
    return "missing"


def get_openai_model() -> str:
    dotenv_model = _read_dotenv("OPENAI_MODEL")
    if dotenv_model:
        return dotenv_model
    direct = _normalize_env_value(os.getenv("OPENAI_MODEL", ""))
    if direct:
        return direct
    return "gpt-5.1-mini"


def get_openai_model_fallbacks() -> list[str]:
    raw = _read_dotenv("OPENAI_MODEL_FALLBACKS")
    if not raw:
        raw = _normalize_env_value(os.getenv("OPENAI_MODEL_FALLBACKS", ""))
    primary = get_openai_model()
    if not raw:
        return ["gpt-4.1-mini"] if primary != "gpt-4.1-mini" else []
    items = [_normalize_env_value(part) for part in raw.split(",")]
    deduped: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not item or item == primary or item in seen:
            continue
        seen.add(item)
        deduped.append(item)
    return deduped


def get_openai_max_model_retries() -> int:
    raw = _read_dotenv("OPENAI_MAX_MODEL_RETRIES")
    if not raw:
        raw = _normalize_env_value(os.getenv("OPENAI_MAX_MODEL_RETRIES", ""))
    if not raw:
        return 2
    try:
        value = int(raw)
    except ValueError:
        return 2
    return max(0, value)


def get_openai_runtime_status() -> dict[str, str | bool | int | list[str]]:
    primary = get_openai_model()
    fallbacks = get_openai_model_fallbacks()
    key = get_openai_api_key()
    return {
        "has_openai_key": bool(key),
        "openai_key_length": len(key),
        "openai_key_source": get_openai_key_source(),
        "openai_model": primary,
        "openai_model_primary": primary,
        "openai_model_fallbacks": fallbacks,
        "openai_max_model_retries": get_openai_max_model_retries(),
    }


MAX_UPLOAD_MB = 50
ALLOWED_PDF_EXT = {".pdf"}
ALLOWED_EXCEL_EXT = {".xlsx", ".xls", ".xlsm"}
