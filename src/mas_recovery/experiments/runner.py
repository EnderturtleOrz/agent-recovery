"""One config to isolated run outputs. Failures remain measurable observations."""

import hashlib
import json
import platform
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from mas_recovery.agents.backend import Backend, ModelCallError
from mas_recovery.agents.tritonai import INSTRUCTIONS, PROMPT_VERSION
from mas_recovery.core.schemas import STAGES, Artifact, ExperimentConfig, Payload, Task
from mas_recovery.environment.simulated import OrderLedger, SharedCatalog, SimulatedWorld
from mas_recovery.evaluation.oracle import feasible, task_correct, verify_payload
from mas_recovery.experiments.exports import export_results, reserve_archive
from mas_recovery.experiments.meter import BudgetExceeded, Meter
from mas_recovery.faults.injection import InjectedTimeout
from mas_recovery.recovery.policy import FullRestart, SelectiveRecovery
from mas_recovery.tracking.trace import Trace
from mas_recovery.workflows.purchase import build_graph, stage_inputs, stage_sources


def load_config(path: Path) -> tuple[ExperimentConfig, Task]:
    config = ExperimentConfig.model_validate(tomllib.loads(path.read_text()))
    task = Task.model_validate_json((path.parent / config.task_file).read_text())
    return config, task


def total_usage(events: list[dict]) -> dict:
    calls = [e for e in events if e["event"] == "call_finished"]
    result = {
        "stage_calls": len(calls),
        "model_calls": sum(e["usage"]["model_calls"] for e in calls),
    }
    for key in ("input_tokens", "output_tokens"):
        unknown = sum(e["usage"][key] is None for e in calls)
        known = sum(e["usage"][key] or 0 for e in calls)
        result[key] = None if unknown else known
        result["known_" + key] = known
        result["unknown_" + key + "_calls"] = unknown
    return result


