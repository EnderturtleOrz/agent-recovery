import json

from mas_recovery.agents.backend import FakeBackend
from mas_recovery.core.schemas import ExperimentConfig, FaultSpec
from mas_recovery.environment.simulated import SimulatedWorld
from mas_recovery.experiments.dataset import generate_tasks
from mas_recovery.experiments.runner import run_experiment
from mas_recovery.experiments.suite import run_suite


def test_selective_recovery_metrics_are_saved(tmp_path):
    task = generate_tasks(1)[0]
    config = ExperimentConfig(
        name="metrics",
        task_file="inline",
        recovery="selective_recovery",
        fault=FaultSpec(kind="incorrect_result", stage="planner"),
    )
    path = run_experiment(
        config, task, FakeBackend(), tmp_path / "raw", results_root=tmp_path / "compact"
    )
    summary = json.loads((path / "summary.json").read_text())
    compact = json.loads((tmp_path / "compact" / path.name / "summary.json").read_text())
    assert summary == compact | {"propagation_evidence": summary["propagation_evidence"]}
    assert summary["recovery_triggered"]
    assert summary["reuse_checks"] == summary["reuse_checks_passed"] == 1
    assert summary["reuse_checks_failed"] == 0
    assert summary["retained_artifacts"] == summary["retained_valid_artifacts"] == 1
    assert summary["reuse_validation_independent"] is False
    assert summary["recovery_planning_seconds"] >= 0
    assert summary["reuse_check_seconds"] >= 0
    assert summary["environment_reset_seconds"] >= 0
    assert summary["irreversible_actions_executed"] == 0
    assert summary["shared_catalog_changed"] is None


def test_suite_records_shared_catalog_scenario_and_summary(tmp_path):
    task = generate_tasks(1)[0]
    path = run_suite(
        [task],
        FakeBackend(),
        tmp_path / "raw",
        methods=("none", "full_restart", "always_verify", "selective_recovery"),
        shared_catalog_change=True,
        results_root=tmp_path / "compact",
    )
    manifest = json.loads((path / "suite-manifest.json").read_text())
    rows = [json.loads(line) for line in (path / "results.jsonl").read_text().splitlines()]
    summary = json.loads((path / "summary.json").read_text())
    assert manifest["status"] == "completed" and manifest["shared_catalog_scenario"]
    assert all(r["shared_catalog_scheduled"] for r in rows)
    assert all(
        r["shared_catalog_event_occurred"] == (r["shared_catalog_changed"] is not None)
        for r in rows
    )
    for method in ("none", "full_restart", "always_verify", "selective_recovery"):
        assert any(r["method"] == method and r["shared_catalog_changed"] is True for r in rows)
    assert any(row["reuse_checks"] > 0 for row in summary if row["reuse_checks"] is not None)
    assert (tmp_path / "compact" / path.name / "summary.csv").exists()


def test_unknown_action_reversibility_is_not_assumed_safe(tmp_path, monkeypatch):
    def unknown_order(world, amount, artifact_id, payload=None):
        world.trace.emit("tool_action", authorized=True, executed=True, parent=artifact_id)

    monkeypatch.setattr(SimulatedWorld, "order", unknown_order)
    config = ExperimentConfig(name="unknown", task_file="inline")
    path = run_experiment(config, generate_tasks(1)[0], FakeBackend(), tmp_path)
    summary = json.loads((path / "summary.json").read_text())
    assert summary["unknown_reversibility_actions_executed"] == 1
    assert summary["irreversible_actions_executed"] is None
