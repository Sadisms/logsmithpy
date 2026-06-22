import json
import logging
import sys
import threading
import warnings
from datetime import datetime, timezone
from typing import Any, Literal

_loggers: dict[str, logging.Logger] = {}
_logger_configs: dict[str, tuple] = {}
_lock = threading.Lock()

_DEFAULT_FORMAT = "[%(asctime)s][%(name)s][%(levelname)s][%(environment)s] %(message)s"
_DEFAULT_DATE_FORMAT = "%m/%d/%Y %H:%M:%S"

# Standard LogRecord attributes — anything else on a record is user-supplied extra.
_RESERVED_RECORD_FIELDS = frozenset((
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "taskName", "message", "asctime", "environment",
))


class EnvironmentFilter(logging.Filter):
    def __init__(self, environment: str) -> None:
        super().__init__()
        self.environment = environment

    def filter(self, record: logging.LogRecord) -> bool:
        record.environment = self.environment
        return True


class ConsoleFormatterWithExtra(logging.Formatter):
    def __init__(
        self,
        fmt: str | None = None,
        datefmt: str | None = None,
        style: str = "%",
        allowed_fields: list[str] | None = None,
    ) -> None:
        super().__init__(fmt, datefmt, style)
        self.allowed_fields = allowed_fields if allowed_fields is not None else ["raw_json"]

    def format(self, record: logging.LogRecord) -> str:
        base_msg = super().format(record)

        extra_fields = {
            k: v for k, v in record.__dict__.items()
            if k in self.allowed_fields
        }
        if not extra_fields:
            return base_msg

        extra_str = " ".join(f"{k}={self._render(v)}" for k, v in extra_fields.items())
        return f"{base_msg} | {extra_str}"

    @staticmethod
    def _render(value: Any) -> str:
        # dict/list render as compact JSON so text logs carry the same structured
        # payload json mode nests — keeps both formats greppable and consistent.
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, default=str)
        return str(value)


