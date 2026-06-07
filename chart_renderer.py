"""
ChartRenderer for EduViz Insight Studio.

Converts a Cleaned Dataset and a ChartRecommendation into a Plotly figure.
All figures inherit the ``eduviz_dark`` Plotly template (registered in theme.py).

Performance layer
-----------------
``downsample_for_display(df, time_col, max_points)``
    Reduces the DataFrame to at most ``max_points`` rows before Plotly receives
    it, keeping render time consistently sub-second regardless of dataset size.
    Uses datetime-frequency resampling when possible; falls back to a uniform
    step-slice otherwise.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

import eduviz.theme  # noqa: F401 — registers eduviz_dark template
from eduviz.theme import TRACE_COLORS, BODY_TEXT, GRID_COLOR, SURFACE_BG, ACCENT, PAGE_BG
from eduviz.logger import AppLogger
from eduviz.schema_analyzer import ChartRecommendation, ChartType

# Maximum data points passed to Plotly for any single render call.
MAX_DISPLAY_POINTS: int = 500


# ──────────────────────────────────────────────────────────────────────────────
# Downsampling utility (module-level, importable independently)
# ──────────────────────────────────────────────────────────────────────────────

def downsample_for_display(
    df: pd.DataFrame,
    time_col: str | None = None,
    max_points: int = MAX_DISPLAY_POINTS,
) -> tuple[pd.DataFrame, str]:
    """
    Reduce *df* to at most *max_points* rows for Plotly rendering.

    Strategy (in priority order):
    1. If the DataFrame is already ≤ max_points rows → return unchanged.
    2. If *time_col* is a datetime column → resample at the coarsest frequency
       that keeps the result ≤ max_points:
       weekly ('W') → monthly ('ME') → quarterly ('QE').
    3. Fall back to a uniform step-slice:
       ``df.iloc[::step]`` where ``step = ceil(len(df) / max_points)``.

    Returns
    -------
    (downsampled_df, label)
        *label* is a human-readable string describing what was applied, e.g.
        ``"Weekly resample"`` or ``"Step-slice (1 in 42)"`` or ``""`` (no action).
    """
    n = len(df)
    if n <= max_points:
        return df, ""

    if time_col and time_col in df.columns:
        col = df[time_col]
        if pd.api.types.is_datetime64_any_dtype(col):
            # Try increasingly coarse frequencies until we are under the limit
            for freq, label in [("W", "Weekly resample"), ("ME", "Monthly resample"),
                                 ("QE", "Quarterly resample")]:
                try:
                    numeric_cols = df.select_dtypes("number").columns.tolist()
                    agg: dict = {c: "mean" for c in numeric_cols}
                    # Keep non-numeric columns via first value
                    other_cols = [c for c in df.columns
                                  if c != time_col and c not in numeric_cols]
                    for c in other_cols:
                        agg[c] = "first"
                    resampled = (
                        df.set_index(time_col)
                        .resample(freq)
                        .agg(agg)
                        .reset_index()
                        .dropna(subset=[time_col])
                    )
                    if len(resampled) <= max_points:
                        return resampled, label
                except Exception:
                    pass  # fall through to step-slice

    # Step-slice fallback (works for any DataFrame)
    import math
    step = math.ceil(n / max_points)
    sliced = df.iloc[::step].copy()
    return sliced, f"Step-slice (1 in {step})"


class RenderError(Exception):
    """Raised when a chart cannot be rendered."""
    pass


class ChartRenderer:
    """Renders Plotly figures from a Cleaned DataFrame + ChartRecommendation."""

    def __init__(self) -> None:
        self._logger = AppLogger()

    # ──────────────────────────────────────────────────────────────────
    # Primary dispatch
    # ──────────────────────────────────────────────────────────────────

    def render(
        self,
        df: pd.DataFrame,
        recommendation: ChartRecommendation,
        ma_window: int = 7,
    ) -> go.Figure:
        dt, num, cat = self._filter_null_columns(
            df,
            recommendation.datetime_cols,
            recommendation.numeric_cols,
            recommendation.categorical_cols,
        )
        ct = recommendation.chart_type

        if ct == ChartType.TIMESERIES_LINE:
            if not dt or not num:
                raise RenderError("No renderable data after excluding null columns.")
            return self._render_timeseries(df, dt, num, ma_window)

        if ct == ChartType.BAR:
            if not cat or not num:
                raise RenderError("No renderable data after excluding null columns.")
            return self._render_bar(df, cat, num)

        if ct == ChartType.SCATTER:
            if len(num) < 2:
                raise RenderError("No renderable data after excluding null columns.")
            return self._render_scatter(df, num)

        if ct == ChartType.TABLE:
            renderable = dt + num + cat
            if not renderable:
                raise RenderError("No renderable data after excluding null columns.")
            return self._render_table(df, renderable)

        raise RenderError(f"Unsupported chart type: {ct}")

    # ──────────────────────────────────────────────────────────────────
    # Public chart factory methods (used by dashboard tabs)
    # ──────────────────────────────────────────────────────────────────

    def render_histogram(self, df: pd.DataFrame, column: str, title: str = "") -> go.Figure:
        """Distribution histogram for a single numeric column."""
        import numpy as np
        # Guard: replace inf/-inf with NaN then drop
        series = df[column].replace([np.inf, -np.inf], np.nan).dropna()
        if series.empty:
            raise RenderError(f"Column '{column}' has no finite values to plot.")
        fig = go.Figure(
            go.Histogram(x=series, name=column, marker_color=TRACE_COLORS[0],
                         opacity=0.85, nbinsx=30)
        )
        fig.update_layout(
            template="eduviz_dark",
            title=title or f"Distribution — {column}",
            xaxis_title=column, yaxis_title="Count",
            height=360, margin={"l": 50, "r": 20, "t": 50, "b": 50},
            bargap=0.05,
        )
        return fig

    def render_horizontal_bar(self, df: pd.DataFrame, column: str,
                              top_n: int = 15, title: str = "") -> go.Figure:
        """
        Horizontal bar chart showing value counts for a categorical column,
        sorted in descending order.  Aggregates properly to avoid blank charts.
        """
        # Aggregate: count occurrences, sort descending, take top N
        counts = (
            df[column]
            .dropna()
            .astype(str)
            .value_counts()
            .sort_values(ascending=False)
            .head(top_n)
        )
        if counts.empty:
            raise RenderError(f"Column '{column}' has no non-null values.")

        # Plotly horizontal bar: y-axis reversed so largest is at top
        fig = go.Figure(
            go.Bar(
                x=counts.values,
                y=counts.index.tolist(),
                orientation="h",
                marker_color=TRACE_COLORS[1],
                opacity=0.9,
                text=[f"{v:,}" for v in counts.values],
                textposition="outside",
                textfont={"color": BODY_TEXT, "size": 11},
            )
        )
        fig.update_layout(
            template="eduviz_dark",
            title=title or f"Top {min(top_n, len(counts))} — {column}",
            xaxis_title="Count",
            yaxis={"autorange": "reversed", "tickfont": {"color": BODY_TEXT}},
            height=max(280, len(counts) * 28 + 80),
            margin={"l": 140, "r": 60, "t": 50, "b": 50},
        )
        return fig

    def render_correlation_heatmap(self, df: pd.DataFrame,
                                   numeric_cols: list[str]) -> go.Figure:
        """Pearson correlation heatmap for numeric columns."""
        subset = df[numeric_cols].dropna()
        corr = subset.corr()
        n = len(corr)

        # Build a diverging gold-navy colorscale
        colorscale = [
            [0.0, "#0d1b2a"],
            [0.5, "#1b2a3b"],
            [1.0, "#c9a84c"],
        ]

        fig = go.Figure(
            go.Heatmap(
                z=corr.values,
                x=corr.columns.tolist(),
                y=corr.columns.tolist(),
                colorscale=colorscale,
                zmid=0,
                text=[[f"{v:.2f}" for v in row] for row in corr.values],
                texttemplate="%{text}",
                textfont={"size": 11, "color": BODY_TEXT},
                hovertemplate="%{x} × %{y}: %{z:.3f}<extra></extra>",
                showscale=True,
                colorbar={"tickfont": {"color": BODY_TEXT},
                          "title": {"text": "r", "font": {"color": BODY_TEXT}}},
            )
        )
        fig.update_layout(
            template="eduviz_dark",
            title="Pearson Correlation Matrix",
            height=max(380, n * 40 + 100),
            margin={"l": 80, "r": 60, "t": 60, "b": 80},
            xaxis={"tickangle": -35, "tickfont": {"color": BODY_TEXT}},
            yaxis={"tickfont": {"color": BODY_TEXT}},
        )
        return fig

    def render_rolling_volatility(self, df: pd.DataFrame,
                                  x_col: str, y_col: str,
                                  window: int = 7) -> go.Figure:
        """Rolling standard deviation (volatility) chart for a time series."""
        series = df[y_col].dropna().reset_index(drop=True)
        x_vals = df[x_col] if x_col in df.columns else series.index

        rolling_std = series.rolling(window, min_periods=1).std().fillna(0)

        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=x_vals, y=rolling_std,
            mode="lines", name=f"Rolling σ({window})",
            line={"color": TRACE_COLORS[3], "width": 2},
            fill="tozeroy",
            fillcolor="rgba(244, 143, 177, 0.18)",
        ))
        fig.update_layout(
            template="eduviz_dark",
            title=f"Rolling Volatility (σ, window={window}) — {y_col}",
            xaxis_title=x_col, yaxis_title="Std Dev",
            height=320, margin={"l": 50, "r": 20, "t": 50, "b": 50},
        )
        return fig

    def render_feature_importance_bar(self, importances: dict[str, float],
                                      title: str = "Feature Importance") -> go.Figure:
        """Horizontal bar chart of feature importance scores."""
        sorted_items = sorted(importances.items(), key=lambda x: x[1])
        labels = [k for k, _ in sorted_items]
        values = [v for _, v in sorted_items]
        colors = [ACCENT if v >= max(values) * 0.8 else TRACE_COLORS[1] for v in values]

        fig = go.Figure(
            go.Bar(x=values, y=labels, orientation="h",
                   marker_color=colors, opacity=0.9)
        )
        fig.update_layout(
            template="eduviz_dark",
            title=title,
            xaxis_title="Importance Score",
            height=max(300, len(labels) * 28 + 80),
            margin={"l": 130, "r": 20, "t": 50, "b": 50},
        )
        return fig

    # ──────────────────────────────────────────────────────────────────
    # Moving average helper
    # ──────────────────────────────────────────────────────────────────

    def _compute_moving_average(self, series: pd.Series, window: int) -> pd.Series:
        """
        Fast vectorized rolling mean.

        Uses pandas' native C-backed ``rolling().mean()`` which is O(N) and
        requires no Python loops.  Returns an empty Series when len < 2.
        """
        if len(series) < 2:
            return pd.Series(dtype=float)
        # Fully vectorized — pandas delegates to Cython/numpy internally
        return series.rolling(window=window, min_periods=1).mean()

    # ──────────────────────────────────────────────────────────────────
    # Null column filtering
    # ──────────────────────────────────────────────────────────────────

    def _filter_null_columns(self, df, datetime_cols, numeric_cols, categorical_cols):
        def _f(cols):
            keep = []
            for col in cols:
                if col in df.columns and df[col].isna().all():
                    self._logger.log_warning(f"Excluding all-null column: {col!r}", column=col)
                else:
                    keep.append(col)
            return keep
        return _f(datetime_cols), _f(numeric_cols), _f(categorical_cols)

    # ──────────────────────────────────────────────────────────────────
    # Chart renderers
    # ──────────────────────────────────────────────────────────────────

    def _render_timeseries(self, df, datetime_cols, numeric_cols, ma_window):
        """
        Render the time-series line chart.
        inf/-inf values are replaced with NaN before plotting.
        DataFrame is expected to have already been downsampled.
        """
        import numpy as np
        x_col = datetime_cols[0]
        x_values = df[x_col]
        traces = []
        for i, col in enumerate(numeric_cols):
            # Guard: replace inf with NaN so Plotly doesn't produce blank traces
            y = df[col].replace([np.inf, -np.inf], np.nan)
            rc = TRACE_COLORS[i % len(TRACE_COLORS)]
            mc = TRACE_COLORS[(i + 1) % len(TRACE_COLORS)]
            traces.append(go.Scatter(x=x_values, y=y, mode="lines", name=col,
                                     line={"dash": "solid", "color": rc, "width": 2.5}))
            ma = self._compute_moving_average(y.reset_index(drop=True), ma_window)
            if not ma.empty:
                traces.append(go.Scatter(x=x_values, y=ma.values, mode="lines",
                                         name=f"{col} (MA {ma_window})",
                                         line={"dash": "dash", "color": mc, "width": 1.5}))
        fig = go.Figure(data=traces)
        fig.update_layout(template="eduviz_dark", xaxis_title=x_col)
        return fig

    def _render_bar(self, df, categorical_cols, numeric_cols):
        """
        Grouped bar chart.  Aggregates numeric sums per category, sorted
        descending on the first numeric column — prevents blank/flat visuals.
        """
        import numpy as np
        x_col = categorical_cols[0]
        # Clean numeric columns: replace inf/-inf with NaN
        df_clean = df.copy()
        for col in numeric_cols:
            df_clean[col] = df_clean[col].replace([np.inf, -np.inf], np.nan)

        # Aggregate: sum per category value, sort descending by first numeric col
        agg = df_clean.groupby(x_col, observed=True)[numeric_cols].sum().reset_index()
        if numeric_cols:
            agg = agg.sort_values(numeric_cols[0], ascending=False)

        traces = [
            go.Bar(x=agg[x_col].astype(str), y=agg[col], name=col,
                   marker_color=TRACE_COLORS[i % len(TRACE_COLORS)])
            for i, col in enumerate(numeric_cols)
        ]
        fig = go.Figure(data=traces)
        fig.update_layout(template="eduviz_dark", barmode="group", xaxis_title=x_col)
        return fig

    def _render_scatter(self, df, numeric_cols):
        """Scatter plot with inf/-inf guard."""
        import numpy as np
        x_col, y_col = numeric_cols[0], numeric_cols[1]
        df_clean = df[[x_col, y_col]].replace([np.inf, -np.inf], np.nan).dropna()
        fig = go.Figure(
            go.Scatter(x=df_clean[x_col], y=df_clean[y_col], mode="markers",
                       name=f"{x_col} vs {y_col}",
                       marker={"color": ACCENT, "size": 7, "opacity": 0.85})
        )
        fig.update_layout(template="eduviz_dark",
                          xaxis_title=x_col, yaxis_title=y_col)
        return fig

    def _render_table(self, df, renderable_cols):
        cols = [c for c in renderable_cols if c in df.columns]
        fig = go.Figure(
            go.Table(
                header={"values": cols, "fill_color": GRID_COLOR,
                        "font": {"color": BODY_TEXT, "size": 13},
                        "align": "left", "line_color": SURFACE_BG},
                cells={"values": [df[c].tolist() for c in cols],
                       "fill_color": SURFACE_BG,
                       "font": {"color": BODY_TEXT, "size": 12},
                       "align": "left", "line_color": GRID_COLOR},
            )
        )
        fig.update_layout(template="eduviz_dark")
        return fig
