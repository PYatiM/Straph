"""Structure checks for .github/workflows/cd.yml (CI/CD build and release pipeline)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CD_WORKFLOW = ROOT / ".github" / "workflows" / "cd.yml"


@pytest.fixture(scope="module")
def cd_wf() -> dict[str, Any]:
    data = yaml.safe_load(CD_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_cd_workflow_triggers_and_jobs(cd_wf: dict[str, Any]) -> None:
    triggers = cd_wf.get("on", cd_wf.get(True))
    assert {"push", "pull_request", "workflow_dispatch"}.issubset(set(triggers))
    assert "verify" in cd_wf["jobs"]
    assert "build-and-push-images" in cd_wf["jobs"]
    assert cd_wf["jobs"]["build-and-push-images"]["needs"] == ["verify"]


def test_verify_job_runs_governance_tests_eval_and_compose(cd_wf: dict[str, Any]) -> None:
    steps = cd_wf["jobs"]["verify"]["steps"]
    runs = "\n".join(str(s.get("run", "")) for s in steps)
    assert "verify_governance.py" in runs
    assert "ruff check ." in runs
    assert "pytest" in runs
    assert "services.evaluation.run_prototype_eval" in runs
    assert "docker compose" in runs


def test_build_matrix_covers_all_five_services_with_valid_dockerfiles(
    cd_wf: dict[str, Any],
) -> None:
    matrix = cd_wf["jobs"]["build-and-push-images"]["strategy"]["matrix"]["include"]
    services = {entry["service"]: entry["dockerfile"] for entry in matrix}
    assert set(services) == {"gateway", "detector", "ranker", "dashboard", "target-app"}
    for svc_name, dockerfile_rel in services.items():
        assert (ROOT / dockerfile_rel).is_file(), f"Missing Dockerfile for {svc_name}"


def test_pr_builds_do_not_push_images(cd_wf: dict[str, Any]) -> None:
    steps = cd_wf["jobs"]["build-and-push-images"]["steps"]
    build_step = next(s for s in steps if str(s.get("uses", "")).startswith("docker/build-push"))
    assert "pull_request" in str(build_step["with"]["push"])
