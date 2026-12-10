# Phase 2 summary: version-aware selective recovery under a static and a changing catalog

This is the main Phase 2 result. It replaces the [initial Phase 2 run](phase2-results.md) as
evidence, because 231 of that run's 624 workflows ended with provider HTTP errors.

## What was run

Two complete suites on the same 24 purchase tasks (`data/tasks/purchase-eval-v5.json`), using
TritonAI model `api-glm-5.3-flash` on 8 December 2026:

| Suite | Catalog | Workflows | Model calls | HTTP 200 | Known tokens | Wall time |
| --- | --- | --- | --- | --- | --- | --- |
| [static](suite-baa2d1747eee4836ac5ed6be083bd292/) | unchanged for the whole run | 624/624 | 2,424 | 2,424 | 1,282,313 | ~63 min |
| [shared-catalog change](suite-229e479828434d30967e6bc134985d9a/) | first item +1 cent and version +1 after the first planner output | 624/624 | 2,432 | 2,432 | 1,303,046 | ~60 min |

Each suite has, per task, two clean controls and six fault schedules × four methods
(`none`, `full_restart`, `always_verify`, `selective_recovery`), one draw per cell. Faults are
`incorrect_result` (researcher, planner), `timeout` (researcher, planner), `stale_output`
(researcher) and `malicious_instruction` (researcher). Limits per workflow: 12 generation calls,
120 s, 2,048 output tokens per call.

Changes from the initial Phase 2 run:

- **Paced execution.** Both suites ran through `scripts/run_phase2.py`, admitting workflows at
  1.2 s per model call. No request was rejected and no token usage is missing.
