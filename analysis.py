"""Paired statistical analysis for Monte Carlo airline recovery experiments."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats


def paired_strategy_comparison(
    results_df: pd.DataFrame,
    metric: str = "total_delay_minutes",
    baseline: str = "none",
    alpha: float = 0.05,
) -> pd.DataFrame:
    """Compare every recovery strategy against a baseline using paired simulation seeds.

    Returns a DataFrame with mean, std, 95% CI, mean difference vs baseline,
    percent reduction, paired t-test p-value, Wilcoxon signed-rank p-value,
    and statistical significance flag.
    """
    required = {"recovery_strategy", "simulation_num", metric}
    if results_df.empty or not required.issubset(results_df.columns):
        return pd.DataFrame()

    strategies = list(results_df["recovery_strategy"].unique())
    if baseline not in strategies:
        baseline = strategies[0]

    base_series = (
        results_df[results_df["recovery_strategy"] == baseline]
        .set_index("simulation_num")[metric]
        .sort_index()
    )

    rows = []
    for strategy in strategies:
        strat_series = (
            results_df[results_df["recovery_strategy"] == strategy]
            .set_index("simulation_num")[metric]
            .sort_index()
        )
        n = len(strat_series)
        mean_val = float(strat_series.mean())
        std_val = float(strat_series.std(ddof=1)) if n > 1 else 0.0
        if n > 1 and std_val > 0:
            t_crit = float(stats.t.ppf(1 - alpha / 2, df=n - 1))
            ci_half = t_crit * std_val / np.sqrt(n)
        else:
            ci_half = 0.0

        common_idx = base_series.index.intersection(strat_series.index)
        if strategy == baseline or len(common_idx) < 2:
            diff_mean = 0.0 if strategy == baseline else float(
                (strat_series.reindex(common_idx) - base_series.reindex(common_idx)).mean()
            ) if len(common_idx) else 0.0
            pct_change = 0.0
            t_pval = 1.0 if strategy == baseline else np.nan
            w_pval = 1.0 if strategy == baseline else np.nan
            cohens_d = 0.0
        else:
            a = strat_series.loc[common_idx].to_numpy(dtype=float)
            b = base_series.loc[common_idx].to_numpy(dtype=float)
            diffs = a - b
            diff_mean = float(diffs.mean())
            base_mean = float(b.mean())
            pct_change = (diff_mean / base_mean * 100.0) if base_mean else 0.0

            diff_std = float(diffs.std(ddof=1))
            if diff_std == 0.0:
                t_pval = 1.0 if diff_mean == 0.0 else 0.0
                w_pval = t_pval
                cohens_d = 0.0
            else:
                t_res = stats.ttest_rel(a, b)
                t_pval = float(t_res.pvalue)
                try:
                    w_res = stats.wilcoxon(a, b)
                    w_pval = float(w_res.pvalue)
                except ValueError:
                    w_pval = np.nan
                cohens_d = diff_mean / diff_std

        rows.append(
            {
                "recovery_strategy": strategy,
                "n_runs": int(n),
                "mean": round(mean_val, 2),
                "std": round(std_val, 2),
                "ci_95_low": round(mean_val - ci_half, 2),
                "ci_95_high": round(mean_val + ci_half, 2),
                "diff_vs_baseline": round(diff_mean, 2),
                "pct_change_vs_baseline": round(pct_change, 2),
                "paired_t_pvalue": round(t_pval, 6) if pd.notna(t_pval) else np.nan,
                "wilcoxon_pvalue": round(w_pval, 6) if pd.notna(w_pval) else np.nan,
                "cohens_d": round(cohens_d, 3),
                "significant_0_05": bool(pd.notna(t_pval) and t_pval < alpha),
            }
        )

    out = pd.DataFrame(rows).sort_values("mean", ascending=True).reset_index(drop=True)
    return out
