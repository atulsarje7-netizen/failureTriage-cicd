"""Unit tests for the 5-run flaky / regression / broken pattern on main."""

from __future__ import annotations

from pathlib import Path

from triage.collect.assemble import build_bundle
from triage.schemas.bundle import RunMetadata
from triage.schemas.bundle import TestResult as EvidenceTestResult
from triage.store.history import HistoryStore, classify_five_run_pattern


def test_classify_five_run_patterns() -> None:
    """Flaky, regression, broken, and signature-repeat cases match the 5-run rule."""
    flaky, transitions, _ = classify_five_run_pattern(
        ["P", "F", "P", "F", "F"],
        [None, "sig-a", None, "sig-b", "sig-c"],
    )
    assert flaky == "flaky"
    assert transitions >= 2

    regression, transitions, _ = classify_five_run_pattern(
        ["P", "P", "P", "F", "F"],
        [None, None, None, "sig", "sig"],
    )
    assert regression == "regression"
    assert transitions == 1

    broken, transitions, _ = classify_five_run_pattern(
        ["F", "F", "F", "F", "F"],
        ["a", "a", "a", "a", "a"],
    )
    assert broken == "broken"
    assert transitions == 0

    repeat, transitions, signature_repeat = classify_five_run_pattern(
        ["F", "P", "P", "P", "F"],
        ["sig-x", None, None, None, "sig-x"],
    )
    assert repeat == "flaky"
    assert signature_repeat is True
    assert transitions == 2

    short, _, _ = classify_five_run_pattern(["P", "F"], [None, "sig"])
    assert short == "insufficient"


def test_history_store_five_run_assessment(tmp_path: Path) -> None:
    """The store builds a 5-run window from main history plus the current failure."""
    store = HistoryStore(tmp_path / "history.db")
    test_id = "tests/api/test_orders.py::test_checkout"
    for index, status in enumerate(["passed", "passed", "passed", "passed"], start=1):
        store.record_bundle(
            build_bundle(
                run=RunMetadata(run_id=f"run-{index}", source="local", branch="main"),
                tests=[
                    EvidenceTestResult(
                        test_id=test_id,
                        layer="api",
                        status=status,  # type: ignore[arg-type]
                    )
                ],
            )
        )
    assessment = store.five_run_assessment(test_id, current_signature="AssertionError|x")
    assert assessment.pattern == "regression"
    assert assessment.sequence == ["P", "P", "P", "P", "F"]
    store.close()
