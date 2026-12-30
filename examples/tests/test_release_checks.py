"""A release check of the demo's two candidates, run as the server runs one, and the rules it is held to."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import trellis
from pydantic import ValidationError

from trellis_worker import registry
from trellis_worker.results.releasing import Day, Item, MetricPair, Policy, Tolerance, compare, evaluate, policy_of

MODEL = "ins_new_money"
CANDIDATES = Path(__file__).parents[1] / "candidates"

type Report = Mapping[str, Any]
type Job = Callable[[str, str, Mapping[str, object]], Path]


@pytest.fixture(scope="module")
def bases(tmp_path_factory: pytest.TempPathFactory) -> dict[int, Path]:
    """The five saved days, solved by the version in this checkout."""
    model = registry.find(MODEL)
    folders = {}
    for run_id, (day, layers) in enumerate(model.days.items(), 1):
        folders[run_id] = tmp_path_factory.mktemp(f"base{run_id}")
        trellis.run(model.trellis, data=layers, as_of=day, snapshots=folders[run_id] / "snapshots", workers=1, env_file=None)
    return folders


@pytest.fixture(scope="module")
def job(bases: dict[int, Path], tmp_path_factory: pytest.TempPathFactory) -> Job:
    """Runs one operation on a candidate's own code, in a process of its own, and gives the folder it wrote."""
    spec = importlib.util.spec_from_file_location("stage", CANDIDATES / "stage.py")
    assert spec is not None
    assert spec.loader is not None
    staging = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(staging)
    model = registry.find(MODEL)
    policy = policy_of(model)
    assert policy is not None
    held = [
        {"run_id": run_id, "snapshot_id": _snapshot(folder).name, "as_of_date": str(day), "params": model.params().model_dump(mode="json")}
        for (run_id, folder), day in zip(bases.items(), model.days, strict=True)
    ]
    sources: dict[str, Path] = {}

    def run(patch: str, operation: str, request: Mapping[str, object]) -> Path:
        if patch not in sources:
            sources[patch] = tmp_path_factory.mktemp("source")
            staging.stage(sources[patch], patch)
        folder = tmp_path_factory.mktemp("job")
        context = {"policy": policy.model_dump(mode="json"), "bases": held if operation == "release_check" else held[:1]}
        body = {"contract": 1, "id": 9, "attempt": "a", "release": "c", "operation": operation, "model_id": MODEL, "request": request, "context": context}
        (folder / "request.json").write_text(json.dumps(body), encoding="utf-8")
        paths = json.dumps({str(run_id): str(path) for run_id, path in bases.items()})
        env = {**os.environ, "JOB_DIR": str(folder), "POD_UID": "pod", "BASES": paths, "PYTHONPATH": str(sources[patch])}
        subprocess.run([sys.executable, "-B", "-m", "trellis_worker"], env=env, check=False, capture_output=True)
        return folder / "pod"

    return run


def _snapshot(folder: Path) -> Path:
    return next((folder / "snapshots").iterdir())


def _read(file: Path) -> Any:  # noqa: ANN401 -- JSON
    return json.loads(file.read_text(encoding="utf-8"))


def _statuses(report: Report) -> dict[str, str]:
    return {check["id"]: check["status"] for check in report["checks"]}


def test_the_first_candidate_has_matches_expected_changes_and_a_real_problem(job: Job) -> None:
    written = job("large-inflows-rc1.patch", "release_check", {})
    report = _read(written / "release.json")
    assert [day["matched_count"] for day in report["days"]] == [4, 4, 3, 4, 3]
    assert len(report["items"]) == 7
    assert {(item["run_id"], item["portfolio_id"]) for item in report["items"] if item["after_status"] == "rejected"} == {(3, "LIFE-02"), (4, "LIFE-02")}
    assert _statuses(report)["newly_rejected"] == "fail"
    detail = _read(written / "differences" / "3.json")["LIFE-02"]
    assert detail["before"] == {"status": "accepted", "reasons": []}
    assert "duration gap" in detail["after"]["reasons"][0]
    assert {table["table"] for table in detail["tables"]} >= {"proposals", "compliance"}


