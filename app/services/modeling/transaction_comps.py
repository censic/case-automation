from typing import Any

from .common import clamp, safe_float


def build_transaction_comps(inputs: dict[str, Any]) -> dict[str, Any]:
    metric = safe_float(inputs.get("ebitda"), 200.0)
    deal_multiples = inputs.get("transaction_multiples") or [8.0, 9.0, 10.5, 11.0]
    deal_multiples = [clamp(safe_float(x, 9.0), 1.0, 30.0) for x in deal_multiples]

    sorted_mults = sorted(deal_multiples)
    low = sorted_mults[max(0, len(sorted_mults) // 4 - 1)]
    mid = sorted_mults[len(sorted_mults) // 2]
    high = sorted_mults[min(len(sorted_mults) - 1, len(sorted_mults) * 3 // 4)]

    range_values = {
        "low": metric * low,
        "mid": metric * mid,
        "high": metric * high,
    }

    net_debt = safe_float(inputs.get("net_debt"), range_values["mid"] * 0.25)
    shares = max(1.0, safe_float(inputs.get("shares_out"), 100.0))

    return {
        "method_name": "Transaction Comps",
        "key_inputs": {
            "metric_name": "EBITDA",
            "metric_value": metric,
            "deal_multiples": deal_multiples,
        },
        "key_outputs": {
            "enterprise_value": range_values["mid"],
            "equity_value": range_values["mid"] - net_debt,
            "implied_price": (range_values["mid"] - net_debt) / shares,
            "valuation_range_ev": range_values,
        },
        "sensitivity_tables": [
            {"label": "Low", "multiple": low, "enterprise_value": range_values["low"]},
            {"label": "Mid", "multiple": mid, "enterprise_value": range_values["mid"]},
            {"label": "High", "multiple": high, "enterprise_value": range_values["high"]},
        ],
        "trace_rows": [
            {"metric": "Deal multiples", "source": inputs.get("transaction_multiple_source", "case precedent table")}
        ],
        "quality_flags": [],
    }
