"""Rollback prose is not historical sprint recovery evidence."""

from docs.quality.validate_implementation import validate


def test_rollback_prose_does_not_crash_or_change_historical_recovery_count() -> None:
    historical = [
        {"id": f"OLD-{index}", "status": "REVIEW", "recovery": {"source_spec_status": "REVIEW"}}
        for index in range(92)
    ]
    rows = historical + [{"id": "API-00", "status": "DONE", "recovery": "Revert owned files."}]
    errors = validate({"sprints": rows}, {})
    assert "Legacy reconstruction count changed" not in errors
    historical[0]["status"] = "DONE"
    assert "Unsupported recovered DONE: OLD-0" in validate({"sprints": rows}, {})
