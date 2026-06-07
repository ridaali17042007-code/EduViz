"""
Upload validation for EduViz Insight Studio.

Performs pre-parsing checks on uploaded files before any bytes are handed
to the Data Ingester. Checks are applied in this order:
  1. Extension check  (Requirement 1.4)
  2. Size check       (Requirement 1.3)
  3. Empty-content check (Requirement 1.5)
"""

import os


class ValidationError(Exception):
    """Raised when a file fails upload validation."""
    pass


class UploadValidator:
    MAX_FILE_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB
    ACCEPTED_EXTENSIONS: frozenset[str] = frozenset({".csv", ".xls", ".xlsx"})

    def validate(self, filename: str, file_bytes: bytes) -> None:
        """
        Validates the uploaded file.

        Raises ValidationError with a user-facing message if any check fails.
        Checks are applied in order: extension, size, emptiness.

        Args:
            filename: The original filename of the uploaded file.
            file_bytes: The raw bytes of the uploaded file.

        Raises:
            ValidationError: If the file fails any validation check.
        """
        # 1. Extension check — normalize to lowercase before comparing
        _, ext = os.path.splitext(filename)
        if ext.lower() not in self.ACCEPTED_EXTENSIONS:
            accepted = ", ".join(sorted(self.ACCEPTED_EXTENSIONS))
            raise ValidationError(
                f"Unsupported file type '{ext}'. "
                f"Please upload a file with one of the accepted extensions: {accepted}."
            )

        # 2. Size check
        if len(file_bytes) > self.MAX_FILE_SIZE_BYTES:
            size_mb = len(file_bytes) / (1024 * 1024)
            raise ValidationError(
                f"File size ({size_mb:.1f} MB) exceeds the 50 MB limit. "
                f"Please upload a smaller file."
            )

        # 3. Empty-content check
        if len(file_bytes) == 0:
            raise ValidationError(
                "The uploaded file is empty and contains no data. "
                "Please upload a file with at least one data row."
            )
