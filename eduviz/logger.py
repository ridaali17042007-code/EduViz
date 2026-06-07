"""
AppLogger: Thin wrapper around Python's standard logging module.

Provides structured lifecycle event logging with ISO 8601 timestamps,
warning logging, and error logging with full stack traces.
"""

import logging
import traceback
from datetime import datetime, timezone

# Module-level logger
_logger = logging.getLogger("eduviz")

# Configure a default handler if none is set (avoids "No handlers could be found" warnings)
if not _logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    _logger.addHandler(_handler)
    _logger.setLevel(logging.DEBUG)


class AppLogger:
    """Structured logger for EduViz Insight Studio pipeline events."""

    def log_lifecycle(self, event: str, **kwargs) -> None:
        """
        Logs a structured lifecycle event with an ISO 8601 timestamp.

        The log message includes the event name, an ISO 8601 timestamp, and
        any additional keyword arguments as structured key=value pairs.
        """
        timestamp = datetime.now(tz=timezone.utc).isoformat()
        extra_pairs = " ".join(f"{k}={v!r}" for k, v in kwargs.items())
        message = f"LIFECYCLE event={event!r} timestamp={timestamp}"
        if extra_pairs:
            message = f"{message} {extra_pairs}"
        _logger.info(message)

    def log_warning(self, message: str, **kwargs) -> None:
        """
        Logs a warning message with optional structured key-value pairs.
        """
        extra_pairs = " ".join(f"{k}={v!r}" for k, v in kwargs.items())
        full_message = message
        if extra_pairs:
            full_message = f"{message} {extra_pairs}"
        _logger.warning(full_message)

    def log_error(self, message: str, exc: Exception | None = None) -> None:
        """
        Logs an error message with a full stack trace.

        If an exception is provided, the current traceback (via
        traceback.format_exc()) is appended to the log entry.
        """
        stack_trace = traceback.format_exc()
        if exc is not None and stack_trace and stack_trace.strip() != "NoneType: None":
            full_message = f"{message}\n{stack_trace}"
        elif exc is not None:
            # format_exc() returned nothing useful; format the exception directly
            full_message = f"{message}\n{''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))}"
        else:
            full_message = message
        _logger.error(full_message)
