from typing import Any


def run_reconciliation_checks(model_output: dict[str, Any], tolerance: float = 1e-6) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    methods = model_output.get("methods", {})
    if not methods:
        checks.append({"name": "method_selection", "passed": False, "detail": "No valuation methods executed."})
        return {"passed": False, "checks": checks}

    for name, payload in methods.items():
        outputs = payload.get("key_outputs", {})
        ev = outputs.get("enterprise_value")
        eq = outputs.get("equity_value")

        positive_ev = isinstance(ev, (int, float)) and ev > 0
        checks.append(
            {
                "name": f"{name}_positive_ev",
                "passed": positive_ev,
                "detail": f"enterprise_value={ev}",
            }
        )

        if isinstance(ev, (int, float)) and isinstance(eq, (int, float)):
            bridge_ok = eq <= ev + tolerance
            checks.append(
                {
                    "name": f"{name}_equity_le_ev",
                    "passed": bridge_ok,
                    "detail": f"equity_value={eq}, enterprise_value={ev}",
                }
            )
        else:
            checks.append(
                {
                    "name": f"{name}_bridge_present",
                    "passed": False,
                    "detail": "Missing EV or Equity output.",
                }
            )

    passed = all(item["passed"] for item in checks)
    return {"passed": passed, "checks": checks}
