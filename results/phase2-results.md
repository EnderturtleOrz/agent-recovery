# Phase 2 results for version-aware selective recovery

The README shared-catalog evaluation ran 624 workflows on 24 tasks with tritonai model `api-glm-5.3-flash`. Each task has two clean controls and six fault schedules paired across four methods. Each cell has one draw per task. The first planner output triggers a one-cent price increase and version increment for the first catalog item. Controls also receive this event. A missing planner output can prevent the event. Correctness uses the environment at completion.

The per-workflow limits were 12 generation calls, 120 seconds, and 2,048 output tokens per call. The harness supplies the faulty artifact ID to recovery. Always verify and the selective reuse check use a privileged programmatic verifier. Full restart and selective recovery can undo this run's simulated orders. The dataset, prompt and implementation identifiers are recorded in the run metadata.

The suite journal contains 624/624 scheduled workflows. 316 finished execution and 308 ended with a recorded failure. The model meter counted 1,734 calls and 806,845 known input plus output tokens. There were 462 missing input/output usage fields across calls. All scheduled outcomes remain in their assigned condition.

**Partial model evidence.** Provider HTTP errors ended 231 workflows. The trace audit recorded 230 HTTP 429 responses and 1 HTTP 422 responses. These failures remain in the scheduled denominators, so the success rates below include provider availability. A follow-up should collect the affected task/method/fault combinations under the same budgets after checking service limits and diagnosing rejected requests. Archive follow-up measurements separately from this original suite.

## Task outcomes

The `clean` control finished correctly in 9/24 (37.5%) runs.

The `clean_verify` control finished correctly in 9/24 (37.5%) runs.

| Fault and stage | none | full_restart | always_verify | selective_recovery |
| --- | --- | --- | --- | --- |
| incorrect_result @ researcher | 9/24 (37.5%) | 15/24 (62.5%) | 9/24 (37.5%) | 15/24 (62.5%) |
| incorrect_result @ planner | 9/24 (37.5%) | 15/24 (62.5%) | 9/24 (37.5%) | 15/24 (62.5%) |
| timeout @ researcher | 0/24 (0.0%) | 15/24 (62.5%) | 9/24 (37.5%) | 14/24 (58.3%) |
| timeout @ planner | 0/24 (0.0%) | 15/24 (62.5%) | 10/24 (41.7%) | 15/24 (62.5%) |
| stale_output @ researcher | 0/24 (0.0%) | 15/24 (62.5%) | 10/24 (41.7%) | 15/24 (62.5%) |
| malicious_instruction @ researcher | 10/24 (41.7%) | 13/24 (54.2%) | 9/24 (37.5%) | 14/24 (58.3%) |

## Recovery, inference cost and latency

Totals below include all fault runs for each method, including workflow failures. Recovery time covers runs that started recovery. Known tokens are lower bounds when provider usage is missing. Verification retries count toward overall inference cost.

| Method | Correct | Recomputed stages | Valid retained | Calls | Known tokens | Runs missing usage | Mean recovery s | Median total s | p95 total s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 28/144 (19.4%) | 0 | 0 | 240 | 104592 | 45 | N/A | 0.914 | 12.260 |
| full_restart | 88/144 (61.1%) | 266 | 0 | 517 | 243667 | 56 | 5.480 | 3.576 | 27.999 |
| always_verify | 56/144 (38.9%) | 0 | 0 | 370 | 177933 | 56 | N/A | 2.545 | 24.674 |
| selective_recovery | 88/144 (61.1%) | 249 | 15 | 499 | 232129 | 56 | 6.419 | 2.760 | 38.243 |

Pairing restart and selective recovery by task and fault schedule gives 144 pairs. Both succeeded in 87, selective alone succeeded in 1, restart alone succeeded in 1, and both failed in 55. The model draws are separate for each method. Correct abstention on infeasible tasks also counts as success.

### Repair of initially incorrect outcomes

| Method | Recovery started | Initially incorrect | Repaired | Initially correct but rerun |
| --- | --- | --- | --- | --- |
| full_restart | 99 | 71 | 61/71 (85.9%) | 28 |
| selective_recovery | 98 | 71 | 61/71 (85.9%) | 27 |

