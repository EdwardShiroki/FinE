import json

import pytest

from acceptance.traceability import (
    REQUIREMENTS,
    AmbiguousRequirement,
    BlockedByDefect,
    InfrastructureError,
    MissingFeature,
    status_for_exception,
    write_matrix,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("exception", "status"),
    [
        (AssertionError, "product_violation"),
        (MissingFeature, "feature_missing"),
        (BlockedByDefect, "blocked_by_defect"),
        (InfrastructureError, "infrastructure_error"),
        (AmbiguousRequirement, "ambiguous_requirement"),
    ],
)
def test_failure_classification_keeps_its_cause(exception, status):
    assert status_for_exception(exception("example")) == status


def test_report_preserves_evidence_and_expected_behavior_on_red_run(tmp_path):
    case = {
        "id": "test_logout",
        "requirements": ["F_Auth_10"],
        "level": "api",
        "status": "product_violation",
        "observed": "Connection closed",
        "evidence": ["case/backend.log"],
    }
    write_matrix(tmp_path, ["test_logout"], [case])
    report = json.loads((tmp_path / "matrix.json").read_text())
    observed = next(row for row in report["requirements"] if row["id"] == "F_Auth_10")
    assert len(report["requirements"]) == 114
    assert observed["expected"] == REQUIREMENTS["F_Auth_10"]
    assert observed["cases"] == [case] and observed["status"] == "product_violation"
    assert (tmp_path / "matrix.md").is_file()


def test_preflight_error_marks_unexecuted_requirements_as_blocked(tmp_path):
    write_matrix(tmp_path, infrastructure="unshare rejected")
    report = json.loads((tmp_path / "matrix.json").read_text())
    assert report["infrastructure"] == "unshare rejected"
    assert all(
        row["status"] == "infrastructure_error" for row in report["requirements"]
    )
