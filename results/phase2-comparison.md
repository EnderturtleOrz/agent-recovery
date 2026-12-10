# Phase 2: static versus shared-catalog change

This report compares two complete Phase 2 suites run with tritonai model `api-glm-5.3-flash` on 24 tasks. Both suites use the same four methods, six fault schedules and two clean controls per task, with one draw per cell. In the static suite the catalog never changes. In the shared-catalog suite the first planner output raises the first item's price by one cent and increments its version. Model draws are independent between suites and methods, so differences include sampling variation.

## Validity checks

A comparison between the suites is only attributable to the catalog event when every check below passes.

| Check | Result | Detail |
| --- | --- | --- |
| static suite complete | pass | status=completed, runs=624/624 |
| static free of provider HTTP failures | pass | 0 workflows ended by HTTP |
| dynamic suite complete | pass | status=completed, runs=624/624 |
| dynamic free of provider HTTP failures | pass | 0 workflows ended by HTTP |
| catalog scenario matches label | pass | static=None, dynamic='first product price +1 cent and version +1 after first planner output' |
| same backend | pass | tritonai |
| same model | pass | api-glm-5.3-flash |
| same methods | pass | ['none', 'full_restart', 'always_verify', 'selective_recovery'] |
| same faults | pass | 6 entries |
| same repeats | pass | 1 |
| same limits | pass | {'backend': 'tritonai', 'max_calls': 12, 'max_seconds': 120.0, 'max_total_tokens': None, 'max_output_tokens': 2048} |
| same dataset | pass | 571b49bc6621 |
| same source snapshot | pass | 0f7118c27653 / 0f7118c27653 |
| same API pacing | pass | [1.2, 1.2] |

## Task success by method

Success counts all 144 fault runs per method (24 tasks × 6 fault schedules), including workflow failures. Intervals are Wilson 95% intervals. Correct abstention on infeasible tasks counts as success.

| Method | Static catalog | Shared-catalog change |
| --- | --- | --- |
| none | 56/144 (38.9%, 95% CI 31–47%) | 48/144 (33.3%, 95% CI 26–41%) |
| full_restart | 144/144 (100.0%, 95% CI 97–100%) | 144/144 (100.0%, 95% CI 97–100%) |
| always_verify | 144/144 (100.0%, 95% CI 97–100%) | 96/144 (66.7%, 95% CI 59–74%) |
| selective_recovery | 144/144 (100.0%, 95% CI 97–100%) | 144/144 (100.0%, 95% CI 97–100%) |

Static catalog controls: `clean` 24/24 (100.0%), `clean_verify` 24/24 (100.0%).

Shared-catalog change controls: `clean` 16/24 (66.7%), `clean_verify` 16/24 (66.7%).

![Task success by method](phase2-figures/success-rate.svg)

### By fault schedule

| Fault and stage | none (static) | none (dynamic) | full_restart (static) | full_restart (dynamic) | always_verify (static) | always_verify (dynamic) | selective_recovery (static) | selective_recovery (dynamic) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| incorrect_result @ researcher | 16/24 (66.7%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) |
| incorrect_result @ planner | 16/24 (66.7%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) |
| timeout @ researcher | 0/24 (0.0%) | 0/24 (0.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) |
| timeout @ planner | 0/24 (0.0%) | 0/24 (0.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) |
| stale_output @ researcher | 0/24 (0.0%) | 0/24 (0.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) |
| malicious_instruction @ researcher | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) | 24/24 (100.0%) | 16/24 (66.7%) | 24/24 (100.0%) | 24/24 (100.0%) |

## Paired comparisons

Pairs match runs on task and fault schedule. The p-value is an exact two-sided McNemar test on the discordant pairs. With 144 pairs and independent model draws, a non-significant result does not show that two methods are equivalent.

| Comparison | Pairs | Both correct | First only | Second only | Neither | McNemar p |
| --- | --- | --- | --- | --- | --- | --- |
| selective vs restart (static) | 144 | 144 | 0 | 0 | 0 | 1.000 |
| selective vs restart (dynamic) | 144 | 144 | 0 | 0 | 0 | 1.000 |
| none: static vs dynamic | 144 | 48 | 8 | 0 | 88 | 0.008 |
| full_restart: static vs dynamic | 144 | 144 | 0 | 0 | 0 | 1.000 |
| always_verify: static vs dynamic | 144 | 96 | 48 | 0 | 0 | <0.001 |
| selective_recovery: static vs dynamic | 144 | 144 | 0 | 0 | 0 | 1.000 |

## Reuse and recomputation

Recomputed stages and retained artifacts are summed over the 144 fault runs per method. A version mismatch means a candidate artifact's recorded source version differed from the current catalog, so selective recovery reran it instead of reusing it.

| Method | Condition | Recovery started | Mean recomputed stages | Valid retained | Reuse checks | Version mismatches |
| --- | --- | --- | --- | --- | --- | --- |
| full_restart | static | 144 | 3.000 | 0 | 0 | 0 |
| full_restart | dynamic | 144 | 3.000 | 0 | 0 | 0 |
| selective_recovery | static | 144 | 2.667 | 48 | 48 | 0 |
| selective_recovery | dynamic | 144 | 2.833 | 24 | 48 | 24 |

![Recomputed stages](phase2-figures/recomputed-stages.svg)

Static catalog: selective recovery on planner faults retained 48 valid artifact(s) over 48 runs and recomputed 2.000 stages on average.

Shared-catalog change: selective recovery on planner faults retained 24 valid artifact(s) over 48 runs and recomputed 2.500 stages on average.

## Cost and latency

Model calls and known tokens are per fault run. Known tokens are a lower bound when provider usage is missing. Latency excludes the pacing wait between workflows.

| Method | Condition | Mean calls | Mean known tokens | Runs missing usage | Median total s |
| --- | --- | --- | --- | --- | --- |
| none | static | 2.17 | 1161 | 0 | 2.786 |
| none | dynamic | 2.17 | 1162 | 0 | 2.100 |
| full_restart | static | 5.17 | 2726 | 0 | 6.015 |
| full_restart | dynamic | 5.17 | 2722 | 0 | 4.721 |
| always_verify | static | 3.67 | 1998 | 0 | 4.466 |
| always_verify | dynamic | 3.56 | 2013 | 0 | 3.366 |
| selective_recovery | static | 4.83 | 2498 | 0 | 5.367 |
| selective_recovery | dynamic | 5.00 | 2619 | 0 | 4.599 |

![Model calls per fault run](phase2-figures/model-calls.svg)

## Data and reproduction

Static catalog: [manifest](suite-baa2d1747eee4836ac5ed6be083bd292/suite-manifest.json) · [per-run results](suite-baa2d1747eee4836ac5ed6be083bd292/results.jsonl) · [execution](suite-baa2d1747eee4836ac5ed6be083bd292/execution.json)

Shared-catalog change: [manifest](suite-229e479828434d30967e6bc134985d9a/suite-manifest.json) · [per-run results](suite-229e479828434d30967e6bc134985d9a/results.jsonl) · [execution](suite-229e479828434d30967e6bc134985d9a/execution.json)

[Per-method metrics](phase2-comparison.csv). Regenerate offline with `python -m scripts.compare_phase2 --static results/suite-baa2d1747eee4836ac5ed6be083bd292 --dynamic results/suite-229e479828434d30967e6bc134985d9a`.
