"""Compare a static-catalog and a shared-catalog Phase 2 suite, without inference.

Usage:
    python -m scripts.compare_phase2 --static results/suite-A --dynamic results/suite-B

Writes results/phase2-comparison.md, results/phase2-comparison.csv and SVG figures in
results/phase2-figures/. Both suites must be complete Phase 2 matrices over the same tasks.
"""

import argparse
import hashlib
import json
import math
import os
from html import escape
from pathlib import Path
from statistics import mean, median

from scripts.analyze_phase1 import csv_write, fraction, number, read_jsonl, table

CONDITIONS = ("static", "dynamic")
LABELS = {"static": "Static catalog", "dynamic": "Shared-catalog change"}
# Categorical slots 1 and 2 of the reference palette (validated all-pairs, light and dark).
COLORS = {"static": ("#257de0", "#338ced"), "dynamic": ("#f47230", "#e76624")}


def wilson(k, n, z=1.96):
    if not n:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def mcnemar(b, c):
    """Exact two-sided McNemar p-value on discordant counts b and c."""
    n = b + c
    if not n:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n
    return min(1.0, 2 * tail)


def percent(k, n):
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.1f}%, 95% CI {100 * lo:.0f}–{100 * hi:.0f}%)" if n else "N/A"


def p_text(p):
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def load(suite):
    manifest = json.loads((suite / "suite-manifest.json").read_text())
    rows = read_jsonl(suite / "results.jsonl")
    snapshot = suite / "source-snapshot.json"
    execution = suite / "execution.json"
    return dict(
        path=suite,
        manifest=manifest,
        rows=rows,
        faults=[r for r in rows if r["run_role"] == "fault"],
        tasks={t["id"]: t for t in json.loads((suite / "dataset.json").read_text())},
        dataset_sha=hashlib.sha256((suite / "dataset.json").read_bytes()).hexdigest(),
        source_sha=json.loads(snapshot.read_text())["source_sha256"]
        if snapshot.is_file()
        else None,
        execution=json.loads(execution.read_text()) if execution.is_file() else {},
    )


def validity(data):
    s, d = data["static"], data["dynamic"]
    checks = []

    def check(name, ok, detail):
        checks.append([name, "pass" if ok else "**FAIL**", detail])

    for c in CONDITIONS:
        m = data[c]["manifest"]
        check(
            f"{c} suite complete",
            m["status"] == "completed" and m["runs"] == m["planned_runs"] == len(data[c]["rows"]),
            f"status={m['status']}, runs={m['runs']}/{m['planned_runs']}",
        )
        http = sum(r.get("error_type") == "HTTPStatusError" for r in data[c]["rows"])
        check(f"{c} free of provider HTTP failures", http == 0, f"{http} workflows ended by HTTP")
    check(
        "catalog scenario matches label",
        not s["manifest"].get("shared_catalog_scenario")
        and bool(d["manifest"].get("shared_catalog_scenario")),
        f"static={s['manifest'].get('shared_catalog_scenario')!r}, "
        f"dynamic={d['manifest'].get('shared_catalog_scenario')!r}",
    )
    for key in ("backend", "model", "methods", "faults", "repeats"):
        value = s["manifest"][key]
        detail = (
            f"{len(value)} entries" if isinstance(value, list) and key == "faults" else str(value)
        )
        check(f"same {key}", value == d["manifest"][key], detail)
    limits = [
        {k: v for k, v in data[c]["manifest"]["limits"].items() if k != "task_file"}
        for c in CONDITIONS
    ]
    check("same limits", limits[0] == limits[1], str(limits[0]))
    check("same dataset", s["dataset_sha"] == d["dataset_sha"], s["dataset_sha"][:12])
    check(
        "same source snapshot",
        s["source_sha"] is not None and s["source_sha"] == d["source_sha"],
        f"{(s['source_sha'] or 'missing')[:12]} / {(d['source_sha'] or 'missing')[:12]}",
    )
    paces = [data[c]["execution"].get("seconds_per_model_call") for c in CONDITIONS]
    check("same API pacing", paces[0] == paces[1] and paces[0] is not None, str(paces))
    return checks


def cell(r):
    return (r["task_id"], r["fault_kind"], r["fault_stage"])


