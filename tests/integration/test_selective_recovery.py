import json

import pytest

from mas_recovery.agents.backend import FakeBackend
from mas_recovery.core.schemas import ExperimentConfig, FaultSpec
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
