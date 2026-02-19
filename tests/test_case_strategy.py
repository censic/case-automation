from app.services.case_strategy import detect_case_archetype, resolve_case_templates


def test_detect_case_archetype_restructuring_for_pinewood():
    strategy = detect_case_archetype(
        "20260218_foo_pinewood_mobile_homes_inc",
        {"full_text": "Exchange offer and recoveries with distressed debt restructuring context."},
        {"sheets": [{"name": "Recoveries"}, {"name": "Exchange Offer"}]},
    )
    assert strategy["case_archetype"] == "restructuring"
    assert strategy["archetype_confidence"] > 0.5


def test_resolve_case_templates_pinewood():
    strategy = {"case_archetype": "restructuring"}
    resolved = resolve_case_templates("x_pinewood_mobile_homes_inc", strategy, None)
    assert resolved["excel_template_path"] is not None
