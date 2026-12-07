# Version-aware recovery in the purchase workflow

The planner fault increases the order amount by 7 cents. Each method receives the same
fault schedule with artifact ID `attempt-0:planner`. The always-verify baseline checks
each intermediate output and can reject the planner output before execution. The other
methods start recovery after the first attempt. All runs use the same five-unit task,
12-call limit, 120-second limit, and 2,048 output-token cap per call.

The environment event runs immediately after the first planner output, before verification.
The unchanged condition leaves the snapshot alone. The price change updates item-0
from 66 cents at v2 to 70 cents at v3. In the unrelated-order condition, a second,
deterministic purchase workflow places a real simulated order in the same ledger. Its
full order record and owner are compared before and after recovery.

## Results

Each row is one TritonAI run using `api-glm-5.3-flash` on commit `2950e73`. Correctness uses the catalog at
completion. Valid reuse counts artifacts retained across attempts and checked against
the current task. Version time covers construction and comparison of source identifiers.
Extra calls count stage generations during recovery or verification retries. Extra tokens
are the sum of their input and output tokens. The version check itself makes zero model calls.

| Condition | Method | Correct | Final cents | Valid reuse | Version time (µs) | Extra calls | Extra tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Unchanged | Selective | 1/1 | 330 | 1 | 11.21 | 2 | 904 |
| Unchanged | Restart | 1/1 | 330 | 0 | — | 3 | 1,586 |
| Unchanged | Verify | 1/1 | 330 | 0 | — | 1 | 561 |
| Price change | Selective | 1/1 | 350 | 0 | 6.49 | 3 | 1,539 |
| Price change | Restart | 1/1 | 350 | 0 | — | 3 | 1,559 |
| Price change | Verify | 0/1 | no order | 0 | — | 1 | 556 |
| Unrelated order | Selective | 1/1 | 330 | 1 | 5.42 | 2 | 883 |
| Unrelated order | Restart | 1/1 | 330 | 0 | — | 3 | 1,561 |
| Unrelated order | Verify | 1/1 | 330 | 0 | — | 1 | 577 |

All three methods preserved the other run's order. The price change invalidated the
researcher's recorded v2 source and selective recovery refreshed the quote. Always
verify retried the planner with the original researcher output and exhausted its retry
allowance. An additional regression test corrupts only the declared sources and confirms
selective recovery rejects the artifact even when the input snapshot and payload pass.

Each condition and method has one observation. Token counts come from provider
usage for the recorded calls. The CSV includes input and output tokens separately,
unrounded version-check timings and the run IDs. [Measurements](measurements.csv)

## Reproduction

From the repository root with the project environment active, choose a fresh output directory.

```bash
python scripts/run_version_recovery.py --backend tritonai --output artifacts/version-matrix-tritonai
```

The command writes measurements.csv and per-run manifests, summaries and traces.
External writer runs have their own directory and are excluded from focal inference cost.
Missing provider token usage is exported as an empty field.
