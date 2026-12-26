"""Acceptance tests for feature 0.6: CI pipeline.

1. CI runs on every push to main and is green.
2. A deliberately failing test makes CI red (shown once, then reverted).
3. Bundle budget over the limit fails CI.

Criteria 1 and 2 are shown on GitHub (runs recorded in docs/engineering/ci-evidence.md). These tests
pin the workflow's shape so a later edit can't quietly drop a gate.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


@pytest.fixture(scope="module")
def ci() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text())
    return data


def _steps(ci: dict[str, Any], job: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = ci["jobs"][job]["steps"]
    return steps


def _runs(ci: dict[str, Any], job: str) -> str:
    return "\n".join(str(step.get("run", "")) for step in _steps(ci, job))


def test_runs_on_every_push_to_main(ci: dict[str, Any]) -> None:
    # PyYAML reads the bare key `on` as True.
    raw: dict[Any, Any] = ci
    triggers = raw["on"] if "on" in raw else raw[True]
    assert triggers["push"]["branches"] == ["main"]


def test_every_action_is_pinned_to_a_commit_sha(ci: dict[str, Any]) -> None:
    uses = [step["uses"] for job in ci["jobs"].values() for step in job["steps"] if "uses" in step]
    assert uses, "the workflow uses no actions"
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), f"{ref} is not pinned to a SHA"


def test_backend_lint_types_and_tests_run_with_service_containers(ci: dict[str, Any]) -> None:
    job = ci["jobs"]["backend"]
    assert {"postgres", "redis", "qdrant"} <= set(job["services"])
    runs = _runs(ci, "backend")
    for command in ("ruff check", "mypy", "pytest"):
        assert command in runs


def test_frontend_lint_types_tests_build_and_playwright(ci: dict[str, Any]) -> None:
    runs = _runs(ci, "frontend")
    for command in ("npm run lint", "npm run typecheck", "npm test", "npm run build", "npm run e2e"):
        assert command in runs


def test_the_build_step_enforces_the_bundle_budget() -> None:
    package = (ROOT / "frontend" / "package.json").read_text()
    assert re.search(r'"build":\s*"[^"]*check-bundle-budget\.mjs', package)


def test_gitleaks_scans_the_full_history(ci: dict[str, Any]) -> None:
    steps = _steps(ci, "secrets")
    assert any(step.get("with", {}).get("fetch-depth") == 0 for step in steps)
    assert "gitleaks git" in _runs(ci, "secrets")


def test_dependencies_are_audited_for_both_stacks(ci: dict[str, Any]) -> None:
    runs = _runs(ci, "audit")
    assert "npm audit" in runs
    assert "pip-audit" in runs


def test_every_job_has_a_timeout(ci: dict[str, Any]) -> None:
    for name, job in ci["jobs"].items():
        assert job.get("timeout-minutes"), f"job {name} has no timeout"


def test_the_red_runs_are_recorded() -> None:
    evidence = ROOT / "docs" / "engineering" / "ci-evidence.md"
    text = evidence.read_text()
    assert "deliberately failing test" in text.lower()
    assert "bundle budget" in text.lower()
    assert re.search(r"actions/runs/\d+", text)
