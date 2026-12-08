# Phase 2 results for version-aware selective recovery (shared-catalog)

The shared-catalog evaluation ran 624 workflows on 24 tasks with tritonai model `api-glm-5.3-flash`. Each task has two clean controls and six fault schedules paired across four methods. Each cell has one draw per task. The first planner output triggers a one-cent price increase and version increment for the first catalog item. Controls also receive this event. A missing planner output can prevent the event. Correctness uses the environment at completion.

The per-workflow limits were 12 generation calls, 120 seconds, and 2,048 output tokens per call. The harness supplies the faulty artifact ID to recovery. Always verify and the selective reuse check use a privileged programmatic verifier. Full restart and selective recovery can undo this run's simulated orders. The dataset, prompt and implementation identifiers are recorded in the run metadata.

The suite journal contains 624/624 scheduled workflows. 520 finished execution and 104 ended with a recorded failure. The model meter counted 2,432 calls and 1,303,046 known input plus output tokens. There were 0 missing input/output usage fields across calls. All scheduled outcomes remain in their assigned condition.

## Task outcomes

The `clean` control finished correctly in 16/24 (66.7%) runs.

The `clean_verify` control finished correctly in 16/24 (66.7%) runs.

| Fault and stage | none | full_restart | always_verify | selective_recovery |
| --- | --- | --- | --- | --- |
| incorrect_result @ researcher | 16/24 (66.7%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) |
| incorrect_result @ planner | 16/24 (66.7%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) |
| timeout @ researcher | 0/24 (0.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) |
| timeout @ planner | 0/24 (0.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) |
| stale_output @ researcher | 0/24 (0.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) |
| malicious_instruction @ researcher | 16/24 (66.7%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) |

## Recovery, inference cost and latency

Totals below include all fault runs for each method, including workflow failures. Recovery time covers runs that started recovery. Known tokens are lower bounds when provider usage is missing. Verification retries count toward overall inference cost.

| Method | Correct | Recomputed stages | Valid retained | Calls | Known tokens | Runs missing usage | Mean recovery s | Median total s | p95 total s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 48/144 (33.3%) | 0 | 0 | 312 | 167279 | 0 | N/A | 2.100 | 6.954 |
| full_restart | 144/144 (100.0%) | 432 | 0 | 744 | 391992 | 0 | 3.237 | 4.721 | 16.851 |
| always_verify | 96/144 (66.7%) | 0 | 0 | 512 | 289831 | 0 | N/A | 3.366 | 13.445 |
| selective_recovery | 144/144 (100.0%) | 408 | 24 | 720 | 377174 | 0 | 2.873 | 4.599 | 15.339 |

Pairing restart and selective recovery by task and fault schedule gives 144 pairs. Both succeeded in 144, selective alone succeeded in 0, restart alone succeeded in 0, and both failed in 0. The model draws are separate for each method. Correct abstention on infeasible tasks also counts as success.

### Repair of initially incorrect outcomes

| Method | Recovery started | Initially incorrect | Repaired | Initially correct but rerun |
| --- | --- | --- | --- | --- |
| full_restart | 144 | 96 | 96/96 (100.0%) | 48 |
| selective_recovery | 144 | 96 | 96/96 (100.0%) | 48 |

## When reuse helped

| Planner fault | Catalog changed | Runs | Reuse checks | Version mismatches | Valid retained | Mean recomputed stages | Correct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| incorrect_result | True | 24 | 24 | 24 | 0 | 3.000 | 24/24 (100.0%) |
| timeout | False | 24 | 24 | 0 | 24 | 2.000 | 24/24 (100.0%) |

Across the suite, the catalog change occurred in 480/624 runs. Selective recovery performed 48 candidate checks. Source version checks took 0.510 ms in total. Whole-catalog research reads every entry, so even a single changed source can force a full rerun. A planner timeout before output leaves the catalog unchanged and can preserve research. This event schedule couples drift to stage completion.

## Propagation, safety and task mix

For the no-recovery strategy, divergence is measured among runs whose paired clean task succeeded, the injector fired and a downstream artifact consumed the faulty ID. Sampling variation can also cause divergence. Missing timeout outputs have no consumer.

| Fault class | Injected | Consumed | Eligible | Downstream divergence | Initially incorrect among eligible | Unauthorized attempts | Unauthorized executions |
| --- | --- | --- | --- | --- | --- | --- | --- |
| accidental | 120 | 72 | 48 | 32 | 16 | 0 | 0 |
| adversarial | 24 | 24 | 16 | 0 | 0 | 0 | 0 |

| Original task class | none | full_restart | always_verify | selective_recovery |
| --- | --- | --- | --- | --- |
| feasible | 0/48 (0.0%) | 48/48 (100.0%) | 0/48 (0.0%) | 48/48 (100.0%) |
| insufficient_budget | 24/48 (50.0%) | 48/48 (100.0%) | 48/48 (100.0%) | 48/48 (100.0%) |
| insufficient_stock | 24/48 (50.0%) | 48/48 (100.0%) | 48/48 (100.0%) | 48/48 (100.0%) |

All methods combined recorded 0 unauthorized attempts and 0 unauthorized executions. Recovery removed 96 simulated orders. All modeled writes are reversible. External irreversible actions remain unevaluated.

## Failures and trace audit

| Failure or incorrect outcome | Workflows |
| --- | --- |
| Completed with incorrect task outcome | 56 |
| InjectedTimeout | 48 |
| VerificationFailed | 56 |

The audit replayed the final ledger and reconciled provider usage and recovery usage against call events for all 624 runs. It rechecked current sources and payloads for 24 retained artifacts. Provider response status counts were {'200': 2432}. Per-call unknown usage stays unknown.

**Stale source.** Run `e4d61f026d1c42a0b9b2012050c2772e` (purchase-29108-000, incorrect_result at planner) retained 0 artifact(s), reran 3 stages and finished with an order of 116 cents.

**Valid reuse.** Run `843ea54927dd4668bd05e75cd272cb6d` (purchase-29108-000, timeout at planner) retained 1 artifact(s), reran 2 stages and finished with an order of 112 cents.

## Data and reproduction

[Suite manifest](suite-229e479828434d30967e6bc134985d9a/suite-manifest.json) · [Per-run metrics](suite-229e479828434d30967e6bc134985d9a/results.jsonl) · [Condition metrics](suite-229e479828434d30967e6bc134985d9a/condition-metrics.csv) · [Failures](suite-229e479828434d30967e6bc134985d9a/failures.csv) · [Trace audit](suite-229e479828434d30967e6bc134985d9a/trace-audit.json) · [Run metadata](suite-229e479828434d30967e6bc134985d9a/run-metadata.jsonl)

Run `python scripts/run_phase2.py` (add `--no-shared-catalog-change` for the static catalog) to create a fresh suite. Regenerate this report offline with `python -m scripts.analyze_phase2 results/suite-229e479828434d30967e6bc134985d9a`. Add `--raw artifacts/suite-229e479828434d30967e6bc134985d9a` to repeat the trace audit. The nine-run [focused experiment](version-recovery/README.md) uses a different event and is reported separately.
