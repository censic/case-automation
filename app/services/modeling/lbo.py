from typing import Any

from .common import clamp, safe_float


def _irr(cashflows: list[float]) -> float:
    lo, hi = -0.95, 4.0
    for _ in range(150):
        m = (lo + hi) / 2
        npv = 0.0
        for i, cf in enumerate(cashflows):
            npv += cf / ((1 + m) ** i)
        if npv > 0:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def build_lbo(inputs: dict[str, Any]) -> dict[str, Any]:
    entry_ev = safe_float(inputs.get("entry_ev"), 2500.0)
    entry_debt_pct = clamp(safe_float(inputs.get("target_leverage"), 0.55), 0.2, 0.8)
    ebitda = safe_float(inputs.get("ebitda"), 300.0)
    ebitda_growth = clamp(safe_float(inputs.get("growth"), 0.05), -0.05, 0.2)
    exit_multiple = clamp(safe_float(inputs.get("exit_multiple"), 8.0), 4.0, 20.0)
    interest_rate = clamp(safe_float(inputs.get("cost_of_debt"), 0.08), 0.02, 0.2)

    entry_debt = entry_ev * entry_debt_pct
    entry_equity = entry_ev - entry_debt
    debt_balance = entry_debt

    yearly = []
    cur_ebitda = ebitda
    for year in range(1, 6):
        cur_ebitda *= 1 + ebitda_growth
        fcf = cur_ebitda * 0.45
        interest = debt_balance * interest_rate
        paydown = max(0.0, min(debt_balance, fcf - interest))
        debt_balance -= paydown
        yearly.append({
            "year": year,
            "ebitda": cur_ebitda,
            "fcf": fcf,
            "interest": interest,
            "paydown": paydown,
            "debt_ending": debt_balance,
        })

    exit_ev = yearly[-1]["ebitda"] * exit_multiple
    exit_equity = exit_ev - debt_balance
    moic = exit_equity / max(1.0, entry_equity)
    irr = _irr([-entry_equity, 0, 0, 0, 0, exit_equity])

    return {
        "method_name": "LBO",
        "key_inputs": {
            "entry_ev": entry_ev,
            "entry_debt_pct": entry_debt_pct,
            "entry_equity": entry_equity,
            "interest_rate": interest_rate,
            "exit_multiple": exit_multiple,
        },
        "schedule": yearly,
        "key_outputs": {
            "enterprise_value": exit_ev,
            "equity_value": exit_equity,
            "irr": irr,
            "moic": moic,
        },
        "sensitivity_tables": [
            {"exit_multiple": exit_multiple - 1.0, "equity_value": yearly[-1]["ebitda"] * (exit_multiple - 1.0) - debt_balance},
            {"exit_multiple": exit_multiple, "equity_value": exit_equity},
            {"exit_multiple": exit_multiple + 1.0, "equity_value": yearly[-1]["ebitda"] * (exit_multiple + 1.0) - debt_balance},
        ],
        "trace_rows": [
            {"metric": "Entry EV", "source": inputs.get("entry_ev_source", "case assumptions")},
            {"metric": "Debt %", "source": inputs.get("target_leverage_source", "case assumptions")},
        ],
        "quality_flags": [],
    }
