"""
Local Analytics Engine for EduViz Insight Studio.

Computes data-driven trend insights and moving-average education text
entirely from the DataFrame — no AI API required.  This ensures the
right-hand panel is always populated instantly, even without an OpenAI key.

Public API
----------
build_insight_report(df, recommendation, ma_window) -> InsightReport
    Returns a structured report with trend analysis, MA education text,
    percentage-difference stats, and a download-ready Markdown string.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from eduviz.schema_analyzer import ChartRecommendation, ChartType


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class SeriesTrend:
    """Trend analysis for one numeric column."""
    column: str
    first_value: float
    last_value: float
    min_value: float
    max_value: float
    mean_value: float
    std_value: float
    pct_change_overall: float       # % change first → last
    ma_vs_raw_pct_diff: float       # mean |raw − MA| / mean |raw| × 100
    direction: str                  # "upward", "downward", "fluctuating", "flat"
    volatility: str                 # "low", "moderate", "high"
    n_points: int


@dataclass
class InsightReport:
    """Full structured report for one rendering pass."""
    chart_type: str
    ma_window: int
    dataset_rows: int
    dataset_cols: int
    datetime_col: Optional[str]
    series_trends: list[SeriesTrend]
    markdown: str = field(default="", repr=False)   # full downloadable text


# ---------------------------------------------------------------------------
# Core engine
# ---------------------------------------------------------------------------

def build_insight_report(
    df: pd.DataFrame,
    recommendation: ChartRecommendation,
    ma_window: int = 7,
) -> InsightReport:
    """
    Compute trend insights and build the full Markdown report.

    Works for all chart types; for non-timeseries types the trend section
    adapts its language accordingly.

    Args:
        df:             Cleaned DataFrame.
        recommendation: Schema recommendation.
        ma_window:      Current moving-average window size.

    Returns:
        InsightReport with all computed fields and a ``markdown`` string.
    """
    chart_type = recommendation.chart_type.value
    datetime_col = recommendation.datetime_cols[0] if recommendation.datetime_cols else None
    numeric_cols = recommendation.numeric_cols

    # Build per-series trends
    trends: list[SeriesTrend] = []
    for col in numeric_cols[:6]:       # cap at 6 series to keep report readable
        series = df[col].dropna()
        if len(series) < 2:
            continue
        trends.append(_analyse_series(col, series, ma_window))

    report = InsightReport(
        chart_type=chart_type,
        ma_window=ma_window,
        dataset_rows=len(df),
        dataset_cols=len(df.columns),
        datetime_col=datetime_col,
        series_trends=trends,
    )
    report.markdown = _build_markdown(report, df, recommendation)
    return report


# ---------------------------------------------------------------------------
# Series analysis
# ---------------------------------------------------------------------------

def _analyse_series(col: str, series: pd.Series, ma_window: int) -> SeriesTrend:
    vals = series.reset_index(drop=True)
    n = len(vals)

    first = float(vals.iloc[0])
    last = float(vals.iloc[-1])
    mn = float(vals.min())
    mx = float(vals.max())
    mean = float(vals.mean())
    std = float(vals.std())

    # Overall percentage change
    if first != 0:
        pct_change = (last - first) / abs(first) * 100.0
    else:
        pct_change = 0.0

    # MA vs raw divergence
    ma = vals.rolling(ma_window, min_periods=1).mean()
    abs_raw = vals.abs()
    mean_abs_raw = float(abs_raw.mean()) if float(abs_raw.mean()) != 0 else 1.0
    ma_diff_pct = float((vals - ma).abs().mean() / mean_abs_raw * 100.0)

    # Direction
    direction = _classify_direction(vals, pct_change)

    # Volatility: CV (coefficient of variation) relative to |mean|
    cv = (std / abs(mean) * 100.0) if mean != 0 else 0.0
    if cv < 5:
        volatility = "low"
    elif cv < 20:
        volatility = "moderate"
    else:
        volatility = "high"

    return SeriesTrend(
        column=col,
        first_value=first,
        last_value=last,
        min_value=mn,
        max_value=mx,
        mean_value=mean,
        std_value=std,
        pct_change_overall=pct_change,
        ma_vs_raw_pct_diff=ma_diff_pct,
        direction=direction,
        volatility=volatility,
        n_points=n,
    )


def _classify_direction(vals: pd.Series, pct_change: float) -> str:
    """Classify trend direction using linear regression slope + pct change."""
    n = len(vals)
    if n < 3:
        return "flat"

    x = np.arange(n, dtype=float)
    # Simple OLS slope normalised by data range
    slope = float(np.polyfit(x, vals.values.astype(float), 1)[0])
    data_range = float(vals.max() - vals.min())
    if data_range == 0:
        return "flat"

    normalised_slope = slope * n / data_range   # slope per full series, as fraction of range

    if abs(pct_change) < 2 and abs(normalised_slope) < 0.05:
        return "flat"
    if normalised_slope > 0.05 and pct_change > 2:
        return "upward"
    if normalised_slope < -0.05 and pct_change < -2:
        return "downward"
    return "fluctuating"


# ---------------------------------------------------------------------------
# Markdown builder
# ---------------------------------------------------------------------------

_DIRECTION_EMOJI = {
    "upward": "📈",
    "downward": "📉",
    "fluctuating": "〰️",
    "flat": "➡️",
}

_DIRECTION_LABEL = {
    "upward": "trending **upward**",
    "downward": "trending **downward**",
    "fluctuating": "**fluctuating** (no clear trend)",
    "flat": "relatively **flat**",
}


def _fmt(v: float, decimals: int = 2) -> str:
    """Format a float, suppressing very small values."""
    if abs(v) < 0.001:
        return "≈ 0"
    return f"{v:,.{decimals}f}"


def _build_markdown(
    report: InsightReport,
    df: pd.DataFrame,
    recommendation: ChartRecommendation,
) -> str:
    lines: list[str] = []
    w = report.ma_window
    chart_label = report.chart_type.replace("_", " ").title()
    date_info = f" over **{report.datetime_col}**" if report.datetime_col else ""

    # ── Header ────────────────────────────────────────────────────────
    lines += [
        "# 📊 AI Analytics & Insights",
        "",
        f"**Chart type:** {chart_label}  "
        f"**Dataset:** {report.dataset_rows:,} rows × {report.dataset_cols} columns  "
        f"**MA window:** {w}",
        "",
        "---",
        "",
    ]

    # ── Current Trend Insights ────────────────────────────────────────
    lines += [
        "### 📈 Current Trend Insights",
        "",
    ]

    if not report.series_trends:
        lines += [
            "No numeric series detected — the dataset does not contain columns "
            "that can be plotted as continuous values.",
            "",
        ]
    else:
        for t in report.series_trends:
            emoji = _DIRECTION_EMOJI.get(t.direction, "")
            label = _DIRECTION_LABEL.get(t.direction, t.direction)
            sign = "+" if t.pct_change_overall >= 0 else ""
            lines += [
                f"**{emoji} `{t.column}`**{date_info}",
                "",
                f"- Direction: {label}",
                f"- Overall change: **{sign}{_fmt(t.pct_change_overall)} %** "
                f"({_fmt(t.first_value)} → {_fmt(t.last_value)})",
                f"- Range: {_fmt(t.min_value)} – {_fmt(t.max_value)} "
                f"(mean {_fmt(t.mean_value)}, std {_fmt(t.std_value)})",
                f"- Volatility: **{t.volatility}** "
                f"(coefficient of variation = "
                f"{_fmt(abs(t.std_value / t.mean_value * 100) if t.mean_value else 0)} %)",
                f"- MA({w}) smoothing reduced short-term noise by approx. "
                f"**{_fmt(t.ma_vs_raw_pct_diff)} %** relative to raw signal amplitude",
                "",
            ]

        # Multi-series comparison when ≥ 2 series
        if len(report.series_trends) >= 2:
            best = max(report.series_trends, key=lambda t: t.pct_change_overall)
            worst = min(report.series_trends, key=lambda t: t.pct_change_overall)
            lines += [
                f"> **Strongest growth** in this view: `{best.column}` "
                f"({'+' if best.pct_change_overall >= 0 else ''}{_fmt(best.pct_change_overall)} %)  ",
                f"> **Weakest / most decline**: `{worst.column}` "
                f"({'+' if worst.pct_change_overall >= 0 else ''}{_fmt(worst.pct_change_overall)} %)",
                "",
            ]

    lines += ["---", ""]

    # ── Educational Concept ───────────────────────────────────────────
    lines += [
        f"### 🎓 Educational Concept: Moving Average (window = {w})",
        "",
        f"A **{w}-point moving average** replaces each data point with the mean "
        f"of itself and the {w - 1} preceding points.  Mathematically, for a series "
        f"$x_1, x_2, \\ldots, x_N$:",
        "",
        f"$$\\text{{MA}}_t = \\frac{{1}}{{{w}}} \\sum_{{k=0}}^{{{w}-1}} x_{{t-k}}$$",
        "",
        "**What this does:**",
        "",
        f"- With `min_periods=1`, values near the start of the series use however "
        f"many points are available, so the MA line always has length **N** — "
        f"the same as the raw series.",
        f"- A **larger window** (e.g. {min(w * 3, 90)}) produces a smoother line but "
        f"reacts more slowly to genuine changes — it lags behind turning points.",
        f"- A **smaller window** (e.g. {max(w // 3, 2)}) reacts faster but retains more "
        f"short-term noise.",
        "",
        "**Why it matters for your data:**",
        "",
    ]

    if report.series_trends:
        avg_noise = sum(t.ma_vs_raw_pct_diff for t in report.series_trends) / len(report.series_trends)
        if avg_noise < 3:
            noise_interp = (
                "Your data is already very smooth — the MA and raw lines nearly overlap.  "
                "Try a **larger window** to reveal longer-term cycles."
            )
        elif avg_noise < 15:
            noise_interp = (
                f"With a window of **{w}**, the MA filters out about "
                f"**{_fmt(avg_noise)} %** of the raw amplitude as noise.  "
                "This is a balanced setting — the trend is visible without hiding real spikes."
            )
        else:
            noise_interp = (
                f"Your data is quite volatile (≈ {_fmt(avg_noise)} % noise).  "
                f"The MA({w}) is doing heavy smoothing.  "
                "If you increase the window further, genuine peaks may be hidden entirely."
            )
        lines += [noise_interp, ""]

    lines += [
        "**Key concept — lag:**  The moving average is always a *trailing* estimate.  "
        "When a genuine trend reversal occurs, the MA will continue in the old direction "
        "for up to `window − 1` time steps before catching up.  "
        "This is why traders and analysts use the *crossover* between raw data and MA "
        "as an early signal of trend change.",
        "",
        "---",
        "",
    ]

    # ── Data Literacy Glossary ────────────────────────────────────────
    lines += [
        "### 📚 Quick Glossary",
        "",
        "| Term | Definition |",
        "|------|-----------|",
        "| **Moving Average** | Rolling mean that smooths short-term fluctuations |",
        "| **Noise** | Random, short-lived deviations from the underlying trend |",
        "| **Volatility** | Degree of variation; measured here as coefficient of variation |",
        "| **Lag** | Delay between a real event and when the MA registers it |",
        "| **Trend** | Long-term directional movement in the data |",
        "",
        "---",
        "",
        f"*Report generated by EduViz Insight Studio · MA window: {w} · "
        f"Dataset: {report.dataset_rows:,} rows*",
    ]

    return "\n".join(lines)
