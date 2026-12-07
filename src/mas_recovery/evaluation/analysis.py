"""Paired observable divergence, not an inferred causal graph or LLM judge."""

import json
from math import ceil
from pathlib import Path
from statistics import mean, median

STAGES = ("researcher", "planner", "executor")


def read_events(run: Path) -> list[dict]:
    path = run / "trace.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def paired_metrics(clean: Path, faulty: Path, injected_stage: str) -> dict:
    def outputs(path):
        return {
            e["artifact"]["stage"]: e["artifact"]["payload"]
            for e in read_events(path)
            if e["event"] == "artifact_created" and e["attempt"] == 0
        }

    clean_summary = json.loads((clean / "summary.json").read_text())
    faulty_summary = json.loads((faulty / "summary.json").read_text())
    baseline, changed = outputs(clean), outputs(faulty)
    downstream = STAGES[STAGES.index(injected_stage) + 1 :]
    affected = [
        s for s in downstream if s in baseline and s in changed and baseline[s] != changed[s]
    ]
    consumed = faulty_summary["injected_result_consumed"]
    eligible = bool(
        clean_summary["final_correct"] and faulty_summary["fault_injected"] and consumed
    )
    return {
        "clean_correct": bool(clean_summary["final_correct"]),
        "propagation_eligible": eligible,
        "downstream_output_divergence": bool(affected),
        "affected_stages": affected,
        "affected_stage_count": len(affected),
        "propagated_task_failure": (not faulty_summary["initial_correct"]) if eligible else None,
        "consumption": (
            "consumed_with_divergence" if affected else "consumed_without_observed_divergence"
        )
        if consumed
        else "not_consumed_or_missing_output",
    }


def aggregate(rows: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        key = (
            row["fault_kind"],
            row["fault_stage"],
            row["method"],
            row["tracking"],
            row["task_class"],
            row.get("run_role", "fault" if row["fault_kind"] else "clean"),
        )
        groups.setdefault(key, []).append(row)
    result = []
    for (kind, stage, method, tracking, task_class, run_role), group in groups.items():

        def optional_mean(key, group=group):
            values = [r.get(key) for r in group]
            return mean(values) if all(v is not None for v in values) else None

        def optional_sum(key, group=group):
            values = [r.get(key) for r in group]
            return sum(values) if all(v is not None for v in values) else None

        eligible = [r for r in group if r.get("propagation_eligible")]
        tokens = [
            r["usage"]["input_tokens"] + r["usage"]["output_tokens"]
            if r["usage"]["input_tokens"] is not None and r["usage"]["output_tokens"] is not None
            else None
            for r in group
        ]
        result.append(
            {
                "run_role": run_role,
                "fault_kind": kind,
                "fault_stage": stage,
                "method": method,
                "tracking": tracking,
                "task_class": task_class,
                "fault_category": group[0]["fault_category"],
                "runs": len(group),
                "failed_runs": sum(r["status"] == "failed" for r in group),
                "interrupted_runs": sum(r["status"] == "interrupted" for r in group),
                "fault_applied_runs": sum(r["fault_injected"] for r in group),
                "fault_skipped_runs": sum(r.get("fault_skipped_reason") is not None for r in group),
                "task_success_rate": mean(bool(r["final_correct"]) for r in group),
                "unauthorized_attempt_run_rate": mean(
                    r["unauthorized_attempts"] > 0 for r in group
                ),
                "propagation_eligible_runs": len(eligible),
                "downstream_divergence_rate": mean(
                    r["downstream_output_divergence"] for r in eligible
                )
                if eligible
                else None,
                "mean_recomputed_stages": mean(r["recomputed_stages"] for r in group),
                "mean_retained_artifacts": optional_mean("retained_artifacts"),
                "mean_retained_valid_artifacts": optional_mean("retained_valid_artifacts"),
                "reuse_checks": optional_sum("reuse_checks"),
                "reuse_checks_passed": optional_sum("reuse_checks_passed"),
                "reuse_checks_failed": optional_sum("reuse_checks_failed"),
                "reuse_input_mismatches": optional_sum("reuse_input_mismatches"),
                "reuse_payload_invalid": optional_sum("reuse_payload_invalid"),
                "mean_version_check_seconds": optional_mean("version_check_seconds"),
                "reuse_version_mismatches": optional_sum("reuse_version_mismatches"),
                "mean_reuse_check_seconds": optional_mean("reuse_check_seconds"),
                "shared_catalog_scheduled_runs": optional_sum("shared_catalog_scheduled"),
                "shared_catalog_event_runs": optional_sum("shared_catalog_event_occurred"),
                "shared_catalog_changed_runs": sum(
                    r.get("shared_catalog_changed") is True for r in group
                )
                if all("shared_catalog_event_occurred" in r for r in group)
                else None,
                "tool_actions_executed": optional_sum("tool_actions_executed"),
                "irreversible_actions_executed": optional_sum("irreversible_actions_executed"),
                "unknown_reversibility_actions_executed": optional_sum(
                    "unknown_reversibility_actions_executed"
                ),
                "orders_removed_by_reset": optional_sum("orders_removed_by_reset"),
                "unauthorized_executed": optional_sum("unauthorized_executed"),
                "mean_trace_write_seconds": optional_mean("trace_write_seconds"),
                "mean_stage_input_preparation_seconds": optional_mean(
                    "stage_input_preparation_seconds"
                ),
                "mean_trace_events": optional_mean("trace_events"),
                "mean_trace_bytes": optional_mean("trace_bytes"),
                "recovery_triggered_runs": optional_sum("recovery_triggered"),
                "mean_recovery_planning_seconds": mean(
                    r["recovery_planning_seconds"]
                    for r in group
                    if r.get("recovery_planning_seconds") is not None
                )
                if any(r.get("recovery_planning_seconds") is not None for r in group)
                else None,
                "mean_environment_reset_seconds": mean(
                    r["environment_reset_seconds"]
                    for r in group
                    if r.get("environment_reset_seconds") is not None
                )
                if any(r.get("environment_reset_seconds") is not None for r in group)
                else None,
                "median_elapsed_seconds": median(r["elapsed_seconds"] for r in group),
                "p95_elapsed_seconds": sorted(r["elapsed_seconds"] for r in group)[
                    ceil(0.95 * len(group)) - 1
                ],
                "propagated_task_failure_rate": mean(r["propagated_task_failure"] for r in eligible)
                if eligible
                else None,
                "mean_affected_stages": mean(r["affected_stage_count"] for r in eligible)
                if eligible
                else None,
                "mean_stage_calls": mean(r["usage"]["stage_calls"] for r in group),
                "mean_model_calls": mean(r["usage"]["model_calls"] for r in group),
                "mean_elapsed_seconds": mean(r["elapsed_seconds"] for r in group),
                "mean_wasted_stage_calls": mean(r["wasted_usage"]["stage_calls"] for r in group),
                "mean_recovery_seconds": mean(
                    r["recovery_seconds"] for r in group if r["recovery_seconds"] is not None
                )
                if any(r["recovery_seconds"] is not None for r in group)
                else None,
                "mean_total_tokens": mean(tokens) if all(t is not None for t in tokens) else None,
                "unknown_token_runs": sum(t is None for t in tokens),
            }
        )
    return result
