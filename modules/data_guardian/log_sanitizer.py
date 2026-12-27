"""
Log Sanitizer — data_guardian sub-module

Provides sanitize_log_output() and SanitizingLogFilter to prevent log injection.

Log injection occurs when user-controlled input containing newline or carriage-
return characters is written to a log file: the injected characters split the
line, letting an attacker forge arbitrary log entries that appear to come from
the application itself.

sanitize_log_output():
  - Replaces \\n / \\r with the literal escape sequences so the meaning is
    preserved but the log line stays intact.
  - Strips other C0/C1 control characters (except ordinary \\t) that have no
    printable representation and serve no purpose in a log message.
  - Truncates to MAX_LOG_MSG_LENGTH characters to guard against DoS from
    giant payloads.

SanitizingLogFilter:
  - A logging.Filter subclass that applies sanitize_log_output to a LogRecord's
    msg and args. Attach it to a handler. On a logger it only sees records logged
    through that same logger: Python does not run a logger's filters on records
    that propagate up from child loggers, so on the root logger it protects
    almost nothing.

install_log_sanitizer():
  - Sanitizes the formatted message of every record in the process, whichever
    logger or handler it goes through. This is what an application should call.
"""

import logging
import re
from typing import Any

# C0/C1 control characters except \\t (0x09) — printable tab is acceptable.
# Covers 0x00–0x08, 0x0A–0x1F, 0x7F–0x9F.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

# Maximum length before truncation; keeps individual log lines bounded.
MAX_LOG_MSG_LENGTH = 4096


def sanitize_log_output(text: Any) -> str:
    """
    Sanitize a value before it is written to a log record.

    Args:
        text: Any value — typically a str, but may be anything that a logger
              receives as a message or argument.  Non-string values are cast
              to str first.

    Returns:
        A sanitized string safe to write to log output.
    """
    if not isinstance(text, str):
        text = str(text)

    # Replace newlines/carriage-returns with their visible escape sequences.
    text = text.replace("\r\n", "\\r\\n").replace("\n", "\\n").replace("\r", "\\r")

    # Strip remaining control characters that have no printable representation.
    text = _CONTROL_CHARS_RE.sub("", text)

    # Truncate to prevent DoS via extremely long log messages.
    if len(text) > MAX_LOG_MSG_LENGTH:
        text = text[:MAX_LOG_MSG_LENGTH] + " [truncated]"

    return text


def _sanitize_arg(value: Any) -> Any:
    """Sanitize a log argument, leaving numbers alone so %d and %.2f still format."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return sanitize_log_output(value)


class SanitizingLogRecord(logging.LogRecord):
    """LogRecord whose formatted message can never span more than one line."""

    def getMessage(self) -> str:  # noqa: N802 - name fixed by logging.LogRecord
        """Return the formatted message with control characters neutralized."""
        return sanitize_log_output(super().getMessage())


def install_log_sanitizer() -> None:
    """Make every log record created from now on use SanitizingLogRecord."""
    previous = logging.getLogRecordFactory()
    if getattr(previous, "sanitizes_log_records", False):
        return

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        """Build the record with the existing factory, then make it sanitize itself."""
        record = previous(*args, **kwargs)
        if type(record) is logging.LogRecord:
            record.__class__ = SanitizingLogRecord
        return record

    factory.sanitizes_log_records = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)


class SanitizingLogFilter(logging.Filter):
    """
    logging.Filter that sanitizes LogRecord.msg and LogRecord.args in-place.

    Attach it to a handler; see the module docstring for why a logger is not enough:

        handler.addFilter(SanitizingLogFilter())
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = sanitize_log_output(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: _sanitize_arg(v) for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(_sanitize_arg(a) for a in record.args)
        return True
