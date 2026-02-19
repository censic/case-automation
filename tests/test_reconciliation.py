from app.services.reconciliation import run_reconciliation_checks


def test_reconciliation_passes_for_positive_outputs():
    payload = {
        "methods": {
            "DCF": {"key_outputs": {"enterprise_value": 100.0, "equity_value": 75.0}},
            "Trading Comps": {"key_outputs": {"enterprise_value": 80.0, "equity_value": 60.0}},
        }
    }
    result = run_reconciliation_checks(payload)
    assert result["passed"] is True


def test_reconciliation_fails_without_methods():
    result = run_reconciliation_checks({"methods": {}})
    assert result["passed"] is False
    assert result["checks"][0]["name"] == "method_selection"
