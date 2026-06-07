"""
Data ingestion for EduViz Insight Studio.

Parses validated file bytes into a Pandas DataFrame.

Supported formats:
  - CSV  (.csv):        pd.read_csv with UTF-8 / latin-1 encoding fallback
  - Excel (.xls/.xlsx): pd.read_excel, first worksheet only

Requirements: 2.1, 2.2, 2.3, 2.5
"""

import io
import os

import pandas as pd


class IngestionError(Exception):
    """Raised when a file cannot be parsed."""
    pass


class DataIngester:
    def ingest(self, filename: str, file_bytes: bytes) -> pd.DataFrame:
        """
        Parses a CSV or Excel file into a DataFrame.

        - CSV: uses pd.read_csv with UTF-8 / latin-1 fallback.
        - Excel (.xls / .xlsx): uses pd.read_excel, first worksheet only.

        Raises IngestionError with a descriptive message on parse failure.
        Returns a DataFrame with at least one row (empty-file check is in UploadValidator).

        Args:
            filename: The original filename, used to dispatch on extension.
            file_bytes: The raw bytes of the validated file.

        Returns:
            A pandas DataFrame containing the parsed data.

        Raises:
            IngestionError: If the file cannot be parsed or the extension is unsupported.
        """
        _, ext = os.path.splitext(filename)
        ext = ext.lower()

        if ext == ".csv":
            return self._ingest_csv(file_bytes, filename)
        elif ext in {".xls", ".xlsx"}:
            return self._ingest_excel(file_bytes, filename)
        else:
            raise IngestionError(
                f"Unsupported file type '{ext}'. "
                f"Only .csv, .xls, and .xlsx files are supported."
            )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _ingest_csv(self, file_bytes: bytes, filename: str) -> pd.DataFrame:
        """Parse CSV bytes with UTF-8 encoding, falling back to latin-1."""
        # Try UTF-8 first
        try:
            return pd.read_csv(io.BytesIO(file_bytes), encoding="utf-8")
        except UnicodeDecodeError:
            pass
        except Exception as exc:
            raise IngestionError(
                f"Could not parse '{filename}' as a CSV file: {exc}"
            ) from exc

        # Fallback to latin-1 for files with non-UTF-8 characters
        try:
            return pd.read_csv(io.BytesIO(file_bytes), encoding="latin-1")
        except Exception as exc:
            raise IngestionError(
                f"Could not parse '{filename}' as a CSV file even with latin-1 encoding: {exc}"
            ) from exc

    def _ingest_excel(self, file_bytes: bytes, filename: str) -> pd.DataFrame:
        """Parse Excel bytes, reading the first worksheet only."""
        try:
            return pd.read_excel(io.BytesIO(file_bytes), sheet_name=0)
        except Exception as exc:
            raise IngestionError(
                f"Could not parse '{filename}' as an Excel file: {exc}"
            ) from exc
