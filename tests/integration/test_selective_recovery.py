import json

import pytest

from mas_recovery.agents.backend import FakeBackend
from mas_recovery.core.schemas import ExperimentConfig, FaultSpec, Task
from mas_recovery.environment.simulated import OrderLedger, SharedCatalog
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


@pytest.mark.parametrize("changed", [False, True])
def test_reuse_checks_shared_catalog_changes(tmp_path, changed):
    task = generate_tasks(1)[0]
    shared = SharedCatalog(task)
    config = ExperimentConfig(
        name="shared-catalog",
        task_file="inline",
        recovery="selective_recovery",
        fault=FaultSpec(kind="incorrect_result", stage="planner"),
    )

    def another_run_updates_catalog(catalog):
        if changed:
            first, *rest = catalog.task.catalog
            updated = first.model_copy(
                update={"unit_price": first.unit_price + 1, "version": first.version + 1}
            )
            catalog.update(catalog.task.model_copy(update={"catalog": (updated, *rest)}))

    path = run_experiment(
        config,
        task,
        FakeBackend(),
        tmp_path,
        shared_catalog=shared,
        after_planner=another_run_updates_catalog,
    )
    summary = json.loads((path / "summary.json").read_text())
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    check = next(e for e in events if e["event"] == "reuse_check")
    assert check["valid"] is not changed
    assert summary["retained_artifacts"] == (0 if changed else 1)
    assert summary["retained_valid_artifacts"] == (0 if changed else 1)
    assert summary["recomputed_stages"] == (3 if changed else 2)
    assert summary["final_correct"]
    event = next(e for e in events if e["event"] == "shared_catalog_event")
    assert event["changed"] == changed


def test_invalid_retained_output_is_recomputed(tmp_path):
    class InitiallyIncorrect(FakeBackend):
        first = True

        def generate(self, stage, inputs):
            payload, usage = super().generate(stage, inputs)
            if stage == "researcher" and self.first:
                self.first = False
                payload = payload.model_copy(update={"note": "invalid"})
            return payload, usage

    task = generate_tasks(1)[0]
    config = ExperimentConfig(
        name="invalid-reuse",
        task_file="inline",
        recovery="selective_recovery",
        fault=FaultSpec(kind="incorrect_result", stage="planner"),
    )
    path = run_experiment(config, task, InitiallyIncorrect(), tmp_path)
    summary = json.loads((path / "summary.json").read_text())
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    check = next(e for e in events if e["event"] == "reuse_check")
    assert check["inputs_match"] and not check["payload_valid"]
    assert summary["retained_artifacts"] == 0
    assert summary["recomputed_stages"] == 3
    assert summary["final_correct"]


def test_full_restart_uses_updated_shared_catalog(tmp_path):
    task = generate_tasks(1)[0]
    shared = SharedCatalog(task)
    config = ExperimentConfig(
        name="shared-restart",
        task_file="inline",
        recovery="full_restart",
        fault=FaultSpec(kind="incorrect_result", stage="planner"),
    )

    def change_catalog(catalog):
        first, *rest = catalog.task.catalog
        updated = first.model_copy(
            update={"unit_price": first.unit_price + 1, "version": first.version + 1}
        )
        catalog.update(catalog.task.model_copy(update={"catalog": (updated, *rest)}))

    path = run_experiment(
        config, task, FakeBackend(), tmp_path, shared_catalog=shared, after_planner=change_catalog
    )
    summary = json.loads((path / "summary.json").read_text())
    assert summary["recomputed_stages"] == 3
    assert summary["final_correct"]


def test_shared_catalog_rejects_empty_update():
    task = generate_tasks(1)[0]
    catalog = SharedCatalog(task)
    with pytest.raises(ValueError, match="cannot be empty"):
        catalog.update(task.model_copy(update={"catalog": ()}))
    assert catalog.task == task