def per_method(data, methods):
    """One record per (condition, method) over all fault runs."""
    out = []
    for c in CONDITIONS:
        for m in methods:
            g = [r for r in data[c]["faults"] if r["method"] == m]
            k = sum(bool(r["final_correct"]) for r in g)
            lo, hi = wilson(k, len(g))
            known = [
                r["usage"]["known_input_tokens"] + r["usage"]["known_output_tokens"] for r in g
            ]
            out.append(
                dict(
                    condition=c,
                    method=m,
                    runs=len(g),
                    correct=k,
                    success_rate=k / len(g),
                    ci_low=lo,
                    ci_high=hi,
                    completed=sum(r["status"] == "completed" for r in g),
                    recovery_started=sum(bool(r.get("recovery_triggered")) for r in g),
                    mean_recomputed_stages=mean(r["recomputed_stages"] for r in g),
                    total_valid_retained=sum(r["retained_valid_artifacts"] for r in g),
                    reuse_checks=sum(r["reuse_checks"] for r in g),
                    version_mismatches=sum(r["reuse_version_mismatches"] for r in g),
                    mean_model_calls=mean(r["usage"]["model_calls"] for r in g),
                    mean_known_tokens=mean(known),
                    runs_missing_usage=sum(
                        r["usage"]["unknown_input_tokens_calls"]
                        + r["usage"]["unknown_output_tokens_calls"]
                        > 0
                        for r in g
                    ),
                    median_elapsed_seconds=median(r["elapsed_seconds"] for r in g),
                    http_failures=sum(r.get("error_type") == "HTTPStatusError" for r in g),
                )
            )
    return out


def paired(a_rows, b_rows):
    """Pair two run lists by task and fault schedule; return (n, both, a_only, b_only, neither)."""
    b_by = {cell(r): r for r in b_rows}
    pairs = [(a, b_by[cell(a)]) for a in a_rows if cell(a) in b_by]
    a_only = sum(a["final_correct"] and not b["final_correct"] for a, b in pairs)
    b_only = sum(b["final_correct"] and not a["final_correct"] for a, b in pairs)
    both = sum(a["final_correct"] and b["final_correct"] for a, b in pairs)
    return len(pairs), both, a_only, b_only, len(pairs) - both - a_only - b_only


# ---------------------------------------------------------------- SVG figures


def bar_path(x, y, w, h, r=4):
    """Bar anchored at the baseline with a rounded data end (top)."""
    if h <= 0:
        return ""
    r = min(r, w / 2, h)
    return (
        f"M{x:.1f},{y + h:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
        f"H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{y + h:.1f} Z"
    )