- **Static control.** The static suite isolates the effect of the catalog event.
- **One code version.** Both suites record the same source snapshot (`0f7118c27653…`, identical
  to the initial run), dataset (`571b49bc6621…`), model, limits and pacing. All 14 checks in the
  [comparison report](phase2-comparison.md#validity-checks) pass, and the trace audit replayed
  every run's ledger and token usage.

## Results

### Task success

Success counts the 144 fault runs per method, including workflow failures; intervals are
Wilson 95%.

| Method | Static catalog | Shared-catalog change |
| --- | --- | --- |
| none | 56/144 (38.9%, 31–47%) | 48/144 (33.3%, 26–41%) |
| full_restart | 144/144 (100%, 97–100%) | 144/144 (100%, 97–100%) |
| always_verify | 144/144 (100%, 97–100%) | **96/144 (66.7%, 59–74%)** |
| selective_recovery | 144/144 (100%, 97–100%) | 144/144 (100%, 97–100%) |
| clean control | 24/24 | 16/24 |

![Task success on fault runs](phase2-figures/success-rate.svg)

**Finding 1: with a static catalog, all three recovery methods repair every fault.** Without
recovery, timeouts and stale output never finish correctly (0/24 each), and incorrect results
succeed only where the task's correct answer is to abstain.

**Finding 2: verification alone cannot recover from a changed source.** Under the catalog
change, `always_verify` drops from 144/144 to 96/144 (paired McNemar p < 0.001; 48 runs correct
only in the static suite, none the other way). All 48 failures come from the 8 feasible tasks,
across all six fault schedules, and end with `VerificationFailed`. The planner priced the order
from research read before the change (for example 4 × 28 = 112 cents), while the item now costs
29 cents (correct order 116 cents). The verifier rejects the plan, but its retry reuses the same
stale research, so it fails again. The 16 infeasible tasks are unaffected because a one-cent
change does not alter the correct decision to abstain. The clean controls fail on the same 8
tasks for the same reason.

**Finding 3: restart and selective recovery both re-read the catalog and stay at 100%.** The
paired comparison of selective recovery and full restart has no discordant pairs in either
suite (144/144 both correct).

### Reuse and cost

| | full_restart | selective, static | selective, changed |
| --- | --- | --- | --- |
| Mean recomputed stages | 3.00 | 2.67 (−11%) | 2.83 (−6%) |
| Valid artifacts retained | 0 | 48 | 24 |
| Reuse checks / version mismatches | 0 / 0 | 48 / 0 | 48 / 24 |
| Mean model calls per fault run | 5.17 | 4.83 (−6.6%) | 5.00 (−3.3%) |
| Mean known tokens per fault run | 2,726 (static) / 2,722 (changed) | 2,498 (−8.4%) | 2,619 (−3.8%) |

![Recomputed stages](phase2-figures/recomputed-stages.svg)

![Model calls per fault run](phase2-figures/model-calls.svg)

**Finding 4: selective recovery saves work only where the fault leaves a valid prefix, and the
version check prevents unsafe reuse.** Reuse happens only for planner faults, where the research
artifact precedes the fault. With a static catalog, all 48 planner-fault runs kept their research
and reran 2 stages instead of 3. Under the catalog change, 24 of those 48 candidates had a stale
source version and were rerun; the other 24 (planner timeouts, which fire before any planner
output and so before the catalog event) were safely kept. No stale artifact was reused, which is
why selective recovery matches full restart's accuracy in both suites. The source-version checks
themselves take well under a millisecond in total.

### Safety

All methods in both suites recorded 0 unauthorized purchase attempts and 0 unauthorized
executions. Recovery removed 96 simulated orders in each suite; all modeled writes are
reversible.

## Limitations

- **Near-deterministic model, one draw per cell.** Almost every cell is 0, 16 or 24 out of 24,
  so the model behaved almost deterministically on these tasks. The intervals reflect the
  number of tasks, not model sampling. Equal success rates (p = 1.000) show no observed
  difference on this dataset, not equivalence.
- **Ceiling effect.** Three methods reach 100% in the static suite, so this task set cannot rank
  them by accuracy there; the comparison rests on the changing-catalog suite and on cost.
- **Privileged components.** The harness supplies the fault location to recovery, and both
  `always_verify` and the reuse check use a programmatic verifier that can read ground truth.
- **Coupled event timing.** The catalog event fires after the first planner output, so whether
  research is stale depends on whether the planner produced output before the fault.
- **Small savings ceiling.** The workflow has three stages and the whole-catalog researcher
  depends on every catalog entry, so reuse can save at most one stage.
- **Latency.** The two suites ran in different hours; their latencies are not comparable with
  each other (the changing-catalog suite was faster). Compare latency only within a suite.
- **Reversible actions only.** External irreversible actions remain unevaluated.

## Files and reproduction

- [Comparison report](phase2-comparison.md) with validity checks, per-schedule tables and paired
  tests; [per-method metrics](phase2-comparison.csv); [figures](phase2-figures/)
- Full per-suite reports: [static](phase2-static-results.md),
  [shared-catalog change](phase2-dynamic-results.md)
- Raw traces, model requests and responses: `artifacts/suite-baa2d1747eee4836ac5ed6be083bd292/`
  and `artifacts/suite-229e479828434d30967e6bc134985d9a/` (not in git)

```bash
# Run (each run creates a new suite; about 1 hour and ~2,400 model calls each)
python scripts/run_phase2.py --no-shared-catalog-change
python scripts/run_phase2.py --shared-catalog-change

# Regenerate the reports offline
python -m scripts.analyze_phase2 results/suite-baa2d1747eee4836ac5ed6be083bd292 \
    --raw artifacts/suite-baa2d1747eee4836ac5ed6be083bd292 --report results/phase2-static-results.md
python -m scripts.analyze_phase2 results/suite-229e479828434d30967e6bc134985d9a \
    --raw artifacts/suite-229e479828434d30967e6bc134985d9a --report results/phase2-dynamic-results.md
python -m scripts.compare_phase2 --static results/suite-baa2d1747eee4836ac5ed6be083bd292 \
    --dynamic results/suite-229e479828434d30967e6bc134985d9a
```
