# Phase 2: reuse validation and shared catalog scenario

Before retaining an artifact, selective recovery reconstructs its expected versioned
sources from the current task snapshot. The researcher reads the whole catalog, so the
check covers the task and every catalog entry, including additions and removals. The
planner and executor depend on the task and their parent artifacts. A missing, extra,
duplicated or stale source invalidates the candidate and its downstream suffix.
The existing input snapshot comparison and privileged output oracle also run. All three
checks must pass to reuse a result.

Each `reuse_check` records the declared and current sources, the three verdicts, and
the duration of the version check. Run summaries record valid retained artifacts,
version mismatches and total version-check time. The timer covers construction and
comparison of source identifiers. The broader reuse-check timer includes the input
comparison and programmatic oracle, which reads ground truth and uses zero inference
tokens. The purchase workflow assumes a stable catalog snapshot during each recovery
attempt. See the [three-condition experiment](../results/version-recovery/README.md).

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