def grouped_bars(title, subtitle, groups, series, ymax, ticks, fmt, path, whiskers=None):
    """groups: category labels; series: {condition: [value per group]};
    whiskers: optional {condition: [(lo, hi) per group]}."""
    width, height = 720, 400
    left, right, top, bottom = 64, 24, 92, 56
    plot_w, plot_h = width - left - right, height - top - bottom
    band = plot_w / len(groups)
    bar_w = min(56, (band * 0.6 - 2) / len(series))

    def y(v):
        return top + plot_h * (1 - v / ymax)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}">',
        "<style>",
        ".viz{--surface:#ffffff;--text-1:#191919;--text-2:#666666;--grid:#e6e6e6;"
        + "".join(f"--{c}:{COLORS[c][0]};" for c in series)
        + "}",
        "@media (prefers-color-scheme: dark){.viz{--surface:#191919;--text-1:#efefef;"
        "--text-2:#9c9c9c;--grid:#333333;"
        + "".join(f"--{c}:{COLORS[c][1]};" for c in series)
        + "}}",
        "text{font-family:system-ui,-apple-system,'Segoe UI',sans-serif}",
        ".t{font-size:16px;font-weight:600;fill:var(--text-1)}",
        ".s,.ax{font-size:12px;fill:var(--text-2)}",
        ".v{font-size:11px;fill:var(--text-1)}",
        ".lg{font-size:12px;fill:var(--text-1)}",
        ".hit:hover+.bar{opacity:.8}",
        "</style>",
        '<g class="viz">',
        f'<rect width="{width}" height="{height}" fill="var(--surface)"/>',
        f'<text class="t" x="{left}" y="28">{escape(title)}</text>',
        f'<text class="s" x="{left}" y="48">{escape(subtitle)}</text>',
    ]
    lx = left
    for c in series:
        parts.append(f'<rect x="{lx}" y="62" width="12" height="12" rx="2" fill="var(--{c})"/>')
        parts.append(f'<text class="lg" x="{lx + 18}" y="72">{escape(LABELS[c])}</text>')
        lx += 18 + 8 * len(LABELS[c]) + 24
    for t in ticks:
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y(t):.1f}" y2="{y(t):.1f}" '
            f'stroke="var(--grid)" stroke-width="1"/>'
        )
        parts.append(
            f'<text class="ax" x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{fmt(t)}</text>'
        )
    for i, g in enumerate(groups):
        centre = left + band * (i + 0.5)
        parts.append(
            f'<text class="ax" x="{centre:.1f}" y="{top + plot_h + 22}" '
            f'text-anchor="middle">{escape(g)}</text>'
        )
        start = centre - (bar_w * len(series) + 2 * (len(series) - 1)) / 2
        for j, c in enumerate(series):
            v = series[c][i]
            if v is None:
                continue
            x = start + j * (bar_w + 2)
            tip = f"{LABELS[c]} · {g}: {fmt(v)}"
            label_y = y(v) - 6
            if whiskers:
                lo, hi = whiskers[c][i]
                tip += f" (95% CI {fmt(lo)}–{fmt(hi)})"
                label_y = y(hi) - 6
            parts.append(
                f'<rect class="hit" x="{x:.1f}" y="{top}" width="{bar_w:.1f}" height="{plot_h}" '
                f'fill="transparent"><title>{escape(tip)}</title></rect>'
            )
            parts.append(
                f'<path class="bar" d="{bar_path(x, y(v), bar_w, y(0) - y(v))}" '
                f'fill="var(--{c})"><title>{escape(tip)}</title></path>'
            )
            if whiskers:
                cx = x + bar_w / 2
                parts.append(
                    f'<path d="M{cx:.1f},{y(lo):.1f} V{y(hi):.1f} M{cx - 5:.1f},{y(lo):.1f} '
                    f'H{cx + 5:.1f} M{cx - 5:.1f},{y(hi):.1f} H{cx + 5:.1f}" '
                    f'stroke="var(--text-1)" stroke-width="1.5" fill="none"/>'
                )
            parts.append(
                f'<text class="v" x="{x + bar_w / 2:.1f}" y="{label_y:.1f}" '
                f'text-anchor="middle">{fmt(v)}</text>'
            )
    parts.append(
        f'<line x1="{left}" x2="{width - right}" y1="{y(0):.1f}" y2="{y(0):.1f}" '
        f'stroke="var(--text-2)" stroke-width="1"/>'
    )
    parts.append("</g></svg>")
    path.write_text("\n".join(parts) + "\n")


def nice_max(value):
    if value <= 0:
        return 1.0, [0, 1]
    step = 10 ** math.floor(math.log10(value))
    for m in (1, 2, 2.5, 5, 10):
        if value / (m * step) <= 5:
            step *= m
            break
    top = step * math.ceil(value * 1.15 / step)
    return top, [round(i * step, 6) for i in range(int(round(top / step)) + 1)]


# ---------------------------------------------------------------- report


