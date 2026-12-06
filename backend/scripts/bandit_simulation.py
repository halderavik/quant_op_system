"""Simulate rule choice: Footprint Thompson sampling against the current method and baselines.

Runs every policy in ``app.learning.simulation.POLICIES`` on every regime for a
number of seeds (no model calls, no database), then writes to ``--out``:

* ``results.json``: one record per regime, policy, and seed;
* ``summary.json``: means with 95% intervals, and differences paired by seed;
* ``sim_*.tex``: tables that ``docs/learning/learning_maths.tex`` inputs;
* ``fig_*.pdf``: the figures the paper includes;
* ``runtime.json``: time per decision of the production functions.

Usage (from ``backend``)::

    uv run python scripts/bandit_simulation.py
    uv run python scripts/bandit_simulation.py --seeds 4 --horizon 1000 --out /tmp/sim
    uv run python scripts/bandit_simulation.py --long --seeds 10 --horizon 20000
"""

import argparse
import json
import math
import os
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.learning import footprint as fp  # noqa: E402
from app.learning import simulation as sim  # noqa: E402

OURS = "FTS"
BASELINE = "Current TS"
CURVE_POLICIES = ("FTS", "Current TS", "LinTS", "UCB1")
DEFAULT_OUT = BACKEND.parent / "docs" / "learning" / "simulation"


def _job(args: tuple[str, str, int, int]) -> dict[str, Any]:
    regime_name, policy, seed, horizon = args
    regime = sim.regimes(horizon)[regime_name]
    return sim.run(regime, policy, seed)


