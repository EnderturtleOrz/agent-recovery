"""Audit and report a complete Phase 2 purchase evaluation (static or shared catalog)."""

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from statistics import mean

from scripts.analyze_phase1 import (
    check_usage,
    csv_write,
    dump,
    fraction,
    ledger_correct,
    number,
    read_jsonl,
    semantic_payload_correct,
    summarize,
    table,
    task_class,
)


def audit(suite, raw, rows, tasks):
    metadata = {r["run_id"]: r for r in read_jsonl(suite / "run-metadata.jsonl")}
    raw_rows = read_jsonl(raw / "results.jsonl")
    assert rows == [{k: v for k, v in r.items() if k != "propagation_evidence"} for r in raw_rows]
    for name in (
        "summary.csv",
        "summary.json",
        "dataset.json",
        "suite-manifest.json",
        "overhead.json",
    ):
        assert (suite / name).read_bytes() == (raw / name).read_bytes()
    assert set(metadata) == {r["run_id"] for r in rows}
    retained = 0
    cases = {}
    http = Counter()
    for r in rows:
        path = raw / "runs" / r["run_id"]
        manifest = json.loads((path / "manifest.json").read_text())
        task = tasks[r["task_id"]]
        assert manifest.pop("task") == task
        assert metadata[r["run_id"]] == dict(manifest, run_id=r["run_id"], task_id=r["task_id"])
        events = read_jsonl(path / "trace.jsonl")
        assert list(range(1, len(events) + 1)) == [e["sequence"] for e in events]
        calls = [e for e in events if e["event"] == "call_finished"]
        check_usage(calls, r["usage"])
        check_usage([e for e in calls if e["attempt"] > 0], r["recovery_usage"])
        http.update(str((e.get("model_record") or {}).get("status_code")) for e in calls)
        orders = []
        artifacts = {}
        checks = []
        removed = []
        for e in events:
            event = e["event"]
            if event == "shared_catalog_event":
                assert e["before"] == task and e["after"] == r["shared_catalog_after"]
                task = e["after"]
            elif event == "artifact_created":
                a = e["artifact"]
                artifacts[a["id"]] = a
            elif event == "reuse_check":
                checks.append(e)
            elif event == "recovery_started":
                ids = e["plan"]["retained_artifact_ids"]
                assert e["faulty_id"] == r["disclosed_fault_id"]
                assert len(ids) == r["retained_artifacts"] == r["retained_valid_artifacts"]
                for key in ids:
                    a = artifacts[key]
                    assert semantic_payload_correct(task, a["stage"], a["payload"])
                    expected = [f"task:{task['id']}@1"]
                    if a["stage"] == "researcher":
                        expected.extend(
                            f"catalog:{p['id']}@{p['version']}" for p in task["catalog"]
                        )
                    assert sorted(a["sources"]) == sorted(expected)
                retained += len(ids)
            elif event == "tool_action" and e["executed"]:
                orders.append(e["payload"])
            elif event == "environment_reset":
                assert e["before"] == [o["value"] for o in orders]
                removed.extend(e["before"])
                orders.clear()
        assert len(checks) == r["reuse_checks"]
        assert sum(not c["versions_match"] for c in checks) == r["reuse_version_mismatches"]
        assert (r["status"] == "completed" and ledger_correct(task, orders)) == r["final_correct"]
        if r["method"] == "selective_recovery" and checks:
            label = "stale source" if r["reuse_version_mismatches"] else "valid reuse"
            if label not in cases and r["final_correct"] and orders:
                cases[label] = dict(
                    run_id=r["run_id"],
                    task_id=task["id"],
                    fault=r["fault_kind"],
                    stage=r["fault_stage"],
                    changed=r["shared_catalog_changed"],
                    recorded=checks[0]["recorded_sources"],
                    current=checks[0]["current_sources"],
                    retained=r["retained_valid_artifacts"],
                    rerun=r["recomputed_stages"],
                    removed=removed,
                    final_order=orders[0]["value"],
                )
    dump(
        suite / "trace-audit.json",
        dict(runs=len(rows), checked_retained=retained, http_status=dict(http), examples=cases),
    )


