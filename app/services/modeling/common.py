from typing import Any


def pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_float(value: Any, default: float) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except Exception:
        return default
