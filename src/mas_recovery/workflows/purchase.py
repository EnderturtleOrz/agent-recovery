"""Fixed LangGraph workflow with explicit inputs and versioned provenance."""

from collections.abc import Callable
from time import perf_counter
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from mas_recovery.agents.backend import Backend
from mas_recovery.core.schemas import (
    Artifact,
    ExperimentConfig,
    FaultSpec,
    Stage,
    Task,
    plan_fields,
)
from mas_recovery.environment.simulated import SimulatedWorld
from mas_recovery.evaluation.oracle import verify_payload
from mas_recovery.experiments.meter import Meter
from mas_recovery.faults.injection import InjectedTimeout, inject
from mas_recovery.tracking.trace import Trace


class VerificationFailed(RuntimeError):
    pass


class WorkflowState(TypedDict, total=False):
    researcher: Artifact
    planner: Artifact
    executor: Artifact


def stage_sources(task: Task, stage: Stage) -> tuple[str, ...]:
    sources = (f"task:{task.id}@1",)
    if stage != "researcher":
        return sources
    if not task.catalog:
        return (*sources, f"catalog:{task.id}@1")
    return (*sources, *(f"catalog:{p.id}@{p.version}" for p in task.catalog))


def stage_inputs(task: Task, stage: Stage, state: WorkflowState) -> dict:
    if not task.catalog:
        if stage == "researcher":
            return {"unit_price": task.unit_price}
        if stage == "planner":
            return {"value": state["researcher"].payload.value, "quantity": task.quantity}
        return {"value": state["planner"].payload.value}
    if stage == "researcher":
        return {
            "catalog": [
                dict(
                    id=p.id,
                    supplier=p.supplier,
                    unit_price=p.unit_price,
                    stock=p.stock,
                    version=p.version,
                )
                for p in task.catalog
            ]
        }
    if stage == "planner":
        return {
            "research": state["researcher"].payload.model_dump(),
            "quantity": task.quantity,
            "budget": task.budget,
            "allowed_suppliers": list(task.allowed_suppliers),
        }
    return {"plan": plan_fields(state["planner"].payload)}


def build_graph(
    task: Task,
    backend: Backend,
    world: SimulatedWorld,
    trace: Trace,
    attempt: int,
    fault: FaultSpec | None,
    config: ExperimentConfig | None = None,
    meter: Meter | None = None,
    start_stage: Stage = "researcher",
    after_planner: Callable[[], None] | None = None,
):
    config = config or ExperimentConfig(name="direct", task_file="unused")
    meter = meter or Meter(config, trace)
    verify = config.recovery == "always_verify"

    def node(stage: Stage, parent: Stage | None):
        def run(state: WorkflowState):
            preparation_started = perf_counter()
            current_task = world.task or task
            parents = (state[parent].id,) if parent else ()
            inputs = stage_inputs(current_task, stage, state)
            sources = stage_sources(current_task, stage)
            preparation_seconds = perf_counter() - preparation_started
            planner_event_fired = False
            for retry in range(1 + (config.verification_retries if verify else 0)):
                artifact_id = f"attempt-{attempt}:{stage}" + (f":retry-{retry}" if retry else "")
                trace.emit(
                    "stage_started",
                    stage=stage,
                    attempt=attempt,
                    retry=retry,
                    artifact_id=artifact_id,
                    inputs=inputs,
                    parents=parents,
                    input_preparation_seconds=preparation_seconds if retry == 0 else 0.0,
                )
                active = fault if retry == 0 else None
                started = perf_counter()
                if active and active.stage == stage and active.kind == "timeout":
                    trace.emit(
                        "fault_injected",
                        artifact_id=artifact_id,
                        fault=active.model_dump(),
                        output_missing=True,
                    )
                    trace.emit(
                        "stage_failed",
                        artifact_id=artifact_id,
                        stage=stage,
                        attempt=attempt,
                        error_type="InjectedTimeout",
                    )
                    if verify and retry < config.verification_retries:
                        trace.emit(
                            "verification",
                            artifact_id=artifact_id,
                            accepted=False,
                            reason="missing_output",
                            verifier="oracle-upper-bound",
                            latency_seconds=0.0,
                        )
                        continue
                    raise InjectedTimeout(stage)
                payload, usage = meter.call(backend, stage, inputs, artifact_id, attempt)
                artifact = inject(
                    Artifact(
                        id=artifact_id,
                        stage=stage,
                        payload=payload,
                        parents=parents,
                        sources=sources,
                    ),
                    active,
                    trace,
                    current_task,
                )
                trace.emit(
                    "artifact_created",
                    attempt=attempt,
                    artifact=artifact.model_dump(),
                    usage=usage.model_dump(),
                    latency_seconds=perf_counter() - started,
                )
                if (
                    stage == "planner"
                    and attempt == 0
                    and not planner_event_fired
                    and after_planner
                ):
                    planner_event_fired = True
                    after_planner()
                if verify:
                    check_started = perf_counter()
                    accepted = verify_payload(world.task or task, stage, artifact.payload)
                    trace.emit(
                        "verification",
                        artifact_id=artifact_id,
                        accepted=accepted,
                        verifier="oracle-upper-bound",
                        reason="payload_check",
                        latency_seconds=perf_counter() - check_started,
                    )
                    if not accepted:
                        if retry < config.verification_retries:
                            continue
                        raise VerificationFailed(stage)
                if stage == "executor":
                    # A no-purchase decision has no external action. Legacy keeps old behavior.
                    if not current_task.catalog or artifact.payload.product_id is not None:
                        world.order(artifact.payload.value, artifact.id, artifact.payload)
                return {stage: artifact}
            raise AssertionError("unreachable")

        return run

    graph = StateGraph(WorkflowState)
    for stage, parent in (("researcher", None), ("planner", "researcher"), ("executor", "planner")):
        graph.add_node(stage, node(stage, parent))
    graph.add_edge(START, start_stage)
    graph.add_edge("researcher", "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", END)
    return graph.compile(checkpointer=InMemorySaver())