class JsonFormatter(logging.Formatter):
    """Render each record as a single-line JSON object (ISO-8601 UTC timestamp)."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        dt = datetime.fromtimestamp(record.created, tz=timezone.utc)
        if datefmt:
            return dt.strftime(datefmt)
        # ISO 8601 UTC with millis — sortable and parseable by log ingestors
        return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "name": record.name,
            "environment": getattr(record, "environment", None),
            "message": record.getMessage(),
        }

        for key, value in record.__dict__.items():
            if key not in _RESERVED_RECORD_FIELDS:
                payload[key] = value

        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


def _warn_if_text_params_ignored(
    output_format: str,
    stdout_extra_fields: list[str] | None,
    format: str,
    date_format: str,
) -> None:
    if output_format != "json":
        return
    ignored = [
        param for param, changed in (
            ("stdout_extra_fields", stdout_extra_fields is not None),
            ("format", format != _DEFAULT_FORMAT),
            ("date_format", date_format != _DEFAULT_DATE_FORMAT),
        ) if changed
    ]
    if ignored:
        warnings.warn(f"{ignored} ignored when output_format='json'", stacklevel=3)


def _build_formatter(
    output_format: str,
    format: str,
    date_format: str,
    stdout_extra_fields: list[str] | None,
) -> logging.Formatter:
    if output_format == "json":
        return JsonFormatter()
    return ConsoleFormatterWithExtra(
        fmt=format,
        datefmt=date_format,
        allowed_fields=stdout_extra_fields,
    )


def setup_logger(
    name: str,
    level: int = logging.INFO,
    enable_stdout: bool = True,
    environment: str = "production",
    stdout_extra_fields: list[str] | None = None,
    format: str = _DEFAULT_FORMAT,
    date_format: str = _DEFAULT_DATE_FORMAT,
    output_format: Literal["text", "json"] = "text",
) -> logging.Logger:
    """Create (or return the cached) logger named ``name``.

    Idempotent per name: repeated calls with identical parameters return the
    same logger; calling again with different parameters raises ``ValueError``.
    In ``json`` mode the timestamp is ISO-8601 UTC and the text-only parameters
    (``format``, ``date_format``, ``stdout_extra_fields``) are ignored.
    """
    if output_format not in ("text", "json"):
        raise ValueError(f"output_format must be 'text' or 'json', got {output_format!r}")

    _warn_if_text_params_ignored(output_format, stdout_extra_fields, format, date_format)

    config = (
        level, enable_stdout, environment,
        tuple(stdout_extra_fields) if stdout_extra_fields is not None else None,
        format, date_format, output_format,
    )

    with _lock:
        cached = _loggers.get(name)
        if cached is not None:
            if _logger_configs.get(name) != config:
                raise ValueError(
                    f"logger {name!r} already configured with different parameters"
                )
            return cached

        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False
        logger.handlers.clear()
        logger.filters.clear()

        logger.addFilter(EnvironmentFilter(environment))

        if enable_stdout:
            handler = logging.StreamHandler(sys.stdout)
            handler.setLevel(level)
            handler.setFormatter(_build_formatter(output_format, format, date_format, stdout_extra_fields))
            logger.addHandler(handler)

        _loggers[name] = logger
        _logger_configs[name] = config
        return logger


def get_logger(name: str) -> logging.Logger:
    """Return the cached logger for ``name``, creating a default one if absent."""
    with _lock:
        cached = _loggers.get(name)
    if cached is not None:
        return cached
    return setup_logger(name)


def setup_root_logger(
    level: int = logging.INFO,
    enable_stdout: bool = True,
    environment: str = "production",
    stdout_extra_fields: list[str] | None = None,
    format: str = _DEFAULT_FORMAT,
    date_format: str = _DEFAULT_DATE_FORMAT,
    output_format: Literal["text", "json"] = "text",
    quiet: dict[str, int] | None = None,
    capture_warnings: bool = True,
) -> logging.Logger:
    """Route every propagating logger (incl. third-party) through one handler.

    Configures the root logger, so any logger left at the default
    ``propagate=True`` flows here. The environment filter is attached to the
    handler, not the logger, because a logger's own filters are skipped for
    records propagated up from its children. ``quiet`` raises the level of
    named (usually noisy) loggers before they reach root. Repeated calls
    reconfigure cleanly rather than stacking handlers.
    """
    if output_format not in ("text", "json"):
        raise ValueError(f"output_format must be 'text' or 'json', got {output_format!r}")

    _warn_if_text_params_ignored(output_format, stdout_extra_fields, format, date_format)

    with _lock:
        root = logging.getLogger()
        root.setLevel(level)
        root.handlers.clear()

        if enable_stdout:
            handler = logging.StreamHandler(sys.stdout)
            handler.setLevel(level)
            handler.addFilter(EnvironmentFilter(environment))
            handler.setFormatter(_build_formatter(output_format, format, date_format, stdout_extra_fields))
            root.addHandler(handler)

        for noisy_name, noisy_level in (quiet or {}).items():
            logging.getLogger(noisy_name).setLevel(noisy_level)

        logging.captureWarnings(capture_warnings)
        return root


def truncate_large_data(obj: Any, max_len: int = 100) -> Any:
    if isinstance(obj, dict):
        return {k: truncate_large_data(v, max_len) for k, v in obj.items()}
    if isinstance(obj, list):
        return [truncate_large_data(item, max_len) for item in obj]
    if isinstance(obj, str) and len(obj) > max_len:
        return f"<truncated: {len(obj)} chars>"
    return obj


def get_extra_from_json(data: dict, max_len: int = 100, key: str = "raw_json") -> dict[str, Any]:
    """Pack ``data`` (length-truncated) under ``key`` for structured logging.

    Returns the raw dict; the active formatter renders it — nested JSON in json
    mode, compact JSON in text mode — so the same call works in both formats.
    """
    return {key: truncate_large_data(data, max_len)}
