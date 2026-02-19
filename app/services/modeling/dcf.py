from typing import Any

from .common import clamp, safe_float


def build_dcf(inputs: dict[str, Any]) -> dict[str, Any]:
    revenue = safe_float(inputs.get("revenue"), 1000.0)
    ebit_margin = clamp(safe_float(inputs.get("ebit_margin"), 0.18), 0.05, 0.5)
    tax_rate = clamp(safe_float(inputs.get("tax_rate"), 0.25), 0.0, 0.5)
    wacc = clamp(safe_float(inputs.get("wacc"), 0.10), 0.06, 0.2)
    growth = clamp(safe_float(inputs.get("growth"), 0.04), -0.05, 0.2)
    terminal_growth = clamp(safe_float(inputs.get("long_term_growth"), 0.02), 0.0, 0.04)

    years = [1, 2, 3, 4, 5]
    fcfs = []
    projected_revenue = revenue
    for _ in years:
        projected_revenue *= 1 + growth
        ebit = projected_revenue * ebit_margin
        nopat = ebit * (1 - tax_rate)
        capex = projected_revenue * 0.04
        da = projected_revenue * 0.03
        dnwc = projected_revenue * 0.01
        fcfs.append(nopat + da - capex - dnwc)

    pv_fcfs = [fcf / ((1 + wacc) ** idx) for idx, fcf in enumerate(fcfs, start=1)]
    terminal_value = fcfs[-1] * (1 + terminal_growth) / max(0.0001, (wacc - terminal_growth))
    pv_terminal = terminal_value / ((1 + wacc) ** 5)
    ev = sum(pv_fcfs) + pv_terminal
    net_debt = safe_float(inputs.get("net_debt"), ev * 0.3)
    equity_value = ev - net_debt
    shares = max(1.0, safe_float(inputs.get("shares_out"), 100.0))
    implied_price = equity_value / shares

    sensitivities = []
    for dw in (-0.01, 0.0, 0.01):
        for dg in (-0.005, 0.0, 0.005):
            w = clamp(wacc + dw, 0.05, 0.25)
            g = clamp(terminal_growth + dg, 0.0, 0.045)
            tv = fcfs[-1] * (1 + g) / max(0.0001, (w - g))
            value = sum(fcf / ((1 + w) ** idx) for idx, fcf in enumerate(fcfs, start=1)) + tv / ((1 + w) ** 5)
            sensitivities.append({"wacc": w, "terminal_growth": g, "enterprise_value": value})

    return {
        "method_name": "DCF",
        "key_inputs": {
            "base_revenue": revenue,
            "ebit_margin": ebit_margin,
            "tax_rate": tax_rate,
            "wacc": wacc,
            "growth": growth,
            "terminal_growth": terminal_growth,
        },
        "projection": [{"year": y, "fcf": fcfs[y - 1], "pv_fcf": pv_fcfs[y - 1]} for y in years],
        "key_outputs": {
            "enterprise_value": ev,
            "equity_value": equity_value,
            "implied_price": implied_price,
        },
        "sensitivity_tables": sensitivities,
        "trace_rows": [
            {"metric": "Revenue", "source": inputs.get("revenue_source", "default/derived")},
            {"metric": "WACC", "source": inputs.get("wacc_source", "assumption")},
        ],
        "quality_flags": [],
    }
