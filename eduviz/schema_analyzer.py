"""
Schema Analyzer for EduViz Insight Studio.

Inspects a Cleaned Dataset's column types and shape to determine the optimal
chart type for visualization.

Components:
  - ChartType:           Enum of supported chart types.
  - ChartRecommendation: Frozen dataclass capturing the recommendation and
                         column classifications.
  - SchemaAnalyzer:      Classifies columns and applies priority-ordered
                         chart-type selection rules.

Chart-type selection priority (Requirements 4.2–4.7):
  1. timeseries_line — exactly 1 datetime col AND >= 1 numeric col
  2. bar             — 0 datetime cols AND exactly 1 categorical col AND >= 1 numeric col
  3. scatter         — exactly 2 numeric cols AND 0 datetime cols
  4. table           — fallback (all other cases)
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from enum import Enum

import pandas as pd


class ChartType(str, Enum):
    """Supported chart types returned by SchemaAnalyzer."""

    TIMESERIES_LINE = "timeseries_line"
    BAR = "bar"
    SCATTER = "scatter"
    TABLE = "table"


@dataclass(frozen=True)
class ChartRecommendation:
    """
    Immutable recommendation produced by SchemaAnalyzer.

    Attributes:
        chart_type:       The recommended chart type.
        datetime_cols:    Column names classified as datetime.
        numeric_cols:     Column names classified as numeric.
        categorical_cols: Column names classified as categorical (all others).
    """

    chart_type: ChartType
    datetime_cols: list[str]
    numeric_cols: list[str]
    categorical_cols: list[str]


class SchemaAnalyzer:
    """
    Classifies each column in a Cleaned DataFrame and recommends a chart type.

    Column classification rules (Requirements 4.1):
      - datetime:    dtype is already datetime64, OR all non-null values parse
                     successfully via pd.to_datetime (no NaT produced).
      - numeric:     dtype is already numeric, OR all non-null values convert
                     successfully via pd.to_numeric (no NaN produced by coercion).
      - categorical: every column that is neither datetime nor numeric.

    Chart-type selection (first matching rule wins, Requirements 4.2–4.7):
      1. timeseries_line — exactly 1 datetime col AND >= 1 numeric col
      2. bar             — 0 datetime cols AND exactly 1 categorical col
                           AND >= 1 numeric col
      3. scatter         — exactly 2 numeric cols AND 0 datetime cols
      4. table           — fallback
    """

    def analyze(self, df: pd.DataFrame) -> ChartRecommendation:
        """
        Classify each column and apply priority-ordered chart-type rules.

        Args:
            df: A Cleaned DataFrame (output of DataCleaner.clean).

        Returns:
            A ChartRecommendation with chart_type and the three column lists.
            Always returns one of the four defined ChartTypes.
        """
        datetime_cols: list[str] = []
        numeric_cols: list[str] = []
        categorical_cols: list[str] = []

        for col in df.columns:
            series = df[col]
            if self._is_datetime(series):
                datetime_cols.append(col)
            elif self._is_numeric(series):
                numeric_cols.append(col)
            else:
                categorical_cols.append(col)

        chart_type = self._select_chart_type(
            datetime_cols=datetime_cols,
            numeric_cols=numeric_cols,
            categorical_cols=categorical_cols,
        )

        return ChartRecommendation(
            chart_type=chart_type,
            datetime_cols=datetime_cols,
            numeric_cols=numeric_cols,
            categorical_cols=categorical_cols,
        )

    # ------------------------------------------------------------------
    # Private helpers — column classification
    # ------------------------------------------------------------------

    @staticmethod
    def _is_datetime(series: pd.Series) -> bool:
        """
        Return True if the series should be classified as datetime.

        A column is datetime if:
          - its dtype is already datetime64, OR
          - all non-null values parse without producing NaT via pd.to_datetime.
        """
        # Already a datetime dtype.
        if pd.api.types.is_datetime64_any_dtype(series):
            return True

        # Numeric dtypes should not be treated as datetime even if they happen
        # to parse as timestamps (e.g., integer years).  Requiring a string-
        # like dtype keeps the rule focused on columns that look like dates.
        if pd.api.types.is_numeric_dtype(series):
            return False

        non_null = series.dropna()
        if non_null.empty:
            # All-null column — cannot confirm datetime, fall through.
            return False

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                parsed = pd.to_datetime(non_null, errors="coerce")
        except Exception:
            return False

        # All non-null values must successfully parse (no NaT introduced).
        return not parsed.isna().any()

    @staticmethod
    def _is_numeric(series: pd.Series) -> bool:
        """
        Return True if the series should be classified as numeric.

        A column is numeric if:
          - its dtype is already numeric, OR
          - all non-null values convert without producing NaN via pd.to_numeric.
        """
        # Already numeric.
        if pd.api.types.is_numeric_dtype(series):
            return True

        non_null = series.dropna()
        if non_null.empty:
            # All-null column — cannot confirm numeric, fall through.
            return False

        try:
            converted = pd.to_numeric(non_null, errors="coerce")
        except Exception:
            return False

        # All non-null values must convert successfully (no NaN introduced).
        return not converted.isna().any()

    # ------------------------------------------------------------------
    # Private helpers — chart-type selection
    # ------------------------------------------------------------------

    @staticmethod
    def _select_chart_type(
        datetime_cols: list[str],
        numeric_cols: list[str],
        categorical_cols: list[str],
    ) -> ChartType:
        """
        Apply priority-ordered chart-type selection rules.

        Priority:
          1. timeseries_line — exactly 1 datetime col AND >= 1 numeric col
          2. bar             — 0 datetime cols AND exactly 1 categorical col
                               AND >= 1 numeric col
          3. scatter         — exactly 2 numeric cols AND 0 datetime cols
          4. table           — fallback
        """
        n_dt = len(datetime_cols)
        n_num = len(numeric_cols)
        n_cat = len(categorical_cols)

        # Rule 1: timeseries_line
        if n_dt == 1 and n_num >= 1:
            return ChartType.TIMESERIES_LINE

        # Rule 2: bar (bar takes priority over scatter)
        if n_dt == 0 and n_cat == 1 and n_num >= 1:
            return ChartType.BAR

        # Rule 3: scatter
        if n_num == 2 and n_dt == 0:
            return ChartType.SCATTER

        # Rule 4: table (fallback)
        return ChartType.TABLE
