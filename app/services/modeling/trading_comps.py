from typing import Any

from .common import clamp, safe_float


def build_trading_comps(inputs: dict[str, Any]) -> dict[str, Any]:
    metric = safe_float(inputs.get("ebitda"), 200.0)
    peer_multiples = inputs.get("peer_multiples") or [7.0, 8.0, 9.5, 10.0]
    peer_multiples = [clamp(safe_float(x, 8.0), 1.0, 25.0) for x in peer_multiples]
    median_mult = sorted(peer_multiples)[len(peer_multiples) // 2]

    ev = metric * median_mult
    net_debt = safe_float(inputs.get("net_debt"), ev * 0.25)
    eq = ev - net_debt
    shares = max(1.0, safe_float(inputs.get("shares_out"), 100.0))

    values = []
    for m in peer_multiples:
        values.append({"multiple": m, "enterprise_value": metric * m})

    return {
        "method_name": "Trading Comps",
        "key_inputs": {
            "metric_name": "EBITDA",
            "metric_value": metric,
            "peer_multiples": peer_multiples,
        },
        "key_outputs": {
            "enterprise_value": ev,
            "equity_value": eq,
            "implied_price": eq / shares,
            "selected_multiple": median_mult,
        },
        "sensitivity_tables": values,
        "trace_rows": [
            {"metric": "EBITDA", "source": inputs.get("ebitda_source", "default/derived")},
            {"metric": "Peer multiples", "source": inputs.get("multiple_source", "case comps table")},
        ],
        "quality_flags": [],
    }