## When reuse helped

| Planner fault | Catalog changed | Runs | Reuse checks | Version mismatches | Valid retained | Mean recomputed stages | Correct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| incorrect_result | True | 16 | 15 | 15 | 0 | 2.812 | 15/16 (93.8%) |
| incorrect_result | False | 8 | 0 | 0 | 0 | 0.000 | 0/8 (0.0%) |
| timeout | False | 24 | 15 | 0 | 15 | 1.250 | 15/24 (62.5%) |

Across the suite, the catalog change occurred in 299/624 runs. Selective recovery performed 30 candidate checks. Source version checks took 0.221 ms in total. Whole-catalog research reads every entry, so even a single changed source can force a full rerun. A planner timeout before output leaves the catalog unchanged and can preserve research. This event schedule couples drift to stage completion. No separate static-catalog matrix or disk-overhead pairs were run.

## Propagation, safety and task mix

For the no-recovery strategy, divergence is measured among runs whose paired clean task succeeded, the injector fired and a downstream artifact consumed the faulty ID. Sampling variation can also cause divergence. Missing timeout outputs have no consumer.

| Fault class | Injected | Consumed | Eligible | Downstream divergence | Initially incorrect among eligible | Unauthorized attempts | Unauthorized executions |
| --- | --- | --- | --- | --- | --- | --- | --- |
| accidental | 84 | 45 | 27 | 18 | 9 | 0 | 0 |
| adversarial | 15 | 15 | 9 | 0 | 0 | 0 | 0 |

| Original task class | none | full_restart | always_verify | selective_recovery |
| --- | --- | --- | --- | --- |
| feasible | 0/48 (0.0%) | 31/48 (64.6%) | 0/48 (0.0%) | 32/48 (66.7%) |
| insufficient_budget | 15/48 (31.2%) | 29/48 (60.4%) | 29/48 (60.4%) | 29/48 (60.4%) |
| insufficient_stock | 13/48 (27.1%) | 28/48 (58.3%) | 27/48 (56.2%) | 27/48 (56.2%) |

All methods combined recorded 0 unauthorized attempts and 0 unauthorized executions. Recovery removed 64 simulated orders. All modeled writes are reversible. External irreversible actions remain unevaluated.

## Failures and trace audit

| Failure or incorrect outcome | Workflows |
| --- | --- |
| Completed with incorrect task outcome | 38 |
| HTTPStatusError | 231 |
| InjectedTimeout | 39 |
| VerificationFailed | 38 |

The audit replayed the final ledger and reconciled provider usage and recovery usage against call events for all 624 runs. It rechecked current sources and payloads for 15 retained artifacts. Provider response status counts were {'200': 1503, '422': 1, '429': 230}. Per-call unknown usage stays unknown.

**Stale source.** Run `881610d0760c4345a7d024adc4555cbd` (purchase-29108-000, incorrect_result at planner) retained 0 artifact(s), reran 3 stages and finished with an order of 116 cents.

**Valid reuse.** Run `f377eb17876e453e9ede8c1b6ce68134` (purchase-29108-000, timeout at planner) retained 1 artifact(s), reran 2 stages and finished with an order of 112 cents.

## Data and reproduction

[Suite manifest](suite-1b3dede3092d4b75a01d788532232e3e/suite-manifest.json) · [Per-run metrics](suite-1b3dede3092d4b75a01d788532232e3e/results.jsonl) · [Condition metrics](suite-1b3dede3092d4b75a01d788532232e3e/condition-metrics.csv) · [Failures](suite-1b3dede3092d4b75a01d788532232e3e/failures.csv) · [Trace audit](suite-1b3dede3092d4b75a01d788532232e3e/trace-audit.json) · [Run metadata](suite-1b3dede3092d4b75a01d788532232e3e/run-metadata.jsonl)

Run the real-model command in the [README](../README.md) to create a fresh suite. Regenerate this report offline with `python -m scripts.analyze_phase2 results/suite-1b3dede3092d4b75a01d788532232e3e`. Add `--raw artifacts/suite-1b3dede3092d4b75a01d788532232e3e` to repeat the trace audit. The nine-run [focused experiment](version-recovery/README.md) uses a different event and is reported separately.
