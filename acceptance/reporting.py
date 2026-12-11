"""pytest hooks that preserve requirement evidence across xdist workers."""

import asyncio
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

import pytest

from acceptance.app import reap_worker
from acceptance.traceability import REQUIREMENTS, status_for_exception, write_matrix


def artifact_dir(output, nodeid):
    digest = hashlib.sha256(nodeid.encode()).hexdigest()[:16]
    return output / digest


class Matrix:
    def __init__(self):
        self.selected = set()
        self.cases = {}
        self.reports = defaultdict(list)
        self.errors = []

    def pytest_collection_modifyitems(self, items):
        for item in items:
            ids = {key for marker in item.iter_markers("fs") for key in marker.args}
            if unknown := ids - REQUIREMENTS.keys():
                raise pytest.UsageError(
                    f"{item.nodeid} refers to unknown FS IDs: {sorted(unknown)}"
                )
            level = next(
                (
                    name
                    for name in ("api", "e2e", "unit", "infra")
                    if item.get_closest_marker(name)
                ),
                "other",
            )
            self.cases[item.nodeid] = {"requirements": sorted(ids), "level": level}

    def pytest_collection_finish(self, session):
        self.selected.update(item.nodeid for item in session.items)
        if hasattr(session.config, "workerinput") and os.getenv("FINE_AT_OUTPUT"):
            worker = session.config.workerinput["workerid"]
            index = Path(os.environ["FINE_AT_OUTPUT"]) / f"collection-{worker}.json"
            temporary = index.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({nodeid: self.cases[nodeid] for nodeid in self.selected})
            )
            temporary.replace(index)

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, ids):
        self.selected.update(ids)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        if error and os.getenv("FINE_AT_ROOT"):
            try:
                asyncio.run(reap_worker(node.workerinput["workerid"]))
            except Exception as exc:  # noqa: BLE001 - record cleanup failures without losing results
                self.errors.append(f"Could not reap worker {node.gateway.id}: {exc}")

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        case = self.cases.get(item.nodeid, {})
        report.user_properties.extend(case.items())
        if call.excinfo:
            outcome = "infrastructure_error"
            if report.when == "call":
                outcome = status_for_exception(call.excinfo.value)
            if report.skipped:
                outcome = "not_run"
            report.user_properties.append(("fine_failure", outcome))
        setattr(item, f"fine_{report.when}", report)
        return report

    def pytest_runtest_logreport(self, report):
        self.reports[report.nodeid].append(report)

    def pytest_collectreport(self, report):
        if report.failed:
            self.errors.append(str(report.longrepr))

    def pytest_sessionfinish(self, session, exitstatus):
        output_env = os.getenv("FINE_AT_OUTPUT")
        if not output_env or hasattr(session.config, "workerinput"):
            return
        output = Path(output_env)
        for index in output.glob("collection-*.json"):
            self.cases.update(json.loads(index.read_text()))
        results = [
            self.result(output, nodeid)
            for nodeid in sorted(self.selected | self.reports.keys())
        ]
        write_matrix(
            output,
            self.selected,
            results,
            infrastructure="\n".join(self.errors) or None,
            exit_status=int(exitstatus),
        )

    def result(self, output, nodeid):
        reports = self.reports[nodeid]
        properties = dict(self.cases.get(nodeid, {}))
        incidents = []
        for report in reports:
            properties.update(report.user_properties)
            if report.failed or report.skipped:
                failure = dict(report.user_properties).get(
                    "fine_failure", "infrastructure_error"
                )
                incidents.append((failure, str(report.longrepr)))
        if incidents:
            state, _ = incidents[0]
            observed = "\n\n".join(message for _, message in incidents)
        elif any(report.when == "call" and report.passed for report in reports):
            state, observed = "passed", "All scenario assertions passed."
        else:
            state, observed = (
                "not_run",
                "The selected scenario never reached its assertions.",
            )
        root = artifact_dir(output, nodeid)
        return {
            "id": nodeid,
            "requirements": properties.get("requirements", []),
            "level": properties.get("level", "other"),
            "status": state,
            "observed": observed,
            "duration_seconds": round(sum(report.duration for report in reports), 3),
            "evidence": sorted(
                str(path.relative_to(output))
                for path in root.rglob("*")
                if path.is_file()
            ),
        }