def run_all(
    names: list[str],
    seeds: int,
    horizon: int,
    jobs: int,
    policies: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    tasks = [
        (name, policy, seed, horizon)
        for name in names
        for policy in policies or tuple(sim.POLICIES)
        for seed in range(seeds)
    ]
    started = time.perf_counter()
    results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for index, record in enumerate(pool.map(_job, tasks, chunksize=1), start=1):
            results.append(record)
            if index % 25 == 0 or index == len(tasks):
                print(
                    f"{index}/{len(tasks)} runs, {time.perf_counter() - started:.0f}s", flush=True
                )
    return results


# ------------------------------------------------------------------ summaries


def _by(results: list[dict[str, Any]], regime: str, policy: str) -> list[dict[str, Any]]:
    return sorted(
        (row for row in results if row["regime"] == regime and row["policy"] == policy),
        key=lambda row: row["seed"],
    )


def summarize(results: list[dict[str, Any]], names: list[str]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for name in names:
        ours = {row["seed"]: row for row in _by(results, name, OURS)}
        current = {row["seed"]: row for row in _by(results, name, BASELINE)}
        block: dict[str, Any] = {}
        for policy in sim.POLICIES:
            rows = _by(results, name, policy)
            harmful = sum(row["harmful"] for row in rows)
            retired = sum(row["harmful_retired"] for row in rows)
            times = [value for row in rows for value in row["time_to_retire"]]
            block[policy] = {
                "regret": sim.summarize([row["regret"] for row in rows]),
                "mean_cost": sim.summarize([row["mean_cost"] for row in rows]),
                "regret_vs_fts": sim.summarize(
                    [row["regret"] - ours[row["seed"]]["regret"] for row in rows]
                ),
                "regret_ratio_to_current": sim.summarize(
                    [row["regret"] / current[row["seed"]]["regret"] for row in rows]
                ),
                "harmful_retired_share": retired / harmful if harmful else math.nan,
                "retired_share_by_seed": sim.summarize(
                    [row["harmful_retired"] / max(row["harmful"], 1) for row in rows]
                ),
                "median_drafts_to_retire": statistics.median(times) if times else None,
                "false_retired": sim.summarize([row["false_retired"] for row in rows]),
                "decide_us_per_rule": sim.summarize([row["decide_us_per_rule"] for row in rows]),
                "curve": [
                    statistics.fmean(row["curve"][index] for row in rows)
                    for index in range(min(len(row["curve"]) for row in rows))
                ],
                "seeds": len(rows),
            }
        summary[name] = block
    return summary


def runtime_benchmark(calls: int = 20000, repeats: int = 5) -> dict[str, float]:
    """Microseconds per call of the production functions on the same rule records."""
    import random

    from app.learning import bandits

    rng = random.Random(7)
    current_stats = []
    fts_stats = []
    for _ in range(200):
        n_with, n_without = rng.randint(5, 60), rng.randint(5, 60)
        cost_with, cost_without = rng.uniform(0, 0.3), rng.uniform(0, 0.3)
        current_stats.append(
            {
                "observed_with": n_with,
                "cost_with": cost_with,
                "observed_without": n_without,
                "cost_without": cost_without,
            }
        )
        stats = fp.empty_stats()
        for _ in range(n_with):
            value = max(0.0, rng.gauss(cost_with, 0.1))
            fp.add_draft(stats, True, value * 0.4, value * 0.6)
        for _ in range(n_without):
            value = max(0.0, rng.gauss(cost_without, 0.1))
            fp.add_draft(stats, False, value * 0.4, value * 0.6)
        stats["blame"] = rng.randint(0, 2)
        fts_stats.append(stats)

    def clock(function: Any, records: list[Any], count: int) -> float:
        best = math.inf
        for _ in range(repeats):
            started = time.perf_counter()
            for index in range(count):
                function(records[index % len(records)])
            best = min(best, (time.perf_counter() - started) / count)
        return best * 1e6

    return {
        "current_keep_rule_us": clock(bandits.keep_rule, current_stats, calls),
        "fts_keep_rule_us": clock(lambda stats: fp.keep_rule(stats, rng=rng), fts_stats, calls),
        "current_prob_worse_us": clock(bandits.prob_worse, current_stats, calls // 20),
        "fts_prob_harm_us": clock(fp.prob_harm, fts_stats, calls // 20),
    }


# ------------------------------------------------------------------ outputs


def _cell(stat: dict[str, float], digits: int = 1) -> str:
    if stat["mean"] is None or math.isnan(stat["mean"]):
        return "--"
    if math.isnan(stat["ci"]):
        return f"{stat['mean']:.{digits}f}"
    return f"{stat['mean']:.{digits}f} $\\pm$ {stat['ci']:.{digits}f}"


def _tex_id(name: str) -> str:
    return name.replace("_", "\\_")


def _tex_text(text: str) -> str:
    return text.replace("%", "\\%")


def _tex_name(name: str) -> str:
    return name.replace("eps-greedy", "$\\varepsilon$-greedy")


def write_tables(summary: dict[str, Any], regimes: dict[str, sim.Regime], out: Path) -> None:
    policies = list(sim.POLICIES)
    names = list(summary)
    # Regret table: one row per regime, one column per policy.
    lines = [
        "\\begin{tabular}{l" + "r" * len(policies) + "}",
        "\\hline",
        "Regime & " + " & ".join(_tex_name(policy) for policy in policies) + "\\\\",
        "\\hline",
    ]
    for name in names:
        cells = [f"{summary[name][policy]['regret']['mean']:.0f}" for policy in policies]
        best = min(policies, key=lambda policy: summary[name][policy]["regret"]["mean"])
        cells[policies.index(best)] = f"\\textbf{{{cells[policies.index(best)]}}}"
        lines.append(f"\\code{{{_tex_id(name)}}} & " + " & ".join(cells) + "\\\\")
    lines += ["\\hline", "\\end{tabular}"]
    (out / "sim_regret.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Paired comparison with the current method and FTS, with intervals.
    lines = [
        "\\begin{tabular}{lrrrr}",
        "\\hline",
        "Regime & FTS regret & Current TS regret & Ratio FTS/current & Best other (ratio)\\\\",
        "\\hline",
    ]
    for name in names:
        block = summary[name]
        others = [
            policy for policy in policies if not policy.startswith("FTS") and policy != BASELINE
        ]
        best = min(others, key=lambda policy: block[policy]["regret"]["mean"])
        lines.append(
            f"\\code{{{_tex_id(name)}}} & {_cell(block[OURS]['regret'], 0)} & "
            f"{_cell(block[BASELINE]['regret'], 0)} & "
            f"{_cell(block[OURS]['regret_ratio_to_current'], 2)} & "
            f"{_tex_name(best)} ({_cell(block[best]['regret_ratio_to_current'], 2)})\\\\"
        )
    lines += ["\\hline", "\\end{tabular}"]
    (out / "sim_paired.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Mean correction cost per draft.
    lines = [
        "\\begin{tabular}{l" + "r" * len(policies) + "}",
        "\\hline",
        "Regime & " + " & ".join(_tex_name(policy) for policy in policies) + "\\\\",
        "\\hline",
    ]
    for name in names:
        cells = [f"{summary[name][policy]['mean_cost']['mean']:.4f}" for policy in policies]
        lines.append(f"\\code{{{_tex_id(name)}}} & " + " & ".join(cells) + "\\\\")
    lines += ["\\hline", "\\end{tabular}"]
    (out / "sim_cost.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Retirement: share of harmful rules retired, drafts to retirement, false retirements.
    lines = [
        "\\begin{tabular}{llrrr}",
        "\\hline",
        "Regime & Policy & Harmful retired & Median drafts to retire & Helpful/neutral retired per run\\\\",
        "\\hline",
    ]
    for name in names:
        for policy in (OURS, "FTS whole cost", BASELINE, "LinTS"):
            row = summary[name][policy]
            median = row["median_drafts_to_retire"]
            drafts = f"{median:.0f}" if median is not None else "--"
            lines.append(
                f"\\code{{{_tex_id(name)}}} & {_tex_name(policy)} & "
                f"{100 * row['harmful_retired_share']:.0f}\\% & {drafts} & "
                f"{_cell(row['false_retired'], 2)}\\\\"
            )
        lines.append("\\hline")
    lines += ["\\end{tabular}"]
    (out / "sim_retire.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Regimes.
    lines = [
        "\\begin{tabularx}{\\textwidth}{lYrrrr}",
        "\\hline",
        "Regime & Setting & Reviewed & Rated & $\\bar c$ & sd\\\\",
        "\\hline",
    ]
    for name in names:
        regime = regimes[name]
        shape = sim.profile(sim.regimes(20000)[name], show_share=0.0)
        lines.append(
            f"\\code{{{_tex_id(name)}}} & {_tex_text(regime.label)} & {regime.obs_rate:.2f} & "
            f"{regime.rating_rate:.2f} & {shape['mean']:.3f} & {shape['sd']:.3f}\\\\"
        )
    lines += ["\\hline", "\\end{tabularx}"]
    (out / "sim_regimes.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_runtime_table(summary: dict[str, Any], runtime: dict[str, float], out: Path) -> None:
    block = summary.get("active") or next(iter(summary.values()))
    lines = [
        "\\begin{tabular}{lrr}",
        "\\hline",
        "Policy & $\\mu$s per rule decision (simulation) & 95\\% interval\\\\",
        "\\hline",
    ]
    for policy, row in block.items():
        stat = row["decide_us_per_rule"]
        lines.append(f"{_tex_name(policy)} & {stat['mean']:.1f} & $\\pm$ {stat['ci']:.1f}\\\\")
    lines += [
        "\\hline",
        f"Production \\code{{bandits.keep\\_rule}} & {runtime['current_keep_rule_us']:.1f} & \\\\",
        f"\\code{{footprint.keep\\_rule}} & {runtime['fts_keep_rule_us']:.1f} & \\\\",
        f"Production \\code{{bandits.prob\\_worse}} & {runtime['current_prob_worse_us']:.0f} & \\\\",
        f"\\code{{footprint.prob\\_harm}} & {runtime['fts_prob_harm_us']:.1f} & \\\\",
        "\\hline",
        "\\end{tabular}",
    ]
    (out / "sim_runtime.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


# Reference palette (dataviz skill): categorical slots in fixed order, text inks.
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600")
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"


def write_figures(summary: dict[str, Any], horizon: int, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 9,
            "axes.edgecolor": MUTED,
            "axes.labelcolor": TEXT,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )
    # Regret relative to the current method, per regime: one dot per policy with its interval.
    names = list(summary)
    policies = [policy for policy in sim.POLICIES if policy != BASELINE]
    columns = min(4, len(names))
    rows = math.ceil(len(names) / columns)
    fig, grid = plt.subplots(rows, columns, figsize=(6.6, 2.5 * rows), sharey=True, squeeze=False)
    axes = [axis for row_axes in grid for axis in row_axes]
    for spare in axes[len(names) :]:
        spare.set_visible(False)
    axes = axes[: len(names)]
    for axis, name in zip(axes, names, strict=True):
        for row, policy in enumerate(policies):
            stat = summary[name][policy]["regret_ratio_to_current"]
            ours = policy.startswith("FTS")
            color = SERIES[0] if ours else MUTED
            axis.errorbar(
                stat["mean"],
                row,
                xerr=stat["ci"],
                fmt="o",
                color=color,
                markersize=4.5,
                elinewidth=1.4,
                capsize=0,
            )
        axis.axvline(1.0, color=TEXT, linewidth=0.8)
        axis.set_title(name, fontsize=8, color=TEXT)
        axis.grid(axis="x", color=GRID, linewidth=0.6)
        axis.set_axisbelow(True)
        axis.tick_params(axis="y", length=0, labelsize=7)
        axis.tick_params(axis="x", labelsize=7)
    for row_axes in grid:
        row_axes[0].set_yticks(range(len(policies)))
        row_axes[0].set_yticklabels(policies)
    axes[0].invert_yaxis()
    fig.supxlabel(
        "Regret relative to current Thompson sampling (1 = same; left is better)", fontsize=8
    )
    fig.tight_layout()
    fig.savefig(out / "fig_regret_ratio.pdf")
    plt.close(fig)

    # Cumulative regret over drafts in the "active" regime, four policies, direct labels.
    block = summary.get("active") or summary[names[0]]
    fig, axis = plt.subplots(figsize=(6.2, 3.2))
    for color, policy in zip(SERIES, CURVE_POLICIES, strict=True):
        curve = block[policy]["curve"]
        steps = [horizon * (index + 1) / len(curve) for index in range(len(curve))]
        axis.plot(steps, curve, color=color, linewidth=2)
        axis.annotate(
            policy,
            (steps[-1], curve[-1]),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
            color=TEXT,
        )
    axis.set_xlabel("Drafts")
    axis.set_ylabel("Cumulative regret (extra correction cost)")
    axis.grid(axis="y", color=GRID, linewidth=0.6)
    axis.set_xlim(0, horizon * 1.18)
    axis.legend(CURVE_POLICIES, frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(out / "fig_regret_curve.pdf")
    plt.close(fig)


LONG_POLICIES = ("FTS", "FTS whole cost", "Current TS", "LinTS")
LONG_REGIMES = ("active", "leakage")


def long_study(seeds: int, horizon: int, jobs: int, out: Path) -> dict[str, Any]:
    """A few policies over a long horizon: the asymptotic slope, and whether the
    leakage check catches side-effect rules given enough drafts."""
    results = run_all(list(LONG_REGIMES), seeds, horizon, jobs, LONG_POLICIES)
    summary: dict[str, Any] = {}
    for name in LONG_REGIMES:
        current = {row["seed"]: row for row in _by(results, name, BASELINE)}
        summary[name] = {}
        for policy in LONG_POLICIES:
            rows = _by(results, name, policy)
            harmful = sum(row["harmful"] for row in rows)
            summary[name][policy] = {
                "regret": sim.summarize([row["regret"] for row in rows]),
                "ratio": sim.summarize(
                    [row["regret"] / current[row["seed"]]["regret"] for row in rows]
                ),
                "late_ratio": sim.summarize(
                    [
                        (row["curve"][-1] - row["curve"][len(row["curve"]) // 2 - 1])
                        / (
                            current[row["seed"]]["curve"][-1]
                            - current[row["seed"]]["curve"][len(row["curve"]) // 2 - 1]
                        )
                        for row in rows
                    ]
                ),
                "retired_share": sum(row["harmful_retired"] for row in rows) / max(harmful, 1),
                "false_retired": sim.summarize([row["false_retired"] for row in rows]),
                "curve": [
                    statistics.fmean(row["curve"][index] for row in rows)
                    for index in range(len(rows[0]["curve"]))
                ],
            }
    (out / "long.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    lines = [
        "\\begin{tabular}{llrrrrr}",
        "\\hline",
        "Regime & Policy & Regret & Ratio to current & Ratio, second half & Harmful retired "
        "& Wrongly retired\\\\",
        "\\hline",
    ]
    for name in LONG_REGIMES:
        for policy in LONG_POLICIES:
            row = summary[name][policy]
            lines.append(
                f"\\code{{{_tex_id(name)}}} & {policy} & {_cell(row['regret'], 0)} & "
                f"{_cell(row['ratio'], 2)} & {_cell(row['late_ratio'], 2)} & "
                f"{100 * row['retired_share']:.0f}\\% & {_cell(row['false_retired'], 2)}\\\\"
            )
        lines.append("\\hline")
    lines.append("\\end{tabular}")
    (out / "sim_long.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, len(LONG_REGIMES), figsize=(6.6, 3.0), sharey=False)
    for axis, name in zip(axes, LONG_REGIMES, strict=True):
        for color, policy in zip(SERIES, LONG_POLICIES, strict=True):
            curve = summary[name][policy]["curve"]
            steps = [horizon * (index + 1) / len(curve) for index in range(len(curve))]
            axis.plot(steps, curve, color=color, linewidth=2, label=policy)
        axis.set_title(name, fontsize=8.5, color=TEXT)
        axis.set_xlabel("Drafts", fontsize=8.5)
        axis.grid(axis="y", color=GRID, linewidth=0.6)
        axis.spines[["top", "right"]].set_visible(False)
        axis.tick_params(labelsize=8, colors=MUTED)
    axes[0].set_ylabel("Cumulative regret", fontsize=8.5)
    axes[0].legend(frameon=False, fontsize=7.5, loc="upper left")
    fig.tight_layout()
    fig.savefig(out / "fig_long.pdf")
    plt.close(fig)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--horizon", type=int, default=4000)
    parser.add_argument("--regimes", default="all", help="Comma-separated names, or all")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--long",
        action="store_true",
        help="Only the long-horizon study (a few policies, --horizon drafts, --seeds seeds)",
    )
    args = parser.parse_args()
    if args.long:
        args.out.mkdir(parents=True, exist_ok=True)
        summary = long_study(args.seeds, args.horizon, args.jobs, args.out)
        for name, block in summary.items():
            for policy, row in block.items():
                print(
                    f"{name:8s} {policy:16s} regret {_cell(row['regret'], 0):>16s}"
                    f"  ratio {_cell(row['ratio'], 2):>14s}"
                    f"  second half {_cell(row['late_ratio'], 2):>14s}"
                    f"  retired {100 * row['retired_share']:3.0f}%"
                )
        return
    all_regimes = sim.regimes(args.horizon)
    names = list(all_regimes) if args.regimes == "all" else args.regimes.split(",")
    args.out.mkdir(parents=True, exist_ok=True)

    results = run_all(names, args.seeds, args.horizon, args.jobs)
    summary = summarize(results, names)
    runtime = runtime_benchmark()
    (args.out / "results.json").write_text(json.dumps(results), encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    (args.out / "runtime.json").write_text(json.dumps(runtime, indent=1), encoding="utf-8")
    write_tables(summary, all_regimes, args.out)
    write_runtime_table(summary, runtime, args.out)
    write_figures(summary, args.horizon, args.out)
    for name in names:
        block = summary[name]
        print(name)
        for policy, row in sorted(block.items(), key=lambda item: item[1]["regret"]["mean"]):
            print(
                f"  {policy:16s} regret {_cell(row['regret'], 1):>22s}"
                f"  ratio {_cell(row['regret_ratio_to_current'], 2):>16s}"
                f"  retired {100 * row['harmful_retired_share']:4.0f}%"
                f"  false {row['false_retired']['mean']:.2f}"
            )
    print(json.dumps(runtime, indent=1))


if __name__ == "__main__":
    main()