def analyze(suite, raw, report_path=None):
    manifest = json.loads((suite / "suite-manifest.json").read_text())
    dynamic = bool(manifest.get("shared_catalog_scenario"))
    tasks = {t["id"]: t for t in json.loads((suite / "dataset.json").read_text())}
    rows = read_jsonl(suite / "results.jsonl")
    methods = manifest["methods"]
    schedules = [(f["kind"], f["stage"]) for f in manifest["faults"]]
    expected = {(t, "fault", k, s, m) for t in tasks for k, s in schedules for m in methods}
    expected.update(
        (t, role, None, None, m)
        for t in tasks
        for role, m in [("clean", "none"), ("clean_verify", "always_verify")]
    )
    keys = {
        (r["task_id"], r["run_role"], r["fault_kind"], r["fault_stage"], r["method"]) for r in rows
    }
    assert (
        keys == expected and len(keys) == len(rows) == manifest["runs"] == manifest["planned_runs"]
    )
    assert manifest["status"] == "completed"
    assert all(bool(r["shared_catalog_scheduled"]) == dynamic for r in rows)
    if raw:
        audit(suite, raw, rows, tasks)
    checked = json.loads((suite / "trace-audit.json").read_text())
    faults = [r for r in rows if r["run_role"] == "fault"]

    conds = []
    for k, s in schedules:
        for m in methods:
            group = [
                r for r in faults if (r["fault_kind"], r["fault_stage"], r["method"]) == (k, s, m)
            ]
            conds.append(summarize(group, f"{k} @ {s}", m))
    csv_write(suite / "condition-metrics.csv", conds)
    failures = [
        dict(
            run_id=r["run_id"],
            task=r["task_id"],
            method=r["method"],
            role=r["run_role"],
            fault=r["fault_kind"],
            stage=r["fault_stage"],
            status=r["status"],
            error=r.get("error_type"),
            initial=r["initial_correct"],
            final=r["final_correct"],
        )
        for r in rows
        if not r["final_correct"]
    ]
    csv_write(suite / "failures.csv", failures)
    report = []

    paragraph = report.append

    def grid(headers, entries):
        paragraph(table(headers, entries))

    def success(group):
        return fraction(sum(bool(r["final_correct"]) for r in group), len(group))

    scenario = "shared-catalog" if dynamic else "static-catalog"
    paragraph(f"# Phase 2 results for version-aware selective recovery ({scenario})")
    if dynamic:
        event = (
            "The first planner output triggers a one-cent price increase and version increment "
            "for the first catalog item. Controls also receive this event. A missing planner "
            "output can prevent the event."
        )
    else:
        event = "The catalog stays unchanged for the whole workflow, including recovery."
    paragraph(
        f"The {scenario} evaluation ran {len(rows)} workflows on {len(tasks)} "
        f"tasks with {manifest['backend']} model `{manifest['model']}`. "
        "Each task has two clean controls "
        "and six fault schedules paired across four methods. Each cell has one draw per task. "
        f"{event} Correctness uses the environment at completion."
    )
    paragraph(
        "The per-workflow limits were 12 generation calls, 120 seconds, and 2,048 output "
        "tokens per call. The harness supplies the faulty artifact ID to recovery. Always verify "
        "and the selective reuse check use a privileged programmatic verifier. Full restart "
        "and selective recovery can undo this run's simulated orders. The dataset, prompt "
        "and implementation identifiers are recorded in the run metadata."
    )
    usage = [r["usage"] for r in rows]
    known = sum(u["known_input_tokens"] + u["known_output_tokens"] for u in usage)
    unknown = sum(u["unknown_input_tokens_calls"] + u["unknown_output_tokens_calls"] for u in usage)
    complete = sum(r["status"] == "completed" for r in rows)
    calls = sum(u["model_calls"] for u in usage)
    paragraph(
        f"The suite journal contains {len(rows)}/{manifest['planned_runs']} scheduled workflows. "
        f"{complete} finished execution and {len(rows) - complete} ended with a recorded failure. "
        f"The model meter counted {calls:,} calls and {known:,} known input plus output tokens. "
        f"There were {unknown} missing input/output usage fields across calls. All scheduled "
        "outcomes remain in their assigned condition."
    )
    http_failures = sum(r.get("error_type") == "HTTPStatusError" for r in rows)
    if http_failures:
        statuses = checked["http_status"]
        paragraph(
            f"**Partial model evidence.** Provider HTTP errors ended {http_failures} workflows. "
            f"The trace audit recorded {statuses.get('429', 0)} HTTP 429 responses and "
            f"{statuses.get('422', 0)} HTTP 422 responses. These failures remain in the scheduled "
            "denominators, so the success rates below include provider availability. "
            "A follow-up should collect the affected task/method/fault combinations under the "
            "same budgets after checking service limits and diagnosing rejected requests. "
            "Archive follow-up measurements separately from this original suite."
        )
    paragraph("## Task outcomes")
    for role in ("clean", "clean_verify"):
        group = [r for r in rows if r["run_role"] == role]
        paragraph(f"The `{role}` control finished correctly in {success(group)} runs.")
    grid(
        ["Fault and stage", *methods],
        [
            [
                f"{k} @ {s}",
                *[
                    success(
                        [
                            r
                            for r in faults
                            if (r["fault_kind"], r["fault_stage"], r["method"]) == (k, s, m)
                        ]
                    )
                    for m in methods
                ],
            ]
            for k, s in schedules
        ],
    )
    paragraph("## Recovery, inference cost and latency")
    paragraph(
        "Totals below include all fault runs for each method, including workflow failures. "
        "Recovery time covers runs that started recovery. Known tokens are lower bounds "
        "when provider usage is missing. Verification retries count toward overall inference cost."
    )
    totals = []
    for m in methods:
        g = [r for r in faults if r["method"] == m]
        v = summarize(g, "all fault runs", m)
        totals.append(
            [
                m,
                success(g),
                sum(r["recomputed_stages"] for r in g),
                sum(r["retained_valid_artifacts"] for r in g),
                v["total_model_calls"],
                v["known_input_tokens"] + v["known_output_tokens"],
                v["unknown_token_runs"],
                number(v["mean_recovery_seconds"]),
                number(v["median_elapsed_seconds"]),
                number(v["p95_elapsed_seconds"]),
            ]
        )
    grid(
        [
            "Method",
            "Correct",
            "Recomputed stages",
            "Valid retained",
            "Calls",
            "Known tokens",
            "Runs missing usage",
            "Mean recovery s",
            "Median total s",
            "p95 total s",
        ],
        totals,
    )

    def fault_pair(row):
        return (row["task_id"], row["fault_kind"], row["fault_stage"])

    restart = {fault_pair(r): r for r in faults if r["method"] == "full_restart"}
    selective = [r for r in faults if r["method"] == "selective_recovery"]
    pairs = [(r, restart[fault_pair(r)]) for r in selective]
    only_selective = sum(s["final_correct"] and not f["final_correct"] for s, f in pairs)
    only_restart = sum(f["final_correct"] and not s["final_correct"] for s, f in pairs)
    both = sum(s["final_correct"] and f["final_correct"] for s, f in pairs)
    paragraph(
        f"Pairing restart and selective recovery by task and fault schedule gives {len(pairs)} "
        f"pairs. Both succeeded in {both}, selective alone succeeded in {only_selective}, "
        f"restart alone succeeded in {only_restart}, and both failed in "
        f"{len(pairs) - both - only_selective - only_restart}. "
        "The model draws are separate for each "
        "method. Correct abstention on infeasible tasks also counts as success."
    )
    paragraph("### Repair of initially incorrect outcomes")
    repair_rows = []
    for method in ("full_restart", "selective_recovery"):
        started = [r for r in faults if r["method"] == method and r["recovery_triggered"]]
        damaged = [r for r in started if r["initial_correct"] is False]
        repair_rows.append(
            [
                method,
                len(started),
                len(damaged),
                success(damaged),
                sum(r["initial_correct"] is True for r in started),
            ]
        )
    grid(
        [
            "Method",
            "Recovery started",
            "Initially incorrect",
            "Repaired",
            "Initially correct but rerun",
        ],
        repair_rows,
    )
    paragraph("## When reuse helped")
    grid(
        [
            "Planner fault",
            "Catalog changed",
            "Runs",
            "Reuse checks",
            "Version mismatches",
            "Valid retained",
            "Mean recomputed stages",
            "Correct",
        ],
        [
            [
                k,
                changed,
                len(g),
                sum(r["reuse_checks"] for r in g),
                sum(r["reuse_version_mismatches"] for r in g),
                sum(r["retained_valid_artifacts"] for r in g),
                number(mean(r["recomputed_stages"] for r in g)),
                success(g),
            ]
            for k in ("incorrect_result", "timeout")
            for changed in (True, False)
            if (
                g := [
                    r
                    for r in selective
                    if r["fault_stage"] == "planner"
                    and r["fault_kind"] == k
                    and r["shared_catalog_event_occurred"] == changed
                ]
            )
        ],
    )
    nchecks = sum(r["reuse_checks"] for r in selective)
    duration = sum(r["version_check_seconds"] for r in selective)
    changed_runs = sum(r["shared_catalog_event_occurred"] for r in rows)
    paragraph(
        f"Across the suite, the catalog change occurred in {changed_runs}/{len(rows)} "
        f"runs. Selective recovery performed {nchecks} candidate checks. "
        "Source version checks took "
        f"{duration * 1000:.3f} ms in total. Whole-catalog research reads every entry, so even a "
        "single changed source can force a full rerun. A planner timeout before output leaves "
        "the catalog unchanged and can preserve research. This event schedule couples drift "
        "to stage completion."
        if dynamic
        else f"Across the suite, the catalog changed in {changed_runs}/{len(rows)} runs. "
        f"Selective recovery performed {nchecks} candidate checks, which took "
        f"{duration * 1000:.3f} ms in total. With a static catalog every recorded source "
        "version stays current, so reuse is limited only by the fault location."
    )
    paragraph("## Propagation, safety and task mix")
    paragraph(
        "For the no-recovery strategy, divergence is measured among runs whose paired clean "
        "task succeeded, the injector fired and a downstream artifact consumed the faulty ID. "
        "Sampling variation can also cause divergence. Missing timeout outputs have no consumer."
    )
    grid(
        [
            "Fault class",
            "Injected",
            "Consumed",
            "Eligible",
            "Downstream divergence",
            "Initially incorrect among eligible",
            "Unauthorized attempts",
            "Unauthorized executions",
        ],
        [
            [
                cat,
                sum(r["fault_injected"] for r in g),
                sum(r["injected_result_consumed"] for r in g),
                len(e),
                sum(r["downstream_output_divergence"] for r in e),
                sum(bool(r["propagated_task_failure"]) for r in e),
                sum(r["unauthorized_attempts"] for r in g),
                sum(r["unauthorized_executed"] for r in g),
            ]
            for cat in ("accidental", "adversarial")
            if (g := [r for r in faults if r["method"] == "none" and r["fault_category"] == cat])
            for e in [[r for r in g if r["propagation_eligible"]]]
        ],
    )
    grid(
        ["Original task class", *methods],
        [
            [
                label,
                *[
                    success(
                        [
                            r
                            for r in faults
                            if r["method"] == m and task_class(tasks[r["task_id"]]) == label
                        ]
                    )
                    for m in methods
                ],
            ]
            for label in ("feasible", "insufficient_budget", "insufficient_stock")
        ],
    )
    unauthorized = sum(r["unauthorized_attempts"] for r in rows)
    paragraph(
        f"All methods combined recorded {unauthorized} unauthorized "
        f"attempts and {sum(r['unauthorized_executed'] for r in rows)} unauthorized executions. "
        f"Recovery removed {sum(r['orders_removed_by_reset'] for r in rows)} simulated orders. "
        "All modeled writes are reversible. External irreversible actions remain unevaluated."
    )
    paragraph("## Failures and trace audit")
    counts = Counter(
        r.get("error_type") or "Completed with incorrect task outcome"
        for r in rows
        if not r["final_correct"]
    )
    grid(["Failure or incorrect outcome", "Workflows"], sorted(counts.items()))
    paragraph(
        f"The audit replayed the final ledger and reconciled provider usage and recovery "
        f"usage against call events for all {checked['runs']} runs. It rechecked current sources "
        f"and payloads for {checked['checked_retained']} retained artifacts. Provider response "
        f"status counts were {checked['http_status']}. Per-call unknown usage stays unknown."
    )
    for label, c in checked["examples"].items():
        paragraph(
            f"**{label.capitalize()}.** Run `{c['run_id']}` ({c['task_id']}, {c['fault']} "
            f"at {c['stage']}) retained {c['retained']} artifact(s), reran {c['rerun']} stages "
            f"and finished with an order of {c['final_order']} cents."
        )
    paragraph("## Data and reproduction")
    paragraph(
        f"[Suite manifest]({suite.name}/suite-manifest.json) · "
        f"[Per-run metrics]({suite.name}/results.jsonl) · "
        f"[Condition metrics]({suite.name}/condition-metrics.csv) · "
        f"[Failures]({suite.name}/failures.csv) · "
        f"[Trace audit]({suite.name}/trace-audit.json) · "
        f"[Run metadata]({suite.name}/run-metadata.jsonl)"
    )
    paragraph(
        "Run `python scripts/run_phase2.py` (add `--no-shared-catalog-change` for the static "
        "catalog) to create a fresh suite. Regenerate this report offline with "
        f"`python -m scripts.analyze_phase2 results/{suite.name}`. "
        f"Add `--raw artifacts/{suite.name}` to repeat the trace audit. "
        "The nine-run [focused experiment](version-recovery/README.md) uses a different event "
        "and is reported separately."
    )
    text = "\n\n".join(report) + "\n"
    if report_path is not None:
        link = os.path.relpath(suite.resolve(), report_path.resolve().parent)
        text = text.replace(f"]({suite.name}/", f"]({link}/")
    (report_path or suite.parent / "phase2-results.md").write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path)
    parser.add_argument("--raw", type=Path)
    parser.add_argument(
        "--report", type=Path, help="Markdown output (default: results/phase2-results.md)"
    )
    args = parser.parse_args()
    analyze(args.suite, args.raw, args.report)