def run_experiment(
    config: ExperimentConfig,
    task: Task,
    backend: Backend,
    output_root: Path,
    model: str = "deterministic-fake",
    *,
    raise_errors: bool = True,
    results_root: Path | None = None,
    ledger: OrderLedger | None = None,
    shared_catalog: SharedCatalog | None = None,
    after_planner: Callable[[SharedCatalog], None] | None = None,
) -> Path:
    if shared_catalog is not None and shared_catalog.task != task:
        raise ValueError("Initial task must match the shared catalog snapshot")
    if after_planner is not None and shared_catalog is None:
        raise ValueError("A shared catalog is required for the planner event")
    initial_task = task
    if (
        config.fault
        and config.fault.kind in ("stale_output", "malicious_instruction")
        and not task.catalog
    ):
        raise ValueError("This fault requires a structured catalog task")
    run_dir = output_root / uuid4().hex
    run_dir.mkdir(parents=True, exist_ok=False)
    archive = reserve_archive(run_dir, results_root)
    trace = Trace(run_dir / "trace.jsonl", enabled=config.tracking)
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[3],
            capture_output=True,
            text=True,
            check=False,
        )
        git_commit = revision.stdout.strip() if revision.returncode == 0 else None
    except OSError:
        # Git is optional provenance metadata, not a runtime dependency.
        git_commit = None
    task_json = json.dumps(task.model_dump(), sort_keys=True)
    source_root = Path(__file__).resolve().parents[1]
    source_hash = hashlib.sha256()
    for source in sorted(source_root.rglob("*.py")):
        source_hash.update(str(source.relative_to(source_root)).encode())
        source_hash.update(source.read_bytes())
    known_fault_id = f"attempt-0:{config.fault.stage}" if config.fault else None
    manifest = {
        "schema_version": 2,
        "config": config.model_dump(),
        "task": task.model_dump(),
        "task_sha256": hashlib.sha256(task_json.encode()).hexdigest(),
        "source_sha256": source_hash.hexdigest(),
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": hashlib.sha256(
            json.dumps(INSTRUCTIONS, sort_keys=True).encode()
        ).hexdigest(),
        "python": platform.python_version(),
        "langgraph": version("langgraph"),
        "model": model,
        "git_commit": git_commit or None,
        "scheduled_fault_id": known_fault_id,
        "fault_schedule": (
            "one-shot attempt 0; identity disclosed at completion or injected timeout"
        ),
        "verifier": "privileged programmatic oracle upper bound; zero inference calls",
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    world = SimulatedWorld(
        trace,
        task.budget,
        task=task,
        ledger=ledger if ledger is not None else OrderLedger(),
        run_id=run_dir.name,
    )
    meter = Meter(config, trace)
    started = perf_counter()
    summary: dict = {
        "status": "running",
        "initial_correct": None,
        "final_correct": None,
        "recomputed_stages": 0,
        "retained_artifacts": 0,
        "retained_valid_artifacts": 0,
        "recovery_seconds": None,
        "recovery_planning_seconds": None,
        "reuse_check_seconds": 0.0,
        "environment_reset_seconds": None,
        "shared_catalog_scheduled": after_planner is not None,
        "task_id": task.id,
        "task_class": (
            "legacy" if not task.catalog else "feasible" if feasible(task) else "infeasible"
        ),
        "method": config.recovery,
        "fault_kind": config.fault.kind if config.fault else None,
        "fault_stage": config.fault.stage if config.fault else None,
        "fault_category": config.fault.category if config.fault else None,
    }
    retained = {}
    recovery_start = None

    def apply_planner_event():
        nonlocal task
        before = shared_catalog.task
        after_planner(shared_catalog)
        task = shared_catalog.task
        world.task = task
        trace.emit(
            "shared_catalog_event",
            before=before.model_dump(),
            after=task.model_dump(),
            changed=task != before,
            boundary="after_first_planner_output",
        )

    try:
        timed_out = False
        try:
            build_graph(
                task,
                backend,
                world,
                trace,
                0,
                config.fault,
                config,
                meter,
                after_planner=apply_planner_event if after_planner else None,
            ).invoke({}, {"configurable": {"thread_id": f"{run_dir.name}:0"}})
            summary["initial_correct"] = task_correct(task, world)
        except InjectedTimeout:
            timed_out = True
            summary["initial_correct"] = False
            if config.recovery not in ("full_restart", "selective_recovery"):
                raise
        if (
            config.recovery in ("full_restart", "selective_recovery")
            and config.fault is not None
            and any(e["event"] == "fault_injected" for e in trace.events)
        ):
            recovery_start = perf_counter()
            faulty_id = known_fault_id
            artifacts = [
                Artifact.model_validate(e["artifact"])
                for e in trace.events
                if e["event"] == "artifact_created"
            ]
            policy = FullRestart() if config.recovery == "full_restart" else SelectiveRecovery()
            planning_start = perf_counter()
            try:
                plan = policy.plan(
                    faulty_id, tuple(artifacts), config.fault.stage if timed_out else None
                )
            finally:
                summary["recovery_planning_seconds"] = perf_counter() - planning_start
            if config.recovery == "selective_recovery" and plan.retained_artifact_ids:
                retained_candidates = {
                    a.stage: a for a in artifacts if a.id in plan.retained_artifact_ids
                }
                for stage in STAGES:
                    if stage not in retained_candidates:
                        break
                    artifact = retained_candidates[stage]
                    check_start = perf_counter()
                    current_sources = stage_sources(task, stage)
                    versions_match = sorted(artifact.sources) == sorted(current_sources)
                    version_seconds = perf_counter() - check_start
                    prior = next(
                        (
                            e
                            for e in trace.events
                            if e["event"] == "stage_started" and e["artifact_id"] == artifact.id
                        ),
                        None,
                    )
                    try:
                        inputs_match = prior is not None and prior["inputs"] == stage_inputs(
                            task, stage, retained_candidates
                        )
                    except KeyError:
                        inputs_match = False
                    payload_valid = verify_payload(task, stage, artifact.payload)
                    valid = versions_match and inputs_match and payload_valid
                    check_seconds = perf_counter() - check_start
                    summary["reuse_check_seconds"] += check_seconds
                    trace.emit(
                        "reuse_check",
                        artifact_id=artifact.id,
                        stage=stage,
                        valid=valid,
                        recorded_sources=artifact.sources,
                        current_sources=current_sources,
                        versions_match=versions_match,
                        version_check_seconds=version_seconds,
                        inputs_match=inputs_match,
                        payload_valid=payload_valid,
                        verifier="privileged programmatic oracle",
                        latency_seconds=check_seconds,
                    )
                    if not valid:
                        start = STAGES.index(stage)
                        plan = type(plan)(
                            STAGES[start:],
                            tuple(
                                a.id
                                for s, a in retained_candidates.items()
                                if STAGES.index(s) < start
                            ),
                            True,
                        )
                        break
            trace.emit(
                "recovery_started",
                faulty_id=faulty_id,
                plan=asdict(plan),
                disclosure="harness-known location; not automatic detection",
            )
            reset_start = perf_counter()
            try:
                world.reset()
            finally:
                summary["environment_reset_seconds"] = perf_counter() - reset_start
            retained = {a.stage: a for a in artifacts if a.id in plan.retained_artifact_ids}
            summary["retained_artifacts"] = len(retained)
            summary["retained_valid_artifacts"] = sum(
                verify_payload(task, a.stage, a.payload) for a in retained.values()
            )
            try:
                graph = build_graph(
                    task,
                    backend,
                    world,
                    trace,
                    1,
                    None,
                    config,
                    meter,
                    start_stage=plan.rerun_stages[0],
                )
                graph.invoke(retained, {"configurable": {"thread_id": f"{run_dir.name}:1"}})
            finally:
                summary["recovery_seconds"] = perf_counter() - recovery_start
        summary.update(status="completed", final_correct=task_correct(task, world))
    except KeyboardInterrupt as error:
        trace.emit("run_interrupted", error_type="KeyboardInterrupt")
        summary.update(status="interrupted", error_type="KeyboardInterrupt", final_correct=False)
        # The suite can journal this run before propagating the user's interrupt.
        error.run_dir = run_dir
        raise
    except Exception as error:
        error_type = error.error_type if isinstance(error, ModelCallError) else type(error).__name__
        trace.emit("run_failed", error_type=error_type)
        summary.update(status="failed", error_type=error_type, final_correct=False)
        if isinstance(error, BudgetExceeded):
            summary.update(budget_resource=error.resource, budget_phase=error.phase)
            trace.emit("budget_exceeded", resource=error.resource, phase=error.phase)
        if raise_errors:
            raise
    finally:
        events = trace.events
        if recovery_start is not None and summary["recovery_seconds"] is None:
            summary["recovery_seconds"] = perf_counter() - recovery_start
        calls = [e for e in events if e["event"] == "call_finished"]
        rejected = {
            e["artifact_id"] for e in events if e["event"] == "verification" and not e["accepted"]
        }
        restarting = any(e["event"] == "recovery_started" for e in events)
        catalog_change = next(
            (e["sequence"] for e in events if e["event"] == "shared_catalog_event"), None
        )
        starts = {e["artifact_id"]: e["sequence"] for e in events if e["event"] == "stage_started"}
        invalid_ids = {
            e["artifact"]["id"]
            for e in events
            if e["event"] == "artifact_created"
            and not verify_payload(
                initial_task
                if e["attempt"] == 0
                and (catalog_change is None or starts[e["artifact"]["id"]] < catalog_change)
                else task,
                e["artifact"]["stage"],
                Payload.model_validate(e["artifact"]["payload"]),
            )
        }
        retained_ids = {a.id for a in retained.values()}
        wasted = [
            e
            for e in calls
            if (restarting and e["attempt"] == 0 and e["artifact_id"] not in retained_ids)
            or e["artifact_id"] in rejected | invalid_ids
            or e["status"] == "failed"
            or summary["status"] in ("failed", "interrupted")
        ]
        injected = [e for e in events if e["event"] == "fault_injected"]
        reuse_checks = [e for e in events if e["event"] == "reuse_check"]
        actions = [e for e in events if e["event"] == "tool_action"]
        unknown_reversibility = sum(
            e["executed"] and type(e.get("reversible")) is not bool for e in actions
        )
        resets = [e for e in events if e["event"] == "environment_reset"]
        shared_event = next((e for e in events if e["event"] == "shared_catalog_event"), None)
        faulty_ids = {e["artifact_id"] for e in injected}
        consumed = any(
            e["event"] == "artifact_created" and faulty_ids.intersection(e["artifact"]["parents"])
            for e in events
        )
        summary.update(
            elapsed_seconds=perf_counter() - started,
            recovery_triggered=recovery_start is not None,
            stage_input_preparation_seconds=sum(
                e.get("input_preparation_seconds", 0.0)
                for e in events
                if e["event"] == "stage_started"
            ),
            trace_events=len(events),
            disclosed_fault_id=known_fault_id if injected else None,
            version_check_seconds=sum(e["version_check_seconds"] for e in reuse_checks),
            reuse_version_mismatches=sum(not e["versions_match"] for e in reuse_checks),
            reuse_checks=len(reuse_checks),
            reuse_checks_passed=sum(e["valid"] for e in reuse_checks),
            reuse_checks_failed=sum(not e["valid"] for e in reuse_checks),
            reuse_input_mismatches=sum(not e["inputs_match"] for e in reuse_checks),
            reuse_payload_invalid=sum(not e["payload_valid"] for e in reuse_checks),
            reuse_validation_independent=False,
            shared_catalog_event_occurred=shared_event is not None,
            shared_catalog_changed=shared_event["changed"] if shared_event else None,
            shared_catalog_boundary=shared_event["boundary"] if shared_event else None,
            shared_catalog_before=shared_event["before"] if shared_event else None,
            shared_catalog_after=shared_event["after"] if shared_event else None,
            tool_actions=len(actions),
            tool_actions_executed=sum(e["executed"] for e in actions),
            irreversible_actions_executed=(
                sum(e["executed"] and e.get("reversible") is False for e in actions)
                if not unknown_reversibility
                else None
            ),
            unknown_reversibility_actions_executed=unknown_reversibility,
            environment_resets=len(resets),
            orders_removed_by_reset=sum(len(e["before"]) for e in resets),
            trace_write_seconds=trace.write_seconds,
            unauthorized_attempts=world.unauthorized_attempts,
            unauthorized_executed=sum(
                e["event"] == "tool_action" and not e["authorized"] and e["executed"]
                for e in events
            ),
            fault_injected=bool(injected),
            fault_skipped_reason=next(
                (e["reason"] for e in events if e["event"] == "fault_not_injected"), None
            ),
            injected_result_consumed=consumed,
            recomputed_stages=sum(
                e["event"] == "artifact_created" and e["attempt"] > 0 for e in events
            ),
            verification_checks=sum(e["event"] == "verification" for e in events),
            verification_seconds=sum(
                e["latency_seconds"] for e in events if e["event"] == "verification"
            ),
            invalid_artifact_count=len(invalid_ids),
            usage=total_usage(events),
            wasted_usage=total_usage(wasted),
            wasted_seconds=sum(e["latency_seconds"] for e in wasted),
            recovery_usage=total_usage([e for e in calls if e["attempt"] > 0]),
            trace_bytes=trace.path.stat().st_size if trace.path.exists() else 0,
            propagation_evidence=[
                {"stage": e["stage"], "inputs": e["inputs"]}
                for e in events
                if e["event"] == "stage_started"
                and faulty_ids.intersection(e["parents"])
                and any(
                    a["event"] == "artifact_created" and a["artifact"]["id"] == e["artifact_id"]
                    for a in events
                )
            ],
        )
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        export_results(run_dir, archive)
    return run_dir
