# Phase 2: reuse validation and shared catalog scenario

Selective recovery checks the original inputs of each retained stage against the current
inputs and validates its output using the existing privileged, programmatic task oracle.
If either check fails, recovery reruns from that stage. This oracle reads ground truth and
does not require an LLM call; its runtime is included in recovery time. It must be identified
as a privileged verifier when comparing selective recovery with other methods.

`reuse_check` trace events record the input and payload checks. `retained_artifacts` and
`retained_valid_artifacts` appear in per-run summaries. These checks are scoped to the
fixed purchase workflow and the inputs it explicitly records; they are not a general
solution for arbitrary external state or side effects.

For a controlled shared-state test, create a `SharedCatalog(task)` and pass it to
`run_experiment` together with an `after_planner` callback. The callback simulates an
external actor changing catalog entries immediately after the first planner output in the
initial attempt, before verification of that output, for every recovery method. If the
first planner call times out but a verification retry produces output, the event fires after
that output. If the initial attempt produces no planner output, the event does not occur,
including when recovery subsequently produces one. It fires at most once per run.
When the catalog changes, recovery uses the updated task for both rerunning and scoring;
the trace records both snapshots. The integration tests cover unchanged and changed
catalogs as well as invalid candidate output. This hook is a test interface; the standard
CLI suite schedules this scenario with `--shared-catalog-change`:

```bash
mas-recovery suite --backend fake --methods none full_restart always_verify selective_recovery --shared-catalog-change
```

Each run gets its own catalog with identical initial data. After its first planner output,
the first product's price increases by one cent and its version by one. The event is also
scheduled for clean controls; timeouts and earlier failures may prevent it occurring.
The manifest describes the scenario. Per-run summaries distinguish scheduled, occurred,
and changed, and retain before/after snapshots when the event occurs.

Per-run summaries record attempted/passed/failed reuse checks, changed inputs, oracle-invalid
payloads, retained results, recovery-planning, reuse-check and environment-reset times,
executed actions, irreversible actions and orders removed by reset. Suite summary CSV/JSON
aggregates these alongside correctness, calls, tokens and latency. Reuse validation uses the
same oracle as the audit; it is not an independent validation. The current world only models
reversible orders: zero irreversible actions is not evidence about real external operations.
If an executed action lacks a reversibility flag, its status is counted as unknown and the
total irreversible-action count is null instead of assuming that it is reversible.

Stage-input preparation, planning, reuse-check, reset and trace-emission timings are measured
components; input preparation includes more than provenance bookkeeping. They do not
measure the total runtime or memory cost of all dependency tracking. Disk-trace overhead
controls measure persistence rather than the full tracking cost. Missing metrics in older
rows remain unknown, not zero.
