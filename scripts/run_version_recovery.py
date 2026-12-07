"""Paired planner-fault experiment on the fixed 5-unit structured purchase."""

import argparse
import csv
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from mas_recovery.agents.backend import FakeBackend
from mas_recovery.agents.tritonai import TritonAIBackend, make_client
from mas_recovery.core.schemas import ExperimentConfig, FaultSpec, Task
from mas_recovery.environment.simulated import OrderLedger, SharedCatalog
from mas_recovery.experiments.runner import run_experiment, total_usage

ROOT = Path(__file__).resolve().parents[1]
TASK_FILE = "data/tasks/purchase-structured.json"


def run_case(condition, method, task, backend, backend_name, model, output):
    config = ExperimentConfig(
        name=condition,
        task_file=TASK_FILE,
        backend=backend_name,
        recovery=method,
        fault=FaultSpec(kind="incorrect_result", stage="planner", delta=7),
    )
    ledger = OrderLedger()
    other_id = None
    other_before = None

    def change_environment(catalog):
        nonlocal other_id, other_before
        if condition == "price_change":
            first, *rest = catalog.task.catalog
            updated = first.model_copy(
                update={
                    "unit_price": 70,
                    "version": first.version + 1,
                    "previous_price": first.unit_price,
                    "previous_stock": first.stock,
                    "previous_version": first.version,
                }
            )
            catalog.update(task.model_copy(update={"catalog": (updated, *rest)}))
        elif condition == "unrelated_order":
            # Keep this external writer deterministic for both inference backends.
            clean = ExperimentConfig(name="other-purchase", task_file=TASK_FILE)
            other = run_experiment(clean, task, FakeBackend(), output / "external", ledger=ledger)
            other_id = other.name
            other_before = json.dumps(ledger.by_run[other_id], sort_keys=True)

    path = run_experiment(
        config,
        task,
        backend,
        output / "runs",
        model,
        ledger=ledger,
        shared_catalog=SharedCatalog(task),
        after_planner=change_environment,
        raise_errors=False,
    )
    summary = json.loads((path / "summary.json").read_text())
    events = [json.loads(line) for line in (path / "trace.jsonl").read_text().splitlines()]
    extra = total_usage(
        [
            e
            for e in events
            if e["event"] == "call_finished" and (e["attempt"] > 0 or ":retry-" in e["artifact_id"])
        ]
    )
    amounts = [order["value"] for order in ledger.by_run.get(path.name, [])]
    preserved = (
        other_id is not None
        and json.dumps(ledger.by_run.get(other_id), sort_keys=True) == other_before
    )
    return dict(
        condition=condition,
        method=method,
        model=model,
        run_id=path.name,
        fault_id=summary["disclosed_fault_id"],
        status=summary["status"],
        correct=summary["final_correct"],
        orders=json.dumps(amounts),
        other_run_id=other_id,
        other_preserved=preserved if condition == "unrelated_order" else None,
        valid_reused=summary["retained_valid_artifacts"],
        version_checks=summary["reuse_checks"],
        mismatches=summary["reuse_version_mismatches"],
        version_check_us=1e6 * summary["version_check_seconds"],
        recomputed=summary["recomputed_stages"],
        extra_stage_calls=extra["stage_calls"],
        extra_input_tokens=extra["input_tokens"],
        extra_output_tokens=extra["output_tokens"],
    )


def run_matrix(backend, backend_name, model, output):
    task = Task.model_validate_json((ROOT / TASK_FILE).read_text())
    output.mkdir(parents=True, exist_ok=False)
    with (output / "measurements.csv").open("x", newline="") as stream:
        writer = None
        for condition in ("unchanged", "price_change", "unrelated_order"):
            for method in ("selective_recovery", "full_restart", "always_verify"):
                row = run_case(condition, method, task, backend, backend_name, model, output)
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("tritonai", "fake"), default="fake")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.backend == "fake":
        run_matrix(FakeBackend(), args.backend, "deterministic-fake", args.output)
    else:
        load_dotenv(ROOT / ".env", override=False)
        model = os.environ["TRITONAI_MODEL"]
        with make_client() as client:
            run_matrix(TritonAIBackend(client, model), args.backend, model, args.output)
