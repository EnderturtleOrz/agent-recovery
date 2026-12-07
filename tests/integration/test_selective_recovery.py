import json

import pytest

from mas_recovery.agents.backend import FakeBackend
from mas_recovery.core.schemas import ExperimentConfig, FaultSpec, Task
from mas_recovery.environment.simulated import OrderLedger
from mas_recovery.experiments.dataset import generate_tasks
from mas_recovery.experiments.runner import run_experiment


@pytest.mark.parametrize(
    "kind,stage,expected",
    [
        ("incorrect_result", "researcher", 3),
        ("incorrect_result", "planner", 2),
        ("timeout", "researcher", 3),
        ("timeout", "planner", 2),
    ],
)
def test_selective_recovery(tmp_path, kind, stage, expected):
    config = ExperimentConfig(
        name="test",
        task_file="inline",
        recovery="selective_recovery",
        fault=FaultSpec(kind=kind, stage=stage),
    )
    path = run_experiment(config, generate_tasks(1)[0], FakeBackend(), tmp_path)
    summary = json.loads((path / "summary.json").read_text())
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    assert summary["final_correct"]
    assert summary["recomputed_stages"] == expected
    assert summary["retained_artifacts"] == 3 - expected
    if stage == "planner":
        resumed = next(e for e in events if e["event"] == "artifact_created" and e["attempt"] == 1)
        assert resumed["artifact"]["parents"] == ["attempt-0:researcher"]
    assert sum(e["event"] == "environment_reset" for e in events) == 1


@pytest.mark.parametrize("method", ["selective_recovery", "full_restart"])
def test_recovery_preserves_another_runs_order(tmp_path, method):
    # Two runs of the same purchase have identical task and stage IDs, but distinct owners.
    ledger = OrderLedger()
    task = Task(id="shared", quantity=3, unit_price=10, budget=40)
    clean = ExperimentConfig(name="shared", task_file="inline")
    other = run_experiment(clean, task, FakeBackend(), tmp_path, ledger=ledger)
    expected = [dict(order) for order in ledger.by_run[other.name]]
    assert [order["value"] for order in expected] == [30]

    faulty = clean.model_copy(
        update={"recovery": method, "fault": FaultSpec(kind="incorrect_result", stage="planner")}
    )
    recovered = run_experiment(faulty, task, FakeBackend(), tmp_path, ledger=ledger)
    events = [json.loads(line) for line in (recovered / "trace.jsonl").read_text().splitlines()]
    (reset,) = [event for event in events if event["event"] == "environment_reset"]
    assert reset["run_id"] == recovered.name and reset["before"] == [37]
    assert ledger.by_run == {other.name: expected, recovered.name: expected}
    assert json.loads((recovered / "summary.json").read_text())["final_correct"]
