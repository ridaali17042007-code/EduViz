"""
Data Cleaner for EduViz Insight Studio.

Transforms a Raw Dataset (DataFrame from DataIngester) into a Cleaned Dataset
by applying four normalization steps in order:
  1. Normalize column names  (Requirement 3.1)
  2. Coerce numeric columns  (Requirement 3.2)
  3. Parse date-named columns as datetime  (Requirement 3.3)
  4. Drop exact-duplicate rows  (Requirement 3.4)

The cleaner is idempotent (Requirement 3.6) and skips all transformations for
an empty DataFrame (Requirement 3.7).
"""

import re

import pandas as pd


class DataCleaner:
    """Normalizes a raw Pandas DataFrame into a Cleaned Dataset."""

    DATE_COLUMN_PATTERNS: frozenset[str] = frozenset({
        "date", "datetime", "timestamp", "time",
        "week", "month", "year", "period",
    })

    def clean(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Returns a Cleaned Dataset.

        Transformations applied in order:
        1. Normalize column names (lowercase, whitespace → underscore, strip).
        2. Coerce numeric columns (non-convertible values become NaN).
        3. Parse date-named columns as datetime (retain original type on failure).
        4. Remove exact-duplicate rows.

        The operation is idempotent: clean(clean(df)) == clean(df) for all valid inputs.
        If df is empty (zero rows), returns df unchanged.

        Args:
            df: The raw DataFrame produced by DataIngester.

        Returns:
            A new DataFrame with normalized column names, coerced types, and
            duplicate rows removed.
        """
        # Requirement 3.7 — early return for empty DataFrames
        if df.empty:
            return df

        # Work on a copy so we never mutate the caller's DataFrame.
        df = df.copy()

        # Step 1 — Normalize column names (Requirement 3.1)
        df.columns = [self._normalize_column_name(col) for col in df.columns]

        # Step 2 — Coerce numeric columns (Requirement 3.2)
        for col in df.columns:
            if col not in self.DATE_COLUMN_PATTERNS:
                df[col] = self._coerce_numeric(df[col])

        # Step 3 — Parse date-named columns as datetime (Requirement 3.3)
        for col in df.columns:
            if col in self.DATE_COLUMN_PATTERNS:
                df[col] = self._parse_datetime(df[col])

        # Step 4 — Drop exact-duplicate rows (Requirement 3.4)
        df = df.drop_duplicates()

        return df

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_column_name(name: str) -> str:
        """
        Normalize a single column name:
        - Strip leading/trailing whitespace.
        - Replace every internal whitespace sequence with a single underscore.
        - Convert to lowercase.
        """
        # Strip first so that leading/trailing spaces don't become underscores.
        name = str(name).strip()
        # Replace any run of whitespace characters with a single underscore.
        name = re.sub(r"\s+", "_", name)
        return name.lower()

    @staticmethod
    def _coerce_numeric(series: pd.Series) -> pd.Series:
        """
        Attempt to coerce a Series to numeric.

        - If the Series already has a datetime dtype, return it unchanged.
        - If the Series already has a numeric dtype, return it unchanged
          (no-op; ensures idempotence).
        - Otherwise attempt pd.to_numeric with errors='coerce' so that
          non-convertible values become NaN.  If the coerced result is
          *all* NaN and the original had at least one non-null value, the
          column is likely a string/categorical column; retain the original.
        """
        # Skip datetime columns — they must not be re-typed.
        if pd.api.types.is_datetime64_any_dtype(series):
            return series

        # Already numeric — leave alone (idempotence).
        if pd.api.types.is_numeric_dtype(series):
            return series

        coerced = pd.to_numeric(series, errors="coerce")

        # If every original non-null value was coerced to NaN the column is
        # almost certainly categorical — keep the original representation.
        original_non_null = series.notna().sum()
        if original_non_null > 0 and coerced.notna().sum() == 0:
            return series

        return coerced

    @staticmethod
    def _parse_datetime(series: pd.Series) -> pd.Series:
        """
        Attempt to parse a Series as datetime using pd.to_datetime.

        If the Series already has a datetime dtype, return it unchanged.
        If parsing produces all-NaT (every value failed), retain the
        original Series (Requirement 3.3 — retain original type on failure).
        """
        # Already datetime — leave alone (idempotence).
        if pd.api.types.is_datetime64_any_dtype(series):
            return series

        parsed = pd.to_datetime(series, errors="coerce")

        # If all values became NaT the parse was a complete failure.
        if parsed.isna().all():
            return series

        return parsed
