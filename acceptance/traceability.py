"""Read the normative catalog and aggregate pytest evidence per requirement."""

import json
from collections import Counter
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name("requirements.json").read_text())
REQUIREMENTS = CATALOG["requirements"]

STATUSES = (
    "product_violation",
    "feature_missing",
    "blocked_by_defect",
    "infrastructure_error",
    "ambiguous_requirement",
    "not_run",
    "passed",
)


class InfrastructureError(RuntimeError):
    """The harness could not execute a test."""


class MissingFeature(AssertionError):
    """The product exposes no requested user action."""


class BlockedByDefect(AssertionError):
    """A distinct defect stopped this requirement from being exercised."""


class AmbiguousRequirement(AssertionError):
    """The specification does not define an unambiguous assertion."""


def status_for_exception(exc):
    return {
        InfrastructureError: "infrastructure_error",
        MissingFeature: "feature_missing",
        BlockedByDefect: "blocked_by_defect",
        AmbiguousRequirement: "ambiguous_requirement",
    }.get(type(exc), "product_violation")


def write_matrix(
    output, selected=(), results=(), infrastructure=None, exit_status=None
):
    rows = {
        key: {"id": key, "expected": expected, "cases": []}
        for key, expected in REQUIREMENTS.items()
    }
    for result in results:
        for key in result["requirements"]:
            rows[key]["cases"].append(result)
    for row in rows.values():
        statuses = {case["status"] for case in row["cases"]}
        if infrastructure and (not statuses or statuses == {"not_run"}):
            statuses.add("infrastructure_error")
        row["status"] = next(
            (state for state in STATUSES if state in statuses), "not_run"
        )
    payload = {
        "specification": CATALOG["specification"],
        "infrastructure": infrastructure,
        "pytest_exit_status": exit_status,
        "summary": dict(Counter(row["status"] for row in rows.values())),
        "selected_tests": sorted(selected),
        "requirements": list(rows.values()),
        "tests": sorted(results, key=lambda case: case["id"]),
    }
    temporary = output / "matrix.json.tmp"
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(output / "matrix.json")
    lines = ["# Матрица соответствия FinE", ""]
    if infrastructure:
        lines.extend([f"Ошибка стенда: {infrastructure}", ""])
    lines.append(
        " · ".join(
            f"{key} {count}" for key, count in sorted(payload["summary"].items())
        )
    )
    lines.append("")
    lines.extend(["| ФТ | Результат | Проверки |", "| --- | --- | --- |"])
    for row in rows.values():
        tests = "<br>".join(
            f"`{case['id']}` ({case['status']})" for case in row["cases"]
        )
        lines.append(f"| {row['id']} | {row['status']} | {tests} |")
    (output / "matrix.md").write_text("\n".join(lines) + "\n")