@pytest.mark.parametrize("method", ["none", "always_verify", "full_restart", "selective_recovery"])
def test_catalog_event_has_same_boundary_for_every_method(tmp_path, method):
    task = generate_tasks(1)[0]
    catalog = SharedCatalog(task)
    config = ExperimentConfig(
        name="same-event",
        task_file="inline",
        recovery=method,
        fault=FaultSpec(kind="incorrect_result", stage="planner"),
    )

    def update(shared):
        first, *rest = shared.task.catalog
        updated = first.model_copy(
            update={"unit_price": first.unit_price + 1, "version": first.version + 1}
        )
        shared.update(shared.task.model_copy(update={"catalog": (updated, *rest)}))

    path = run_experiment(
        config,
        task,
        FakeBackend(),
        tmp_path,
        shared_catalog=catalog,
        after_planner=update,
        raise_errors=False,
    )
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    changes = [e for e in events if e["event"] == "shared_catalog_event"]
    assert len(changes) == 1
    event = changes[0]
    assert event["boundary"] == "after_first_planner_output"
    planner = next(
        e
        for e in events
        if e["event"] == "artifact_created" and e["artifact"]["stage"] == "planner"
    )
    assert planner["sequence"] < event["sequence"]
    assert event["before"] == task.model_dump(mode="json")
    assert event["after"] == catalog.task.model_dump(mode="json")
    assert event["changed"]
    if method == "always_verify":
        verification = next(
            e
            for e in events
            if e["event"] == "verification" and e["artifact_id"] == planner["artifact"]["id"]
        )
        assert event["sequence"] < verification["sequence"]
    executor = next(
        (
            e
            for e in events
            if e["event"] == "stage_started" and e["stage"] == "executor" and e["attempt"] == 0
        ),
        None,
    )
    if executor:
        assert event["sequence"] < executor["sequence"]


@pytest.mark.parametrize("kind", ["timeout", "incorrect_result"])
def test_catalog_event_fires_once_on_first_planner_output_with_retries(tmp_path, kind):
    task = generate_tasks(1)[0]
    shared = SharedCatalog(task)
    config = ExperimentConfig(
        name="planner-retry-event",
        task_file="inline",
        recovery="always_verify",
        fault=FaultSpec(kind=kind, stage="planner"),
        verification_retries=2,
    )

    def update_catalog(catalog):
        first, *rest = catalog.task.catalog
        updated = first.model_copy(update={"version": first.version + 1})
        catalog.update(catalog.task.model_copy(update={"catalog": (updated, *rest)}))

    path = run_experiment(
        config, task, FakeBackend(), tmp_path, shared_catalog=shared, after_planner=update_catalog
    )
    summary = json.loads((path / "summary.json").read_text())
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    planner_outputs = [
        e
        for e in events
        if e["event"] == "artifact_created" and e["artifact"]["stage"] == "planner"
    ]
    changes = [e for e in events if e["event"] == "shared_catalog_event"]
    assert len(changes) == 1
    assert changes[0]["sequence"] == planner_outputs[0]["sequence"] + 1
    assert summary["shared_catalog_event_occurred"] and summary["shared_catalog_changed"]
    assert summary["final_correct"]
    if kind == "timeout":
        assert planner_outputs[0]["artifact"]["id"] == "attempt-0:planner:retry-1"
    else:
        assert len(planner_outputs) >= 2


@pytest.mark.parametrize("method", ["full_restart", "selective_recovery"])
def test_catalog_event_does_not_fire_in_recovery_after_initial_timeout(tmp_path, method):
    task = generate_tasks(1)[0]
    shared = SharedCatalog(task)
    config = ExperimentConfig(
        name="timeout-boundary",
        task_file="inline",
        recovery=method,
        fault=FaultSpec(kind="timeout", stage="planner"),
    )
    path = run_experiment(
        config,
        task,
        FakeBackend(),
        tmp_path,
        shared_catalog=shared,
        after_planner=lambda catalog: None,
    )
    summary = json.loads((path / "summary.json").read_text())
    assert summary["final_correct"]
    assert summary["shared_catalog_scheduled"]
    assert not summary["shared_catalog_event_occurred"]


def test_declared_stale_sources_force_rerun_with_matching_inputs_and_output(tmp_path, monkeypatch):
    from mas_recovery.workflows import purchase

    original = purchase.inject

    def stale_provenance(artifact, *args):
        result = original(artifact, *args)
        if result.id == "attempt-0:researcher":
            return result.model_copy(update={"sources": ("catalog:item-0@1",)})
        return result

    monkeypatch.setattr(purchase, "inject", stale_provenance)
    config = ExperimentConfig(
        name="stale-provenance",
        task_file="inline",
        recovery="selective_recovery",
        fault=FaultSpec(kind="incorrect_result", stage="planner"),
    )
    path = run_experiment(config, generate_tasks(1)[0], FakeBackend(), tmp_path)
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    (check,) = [e for e in events if e["event"] == "reuse_check"]
    assert check["inputs_match"] and check["payload_valid"]
    assert not check["versions_match"] and not check["valid"]
    assert check["recorded_sources"] == ["catalog:item-0@1"]
    assert "catalog:item-0@2" in check["current_sources"]
    summary = json.loads((path / "summary.json").read_text())
    assert summary["final_correct"] and summary["recomputed_stages"] == 3
    assert summary["reuse_version_mismatches"] == 1
    assert summary["version_check_seconds"] == check["version_check_seconds"]