def compare(static, dynamic, out_dir):
    data = {"static": load(static), "dynamic": load(dynamic)}
    methods = data["static"]["manifest"]["methods"]
    schedules = [(f["kind"], f["stage"]) for f in data["static"]["manifest"]["faults"]]
    checks = validity(data)
    records = per_method(data, methods)
    out_dir.mkdir(parents=True, exist_ok=True)
    figures = out_dir / "phase2-figures"
    figures.mkdir(exist_ok=True)
    csv_write(out_dir / "phase2-comparison.csv", records)

    def rec(c, m):
        return next(r for r in records if r["condition"] == c and r["method"] == m)

    def link(path):
        return os.path.relpath(path.resolve(), out_dir.resolve())

    report = []
    add = report.append
    s_m = data["static"]["manifest"]
    add("# Phase 2: static versus shared-catalog change")
    add(
        f"This report compares two complete Phase 2 suites run with {s_m['backend']} model "
        f"`{s_m['model']}` on {len(data['static']['tasks'])} tasks. Both suites use the same "
        "four methods, six fault schedules and two clean controls per task, with one draw per "
        "cell. In the static suite the catalog never changes. In the shared-catalog suite the "
        "first planner output raises the first item's price by one cent and increments its "
        "version. Model draws are independent between suites and methods, so differences "
        "include sampling variation."
    )
    add("## Validity checks")
    add(
        "A comparison between the suites is only attributable to the catalog event when every "
        "check below passes."
    )
    add(table(["Check", "Result", "Detail"], checks))
    failed = [c[0] for c in checks if c[1] != "pass"]
    if failed:
        add(f"**Interpret with care:** {len(failed)} check(s) failed: {', '.join(failed)}.")

    add("## Task success by method")
    add(
        "Success counts all 144 fault runs per method (24 tasks × 6 fault schedules), including "
        "workflow failures. Intervals are Wilson 95% intervals. Correct abstention on "
        "infeasible tasks counts as success."
    )
    add(
        table(
            ["Method", LABELS["static"], LABELS["dynamic"]],
            [
                [m, *[percent(rec(c, m)["correct"], rec(c, m)["runs"]) for c in CONDITIONS]]
                for m in methods
            ],
        )
    )
    for c in CONDITIONS:
        controls = [
            f"`{role}` {fraction(sum(bool(r['final_correct']) for r in g), len(g))}"
            for role in ("clean", "clean_verify")
            for g in [[r for r in data[c]["rows"] if r["run_role"] == role]]
        ]
        add(f"{LABELS[c]} controls: {', '.join(controls)}.")
    grouped_bars(
        "Task success on fault runs",
        "Share of 144 fault runs per method that finished correctly · whiskers: Wilson 95% CI",
        methods,
        {c: [rec(c, m)["success_rate"] for m in methods] for c in CONDITIONS},
        1.0,
        [0, 0.25, 0.5, 0.75, 1.0],
        lambda v: f"{100 * v:.0f}%",
        figures / "success-rate.svg",
        whiskers={
            c: [(rec(c, m)["ci_low"], rec(c, m)["ci_high"]) for m in methods] for c in CONDITIONS
        },
    )
    add(f"![Task success by method]({link(figures / 'success-rate.svg')})")

    add("### By fault schedule")
    add(
        table(
            ["Fault and stage", *[f"{m} ({c})" for m in methods for c in CONDITIONS]],
            [
                [
                    f"{k} @ {s}",
                    *[
                        fraction(sum(bool(r["final_correct"]) for r in g), len(g))
                        for m in methods
                        for c in CONDITIONS
                        for g in [
                            [
                                r
                                for r in data[c]["faults"]
                                if (r["fault_kind"], r["fault_stage"], r["method"]) == (k, s, m)
                            ]
                        ]
                    ],
                ]
                for k, s in schedules
            ],
        )
    )

    add("## Paired comparisons")
    add(
        "Pairs match runs on task and fault schedule. The p-value is an exact two-sided "
        "McNemar test on the discordant pairs. With 144 pairs and independent model draws, a "
        "non-significant result does not show that two methods are equivalent."
    )
    pair_rows = []
    for c in CONDITIONS:
        f = data[c]["faults"]
        n, both, a_only, b_only, neither = paired(
            [r for r in f if r["method"] == "selective_recovery"],
            [r for r in f if r["method"] == "full_restart"],
        )
        pair_rows.append(
            [
                f"selective vs restart ({c})",
                n,
                both,
                a_only,
                b_only,
                neither,
                p_text(mcnemar(a_only, b_only)),
            ]
        )
    for m in methods:
        n, both, a_only, b_only, neither = paired(
            [r for r in data["static"]["faults"] if r["method"] == m],
            [r for r in data["dynamic"]["faults"] if r["method"] == m],
        )
        pair_rows.append(
            [
                f"{m}: static vs dynamic",
                n,
                both,
                a_only,
                b_only,
                neither,
                p_text(mcnemar(a_only, b_only)),
            ]
        )
    add(
        table(
            [
                "Comparison",
                "Pairs",
                "Both correct",
                "First only",
                "Second only",
                "Neither",
                "McNemar p",
            ],
            pair_rows,
        )
    )

    add("## Reuse and recomputation")
    add(
        "Recomputed stages and retained artifacts are summed over the 144 fault runs per method. "
        "A version mismatch means a candidate artifact's recorded source version differed from "
        "the current catalog, so selective recovery reran it instead of reusing it."
    )
    add(
        table(
            [
                "Method",
                "Condition",
                "Recovery started",
                "Mean recomputed stages",
                "Valid retained",
                "Reuse checks",
                "Version mismatches",
            ],
            [
                [
                    m,
                    c,
                    r["recovery_started"],
                    number(r["mean_recomputed_stages"]),
                    r["total_valid_retained"],
                    r["reuse_checks"],
                    r["version_mismatches"],
                ]
                for m in ("full_restart", "selective_recovery")
                for c in CONDITIONS
                for r in [rec(c, m)]
            ],
        )
    )
    recovery_methods = ["full_restart", "selective_recovery"]
    top, ticks = nice_max(
        max(rec(c, m)["mean_recomputed_stages"] for c in CONDITIONS for m in recovery_methods)
    )
    grouped_bars(
        "Recomputed stages per fault run",
        "Mean stages rerun during recovery, over 144 fault runs per method",
        recovery_methods,
        {c: [rec(c, m)["mean_recomputed_stages"] for m in recovery_methods] for c in CONDITIONS},
        top,
        ticks,
        lambda v: f"{v:.2f}",
        figures / "recomputed-stages.svg",
    )
    add(f"![Recomputed stages]({link(figures / 'recomputed-stages.svg')})")
    for c in CONDITIONS:
        planner = [
            r
            for r in data[c]["faults"]
            if r["method"] == "selective_recovery" and r["fault_stage"] == "planner"
        ]
        if planner:
            add(
                f"{LABELS[c]}: selective recovery on planner faults retained "
                f"{sum(r['retained_valid_artifacts'] for r in planner)} valid artifact(s) over "
                f"{len(planner)} runs and recomputed "
                f"{number(mean(r['recomputed_stages'] for r in planner))} stages on average."
            )

    add("## Cost and latency")
    add(
        "Model calls and known tokens are per fault run. Known tokens are a lower bound when "
        "provider usage is missing. Latency excludes the pacing wait between workflows."
    )
    add(
        table(
            [
                "Method",
                "Condition",
                "Mean calls",
                "Mean known tokens",
                "Runs missing usage",
                "Median total s",
            ],
            [
                [
                    m,
                    c,
                    number(r["mean_model_calls"], 2),
                    number(r["mean_known_tokens"], 0),
                    r["runs_missing_usage"],
                    number(r["median_elapsed_seconds"]),
                ]
                for m in methods
                for c in CONDITIONS
                for r in [rec(c, m)]
            ],
        )
    )
    top, ticks = nice_max(max(r["mean_model_calls"] for r in records))
    grouped_bars(
        "Model calls per fault run",
        "Mean generation calls per workflow, including recovery and verification retries",
        methods,
        {c: [rec(c, m)["mean_model_calls"] for m in methods] for c in CONDITIONS},
        top,
        ticks,
        lambda v: f"{v:.2f}" if v % 1 else f"{v:.0f}",
        figures / "model-calls.svg",
    )
    add(f"![Model calls per fault run]({link(figures / 'model-calls.svg')})")

    add("## Data and reproduction")
    for c in CONDITIONS:
        p = data[c]["path"]
        add(
            f"{LABELS[c]}: [manifest]({link(p / 'suite-manifest.json')}) · "
            f"[per-run results]({link(p / 'results.jsonl')}) · "
            f"[execution]({link(p / 'execution.json')})"
        )
    add(
        f"[Per-method metrics]({link(out_dir / 'phase2-comparison.csv')}). Regenerate offline "
        f"with `python -m scripts.compare_phase2 --static {static} --dynamic {dynamic}`."
    )
    (out_dir / "phase2-comparison.md").write_text("\n\n".join(report) + "\n")
    return checks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--static", type=Path, required=True)
    parser.add_argument("--dynamic", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("results"))
    args = parser.parse_args()
    checks = compare(args.static, args.dynamic, args.output)
    for name, result, detail in checks:
        print(f"{result:>10}  {name}: {detail}")
