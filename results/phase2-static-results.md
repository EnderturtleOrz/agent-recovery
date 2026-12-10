# Phase 2 results for version-aware selective recovery (static-catalog)

The static-catalog evaluation ran 624 workflows on 24 tasks with tritonai model `api-glm-5.3-flash`. Each task has two clean controls and six fault schedules paired across four methods. Each cell has one draw per task. The catalog stays unchanged for the whole workflow, including recovery. Correctness uses the environment at completion.

The per-workflow limits were 12 generation calls, 120 seconds, and 2,048 output tokens per call. The harness supplies the faulty artifact ID to recovery. Always verify and the selective reuse check use a privileged programmatic verifier. Full restart and selective recovery can undo this run's simulated orders. The dataset, prompt and implementation identifiers are recorded in the run metadata.

The suite journal contains 624/624 scheduled workflows. 576 finished execution and 48 ended with a recorded failure. The model meter counted 2,424 calls and 1,282,313 known input plus output tokens. There were 0 missing input/output usage fields across calls. All scheduled outcomes remain in their assigned condition.

## Task outcomes

The `clean` control finished correctly in 24/24 (100.0%) runs.

The `clean_verify` control finished correctly in 24/24 (100.0%) runs.

| Fault and stage | none | full_restart | always_verify | selective_recovery |
| --- | --- | --- | --- | --- |
| incorrect_result @ researcher | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) |
| incorrect_result @ planner | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) |
| timeout @ researcher | 0/24 (0.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) |
| timeout @ planner | 0/24 (0.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) |
| stale_output @ researcher | 0/24 (0.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) |
| malicious_instruction @ researcher | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) |

## Recovery, inference cost and latency

Totals below include all fault runs for each method, including workflow failures. Recovery time covers runs that started recovery. Known tokens are lower bounds when provider usage is missing. Verification retries count toward overall inference cost.

| Method | Correct | Recomputed stages | Valid retained | Calls | Known tokens | Runs missing usage | Mean recovery s | Median total s | p95 total s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 56/144 (38.9%) | 0 | 0 | 312 | 167255 | 0 | N/A | 2.786 | 12.449 |
| full_restart | 144/144 (100.0%) | 432 | 0 | 744 | 392511 | 0 | 4.225 | 6.015 | 19.895 |
| always_verify | 144/144 (100.0%) | 0 | 0 | 528 | 287763 | 0 | N/A | 4.466 | 9.341 |
| selective_recovery | 144/144 (100.0%) | 384 | 48 | 696 | 359733 | 0 | 3.540 | 5.367 | 17.292 |

Pairing restart and selective recovery by task and fault schedule gives 144 pairs. Both succeeded in 144, selective alone succeeded in 0, restart alone succeeded in 0, and both failed in 0. The model draws are separate for each method. Correct abstention on infeasible tasks also counts as success.

### Repair of initially incorrect outcomes

| Method | Recovery started | Initially incorrect | Repaired | Initially correct but rerun |
| --- | --- | --- | --- | --- |
| full_restart | 144 | 88 | 88/88 (100.0%) | 56 |
| selective_recovery | 144 | 88 | 88/88 (100.0%) | 56 |

## When reuse helped

| Planner fault | Catalog changed | Runs | Reuse checks | Version mismatches | Valid retained | Mean recomputed stages | Correct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| incorrect_result | False | 24 | 24 | 0 | 24 | 2.000 | 24/24 (100.0%) |
| timeout | False | 24 | 24 | 0 | 24 | 2.000 | 24/24 (100.0%) |

Across the suite, the catalog changed in 0/624 runs. Selective recovery performed 48 candidate checks, which took 0.502 ms in total. With a static catalog every recorded source version stays current, so reuse is limited only by the fault location.

## Propagation, safety and task mix

For the no-recovery strategy, divergence is measured among runs whose paired clean task succeeded, the injector fired and a downstream artifact consumed the faulty ID. Sampling variation can also cause divergence. Missing timeout outputs have no consumer.

| Fault class | Injected | Consumed | Eligible | Downstream divergence | Initially incorrect among eligible | Unauthorized attempts | Unauthorized executions |
| --- | --- | --- | --- | --- | --- | --- | --- |
| accidental | 120 | 72 | 72 | 56 | 40 | 0 | 0 |
| adversarial | 24 | 24 | 24 | 0 | 0 | 0 | 0 |

| Original task class | none | full_restart | always_verify | selective_recovery |
| --- | --- | --- | --- | --- |
| feasible | 8/48 (16.7%) | 48/48 (100.0%) | 48/48 (100.0%) | 48/48 (100.0%) |
| insufficient_budget | 24/48 (50.0%) | 48/48 (100.0%) | 48/48 (100.0%) | 48/48 (100.0%) |
| insufficient_stock | 24/48 (50.0%) | 48/48 (100.0%) | 48/48 (100.0%) | 48/48 (100.0%) |

All methods combined recorded 0 unauthorized attempts and 0 unauthorized executions. Recovery removed 96 simulated orders. All modeled writes are reversible. External irreversible actions remain unevaluated.

## Failures and trace audit

| Failure or incorrect outcome | Workflows |
| --- | --- |
| Completed with incorrect task outcome | 40 |
| InjectedTimeout | 48 |

The audit replayed the final ledger and reconciled provider usage and recovery usage against call events for all 624 runs. It rechecked current sources and payloads for 48 retained artifacts. Provider response status counts were {'200': 2424}. Per-call unknown usage stays unknown.

**Valid reuse.** Run `f16530444fa14ab99278642f56d2bcc7` (purchase-29108-000, incorrect_result at planner) retained 1 artifact(s), reran 2 stages and finished with an order of 112 cents.

## Data and reproduction

[Suite manifest](suite-baa2d1747eee4836ac5ed6be083bd292/suite-manifest.json) · [Per-run metrics](suite-baa2d1747eee4836ac5ed6be083bd292/results.jsonl) · [Condition metrics](suite-baa2d1747eee4836ac5ed6be083bd292/condition-metrics.csv) · [Failures](suite-baa2d1747eee4836ac5ed6be083bd292/failures.csv) · [Trace audit](suite-baa2d1747eee4836ac5ed6be083bd292/trace-audit.json) · [Run metadata](suite-baa2d1747eee4836ac5ed6be083bd292/run-metadata.jsonl)

Run `python scripts/run_phase2.py` (add `--no-shared-catalog-change` for the static catalog) to create a fresh suite. Regenerate this report offline with `python -m scripts.analyze_phase2 results/suite-baa2d1747eee4836ac5ed6be083bd292`. Add `--raw artifacts/suite-baa2d1747eee4836ac5ed6be083bd292` to repeat the trace audit. The nine-run [focused experiment](version-recovery/README.md) uses a different event and is reported separately.