def test_the_second_candidate_only_leaves_what_a_person_decides(job: Job) -> None:
    report = _read(job("large-inflows-rc2.patch", "release_check", {}) / "release.json")
    assert len(report["items"]) == 7
    assert {item["after_status"] for item in report["items"]} == {"accepted"}
    assert _statuses(report) == {
        "replays": "pass",
        "newly_rejected": "pass",
        "book_yield": "pass",
        "capital_charge": "pass",
        "reach": "person",
        "release_note": "person",
        "tried": "person",
    }


def test_a_trial_solves_one_portfolio_with_the_params_given(job: Job) -> None:
    trial = _read(job("large-inflows-rc2.patch", "release_trial", {"portfolio_id": "LIFE-04", "params": {"max_naic2_pct": 0.1}}) / "trial.json")
    assert [(one["name"], one["compare"]) for one in trial["param_diffs"]] == [("max_naic2_pct", 0.1)]
    assert trial["difference"]["portfolio_id"] == "LIFE-04"
    outcome = _read(job("large-inflows-rc2.patch", "release_trial", {"portfolio_id": "LIFE-04", "params": {"max_naic2_pct": 7}}) / "outcome.json")
    assert outcome["status"] == "Failed"
    assert outcome["error"]["fields"][0]["path"] == ["max_naic2_pct"]


def test_a_version_matches_itself_and_a_tolerance_covers_what_it_says(bases: dict[int, Path], tmp_path: Path) -> None:
    model = registry.find(MODEL)
    before = _snapshot(bases[1])
    assert compare(model, before, before, Tolerance()) == {}
    shutil.copytree(before, tmp_path / before.name)
    trellis.replay(model.trellis, before.name, params={"max_naic2_pct": 0.2}, snapshots=tmp_path, workers=1, env_file=None)
    after = next(folder for folder in tmp_path.iterdir() if folder.name != before.name)

    def yields(width: float) -> dict[str, MetricPair]:
        found = compare(model, before, after, Tolerance(absolute=width))
        return {key: metric for key, difference in found.items() for metric in difference.metrics if metric.name == "book_yield" and metric.changed}

    moved = yields(0.0)
    assert moved
    for key, metric in moved.items():
        assert metric.before is not None
        assert metric.after is not None
        gap = abs(metric.after - metric.before)
        assert key in yields(gap * 0.99)
        assert key not in yields(gap * 1.01)


def _rules(**rule: object) -> Policy:
    return Policy.model_validate({"checks": [{"id": "one", "label": "One", **rule}]})


def test_a_limit_fails_or_asks_a_person_as_the_model_declares() -> None:
    days = [Day(run_id=1, as_of_date="2026-10-16", portfolio_count=10, matched_count=8, error=None)]
    items = [Item(run_id=1, portfolio_id=name, outcome="changed", before_status="accepted", after_status="accepted", headline="") for name in ("a", "b")]
    found = [(item, None) for item in items]

    def status(**rule: object) -> str:
        return evaluate(_rules(**rule), days, found, moves={"yield": 0.002})[0].status

    assert status(kind="changed_share", at_most=0.2) == "pass"
    assert status(kind="changed_share", at_most=0.19) == "fail"
    assert status(kind="changed_share", at_most=0.19, over="person") == "person"
    assert status(kind="metric_change", metric="yield", at_most=0.002) == "pass"
    assert status(kind="metric_change", metric="yield", at_most=0.0019) == "fail"
    assert status(kind="question") == "person"


@pytest.mark.parametrize(
    "rule",
    [
        {"kind": "question", "at_most": 1},
        {"kind": "faults"},
        {"kind": "metric_change", "at_most": 1},
        {"kind": "faults", "at_most": 0, "metric": "yield"},
        {"kind": "faults", "at_most": -1},
        {"kind": "unheard_of", "at_most": 0},
    ],
)
def test_a_rule_that_cannot_be_measured_is_refused(rule: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _rules(**rule)
